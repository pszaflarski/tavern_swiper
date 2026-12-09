"""FastAPI OpenAI-Compatible Image Generation & Multi-Reference Editing Proxy for FLUX.3 [klein] Distilled on ComfyUI."""

import asyncio
import base64
import io
import json
import logging
import math
import os
import time
import uuid
from typing import Optional

from PIL import Image, ImageOps

from fastapi import Depends, FastAPI, File, Form, HTTPException, Security, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import httpx
from pydantic import BaseModel, Field
import websockets

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("flux3_klein_comfyui")

app = FastAPI(
    title="FLUX.3 [klein] Distilled ComfyUI Service",
    version="1.0.0",
    description=(
        "OpenAI-compatible image generation and multi-reference image editing service "
        "powered by FLUX.3 Image Klein (5.6B step-distilled INT8) on ComfyUI"
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

security = HTTPBearer(auto_error=False)
COMFY_HOST = os.environ.get("COMFY_HOST", "127.0.0.1:8188")
COMFY_INPUT_DIR = os.environ.get("COMFY_INPUT_DIR", "/tmp/comfyui_input")

WORKFLOW_DIR = os.path.dirname(os.path.abspath(__file__))

with open(os.path.join(WORKFLOW_DIR, "flux3_klein_t2i_workflow_api.json"), "r") as f:
    FLUX3_KLEIN_T2I_WORKFLOW = json.load(f)

with open(os.path.join(WORKFLOW_DIR, "flux3_klein_edit_workflow_api.json"), "r") as f:
    FLUX3_KLEIN_EDIT_WORKFLOW = json.load(f)

MAX_REFERENCE_IMAGES = 10
REFERENCE_TARGET_PIXELS = 1_048_576  # ~1 MP (1024x1024 equivalent), snapped to multiples of 16

CANDID_REALISM_PROMPT = (
    ", 35mm film photograph, candid shot, natural skin micro-texture with pores, "
    "ambient natural room lighting, shot on 35mm f/2.0, subtle sensor grain, casual amateur composition"
)


def verify_api_key(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
):
    expected_key = os.environ.get("IMAGE_API_KEY")
    if not expected_key:
        return True
    if credentials is None or credentials.credentials != expected_key:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key. Provide 'Authorization: Bearer <key>'",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return True


def _parse_and_validate_size(size: str) -> tuple[int, int]:
    """Validate WxH size string with positive multiples of 16 for FLUX.3 latents."""
    try:
        width, height = map(int, size.split("x"))
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid size '{size}'. Format must be WxH (e.g. 896x1152)",
        )
    if width <= 0 or height <= 0 or width % 16 != 0 or height % 16 != 0:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid size '{size}'. Width and height must be positive multiples of 16.",
        )
    return width, height


class ImageGenRequest(BaseModel):
    model: str = Field("flux3-klein-distilled", description="Model ID")
    prompt: str = Field(..., description="Text prompt describing the image")
    negative_prompt: Optional[str] = Field("", description="Negative prompt")
    size: str = Field("896x1152", description="Image dimensions WxH (multiples of 16)")
    n: int = Field(1, description="Number of images")
    seed: Optional[int] = Field(None, description="Random seed")
    steps: Optional[int] = Field(16, description="Inference steps (default: 16 for FLUX.3 Klein distilled)")
    cfg: Optional[float] = Field(1.0, description="Guidance scale (default: 1.0 for step-distilled)")
    apply_candid_style: bool = Field(
        True, description="Append candid realism photography tokens to prompt"
    )
    response_format: str = Field("b64_json", description="Response format")


class ImageData(BaseModel):
    b64_json: str
    revised_prompt: str


class ImageResponse(BaseModel):
    created: int
    data: list[ImageData]


class BatchItemResult(BaseModel):
    index: int
    prompt: str
    b64_json: str


class BatchImageResponse(BaseModel):
    created: int
    total: int
    data: list[BatchItemResult]


class ModelCard(BaseModel):
    id: str
    object: str = "model"
    created: int
    owned_by: str = "tavern-swiper"


class ModelListResponse(BaseModel):
    object: str = "list"
    data: list[ModelCard]


def _load_workflow(filename: str, fallback: dict) -> dict:
    """Load workflow JSON, checking GCS mount first for zero-rebuild hot-reloading."""
    gcs_wf_path = os.path.join(
        os.environ.get("MODELS_PATH", "/models"),
        "flux3_klein",
        "workflows",
        filename,
    )
    if os.path.exists(gcs_wf_path):
        try:
            with open(gcs_wf_path, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read GCS workflow {gcs_wf_path}: {e}")
    return json.loads(json.dumps(fallback))


def get_t2i_workflow() -> dict:
    return _load_workflow("flux3_klein_t2i_workflow_api.json", FLUX3_KLEIN_T2I_WORKFLOW)


def get_edit_workflow() -> dict:
    return _load_workflow("flux3_klein_edit_workflow_api.json", FLUX3_KLEIN_EDIT_WORKFLOW)


def _normalize_reference_image(
    content: bytes,
    content_type: str = "image/png",
    target_pixels: int = REFERENCE_TARGET_PIXELS,
) -> tuple[bytes, str, str]:
    """Normalize a reference image to ~1 MP (multiples of 16) with EXIF orientation applied.

    Returns (normalized_bytes, content_type, extension). If the payload cannot be decoded
    as an image (e.g. synthetic bytes in mocked unit tests), returns the original payload.
    """
    try:
        with Image.open(io.BytesIO(content)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode != "RGB":
                img = img.convert("RGB")
            orig_w, orig_h = img.size
            if orig_w <= 0 or orig_h <= 0:
                return content, content_type or "image/png", ".png"

            scale = math.sqrt(target_pixels / float(orig_w * orig_h))
            new_w = max(256, round((orig_w * scale) / 16) * 16)
            new_h = max(256, round((orig_h * scale) / 16) * 16)

            if (new_w, new_h) != (orig_w, orig_h):
                img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                logger.info(
                    f"Normalized reference image from {orig_w}x{orig_h} to {new_w}x{new_h}"
                )

            out = io.BytesIO()
            img.save(out, format="PNG")
            return out.getvalue(), "image/png", ".png"
    except Exception:
        return content, content_type or "image/png", ".png"


async def _upload_image_to_comfy(filename: str, content: bytes, content_type: str) -> None:
    """Upload a reference image to ComfyUI's input directory."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        files = {"image": (filename, content, content_type or "image/png")}
        up_resp = await client.post(f"http://{COMFY_HOST}/upload/image", files=files)
        if up_resp.status_code != 200:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to upload reference image to ComfyUI: {up_resp.text}",
            )


def _attach_reference_images(wf: dict, uploaded_filenames: list[str]) -> dict:
    """Attach 1..10 reference images to the edit workflow by chaining ReferenceLatent nodes."""
    if not uploaded_filenames:
        return wf

    # Primary reference image uses existing nodes 7 (LoadImage), 8 (VAEEncode), 9 (ReferenceLatent)
    if "7" in wf:
        wf["7"]["inputs"]["image"] = uploaded_filenames[0]

    last_ref_node_id = "9"
    next_id = 100
    for extra_filename in uploaded_filenames[1:]:
        load_id = str(next_id)
        encode_id = str(next_id + 1)
        ref_id = str(next_id + 2)
        next_id += 3

        wf[load_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": extra_filename},
        }
        wf[encode_id] = {
            "class_type": "VAEEncode",
            "inputs": {"pixels": [load_id, 0], "vae": ["3", 0]},
        }
        wf[ref_id] = {
            "class_type": "ReferenceLatent",
            "inputs": {
                "conditioning": [last_ref_node_id, 0],
                "latent": [encode_id, 0],
            },
        }
        last_ref_node_id = ref_id

    if "10" in wf:
        wf["10"]["inputs"]["positive"] = [last_ref_node_id, 0]

    return wf


async def _execute_comfy_workflow(workflow: dict, client_id: str) -> list[str]:
    """Submit workflow to ComfyUI, wait for completion, and return list of base64 PNGs."""
    ws_url = f"ws://{COMFY_HOST}/ws?clientId={client_id}"
    prompt_payload = {"prompt": workflow, "client_id": client_id}

    async with websockets.connect(ws_url, close_timeout=5) as ws:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"http://{COMFY_HOST}/prompt", json=prompt_payload
            )
            if resp.status_code != 200:
                raise HTTPException(
                    status_code=500,
                    detail=f"ComfyUI rejected prompt: {resp.text}",
                )
            prompt_id = resp.json()["prompt_id"]

        deadline = time.time() + 600
        while time.time() < deadline:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=30.0)
            except asyncio.TimeoutError:
                continue

            if isinstance(msg, str):
                event = json.loads(msg)
                msg_type = event.get("type")
                if msg_type == "execution_error":
                    data = event.get("data", {})
                    err_msg = data.get("exception_message", "Unknown error")
                    node_type = data.get("node_type", "unknown node")
                    logger.error(f"ComfyUI execution error in {node_type}: {err_msg}")
                    raise HTTPException(
                        status_code=500,
                        detail=f"ComfyUI error in {node_type}: {err_msg}",
                    )
                elif msg_type == "execution_interrupted":
                    raise HTTPException(
                        status_code=500, detail="ComfyUI execution was interrupted"
                    )
                elif msg_type == "progress":
                    data = event.get("data", {})
                    val = data.get("value")
                    max_v = data.get("max")
                    logger.info(f"ComfyUI Sampling Progress: {val}/{max_v} steps")
                elif msg_type == "executing":
                    data = event.get("data", {})
                    if data.get("node") is None and data.get("prompt_id") == prompt_id:
                        logger.info(f"ComfyUI execution completed for prompt {prompt_id}")
                        break

    # Fetch output from history
    async with httpx.AsyncClient(timeout=30.0) as client:
        hist_resp = await client.get(f"http://{COMFY_HOST}/history/{prompt_id}")
        if hist_resp.status_code != 200:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to fetch execution history: {hist_resp.text}",
            )
        history = hist_resp.json()
        if prompt_id not in history:
            raise HTTPException(
                status_code=500,
                detail=f"Prompt ID {prompt_id} not found in ComfyUI history",
            )

        outputs = history[prompt_id].get("outputs", {})
        output_images = []
        for _, node_output in outputs.items():
            if "images" in node_output and len(node_output["images"]) > 0:
                for img_info in node_output["images"]:
                    filename = img_info["filename"]
                    subfolder = img_info.get("subfolder", "")
                    folder_type = img_info.get("type", "output")
                    view_url = f"http://{COMFY_HOST}/view"
                    params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
                    img_resp = await client.get(view_url, params=params)
                    if img_resp.status_code == 200:
                        output_images.append(base64.b64encode(img_resp.content).decode("utf-8"))

        if not output_images:
            raise HTTPException(
                status_code=500,
                detail="ComfyUI workflow finished but produced no images",
            )

        return output_images


@app.get("/health")
@app.get("/healthz")
async def health():
    """Health check validating ComfyUI readiness and GPU VRAM."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            r = await client.get(f"http://{COMFY_HOST}/system_stats")
            stats = r.json()
            devices = stats.get("devices", [])
            vram_info = devices[0] if devices else {"name": "cpu"}
            return {
                "status": "healthy",
                "model": "flux3-klein-distilled",
                "license": "FLUX Kommunity License v1.0 (<$5M ARR commercial)",
                "comfyui": True,
                "vram": vram_info,
            }
        except Exception as e:
            return {"status": "degraded", "comfyui": False, "error": str(e)}


@app.get("/v1/models")
async def list_models(_: bool = Depends(verify_api_key)):
    now = int(time.time())
    return ModelListResponse(
        data=[
            ModelCard(id="flux3-klein-distilled", created=now),
            ModelCard(id="flux3-klein-edit", created=now),
        ]
    )


@app.post("/v1/images/generations", response_model=ImageResponse)
async def generate_image(
    req: ImageGenRequest, _: bool = Depends(verify_api_key)
):
    """Text-to-image generation with FLUX.3 Image Klein (distilled INT8) and Qwen3-VL-4B."""
    width, height = _parse_and_validate_size(req.size)

    if req.n > 8:
        raise HTTPException(status_code=400, detail="n cannot exceed 8 for flux3-klein")
    n = max(1, req.n)

    wf = get_t2i_workflow()
    seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**31)

    if "4" in wf:
        wf["4"]["inputs"]["width"] = width
        wf["4"]["inputs"]["height"] = height
        wf["4"]["inputs"]["batch_size"] = n

    final_prompt = (
        f"{req.prompt}{CANDID_REALISM_PROMPT}" if req.apply_candid_style else req.prompt
    )
    if "5" in wf:
        wf["5"]["inputs"]["text"] = final_prompt
    if "6" in wf:
        wf["6"]["inputs"]["text"] = req.negative_prompt or ""

    if "7" in wf:
        wf["7"]["inputs"]["seed"] = seed
        wf["7"]["inputs"]["steps"] = req.steps or 16
        wf["7"]["inputs"]["cfg"] = req.cfg if req.cfg is not None else 1.0

    client_id = str(uuid.uuid4())
    b64_list = await _execute_comfy_workflow(wf, client_id)
    return ImageResponse(
        created=int(time.time()),
        data=[ImageData(b64_json=b, revised_prompt=final_prompt) for b in b64_list],
    )


@app.post("/v1/images/batch_generations", response_model=BatchImageResponse)
async def generate_batch_images(
    requests: list[ImageGenRequest], _: bool = Depends(verify_api_key)
):
    """Batch generate images sequentially on warm GPU without cold-loading overhead."""
    if not requests:
        raise HTTPException(status_code=400, detail="Batch requests list cannot be empty")
    if len(requests) > 20:
        raise HTTPException(status_code=400, detail="Batch size cannot exceed 20 items per request")

    parsed_sizes: list[tuple[int, int]] = []
    for i, req in enumerate(requests):
        try:
            parsed_sizes.append(_parse_and_validate_size(req.size))
        except HTTPException as exc:
            raise HTTPException(status_code=400, detail=f"Item {i}: {exc.detail}")

    results: list[BatchItemResult] = []
    for idx, (req, (width, height)) in enumerate(zip(requests, parsed_sizes)):
        wf = get_t2i_workflow()
        seed = req.seed if req.seed is not None else int(time.time() * 1000) % (2**31)

        if "4" in wf:
            wf["4"]["inputs"]["width"] = width
            wf["4"]["inputs"]["height"] = height
            wf["4"]["inputs"]["batch_size"] = 1

        final_prompt = (
            f"{req.prompt}{CANDID_REALISM_PROMPT}" if req.apply_candid_style else req.prompt
        )
        if "5" in wf:
            wf["5"]["inputs"]["text"] = final_prompt
        if "6" in wf:
            wf["6"]["inputs"]["text"] = req.negative_prompt or ""

        if "7" in wf:
            wf["7"]["inputs"]["seed"] = seed
            wf["7"]["inputs"]["steps"] = req.steps or 16
            wf["7"]["inputs"]["cfg"] = req.cfg if req.cfg is not None else 1.0

        client_id = f"batch_{idx}_{uuid.uuid4().hex[:8]}"
        b64_list = await _execute_comfy_workflow(wf, client_id)
        results.append(
            BatchItemResult(
                index=idx,
                prompt=req.prompt,
                b64_json=b64_list[0] if b64_list else "",
            )
        )

    return BatchImageResponse(
        created=int(time.time()),
        total=len(results),
        data=results,
    )


@app.post("/v1/images/edits", response_model=ImageResponse)
async def edit_image(
    prompt: str = Form(...),
    negative_prompt: str = Form(""),
    image: list[UploadFile] = File(...),
    extra_images: list[UploadFile] = File(default=[]),
    size: str = Form("896x1152"),
    seed: Optional[int] = Form(None),
    steps: Optional[int] = Form(16),
    cfg: Optional[float] = Form(1.0),
    apply_candid_style: bool = Form(False),
    _: bool = Depends(verify_api_key),
):
    """Single- and multi-reference image editing (up to 10 images) with FLUX.3 Image Klein."""
    width, height = _parse_and_validate_size(size)

    all_uploads = [*image, *extra_images]
    if not all_uploads:
        raise HTTPException(status_code=400, detail="At least one reference image is required")
    if len(all_uploads) > MAX_REFERENCE_IMAGES:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot exceed {MAX_REFERENCE_IMAGES} reference images for flux3-klein",
        )

    uploaded_filenames: list[str] = []
    for idx, upload in enumerate(all_uploads):
        content = await upload.read()
        if not content:
            raise HTTPException(
                status_code=400,
                detail=f"Empty reference image uploaded at index {idx}",
            )
        norm_content, norm_ctype, norm_ext = _normalize_reference_image(
            content, upload.content_type or "image/png"
        )
        ext = norm_ext or os.path.splitext(upload.filename or "")[1] or ".png"
        upload_filename = f"flux3_ref_{idx + 1}_{uuid.uuid4().hex[:8]}{ext}"
        await _upload_image_to_comfy(upload_filename, norm_content, norm_ctype)
        uploaded_filenames.append(upload_filename)

    wf = get_edit_workflow()
    wf = _attach_reference_images(wf, uploaded_filenames)
    actual_seed = seed if seed is not None else int(time.time() * 1000) % (2**31)

    if "4" in wf:
        wf["4"]["inputs"]["width"] = width
        wf["4"]["inputs"]["height"] = height

    final_prompt = f"{prompt}{CANDID_REALISM_PROMPT}" if apply_candid_style else prompt
    if "5" in wf:
        wf["5"]["inputs"]["text"] = final_prompt
    if "6" in wf:
        wf["6"]["inputs"]["text"] = negative_prompt

    if "10" in wf:
        wf["10"]["inputs"]["seed"] = actual_seed
        wf["10"]["inputs"]["steps"] = steps or 16
        wf["10"]["inputs"]["cfg"] = cfg if cfg is not None else 1.0

    client_id = str(uuid.uuid4())
    b64_list = await _execute_comfy_workflow(wf, client_id)
    return ImageResponse(
        created=int(time.time()),
        data=[ImageData(b64_json=b, revised_prompt=final_prompt) for b in b64_list],
    )

