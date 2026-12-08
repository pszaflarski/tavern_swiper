# FLUX.3 [klein] Distilled ComfyUI Service

OpenAI-compatible image generation and multi-reference image editing proxy powered by Black Forest Labs **FLUX.3 Image Klein (5.6B step-distilled, INT8 ConvRot)** on ComfyUI `v0.41.3+`.

## Key Features
- **24 GB VRAM Optimized:** Uses `flux3-image-klein-int8-convrot.safetensors` (~5.8 GB) + `qwen3vl_4b_int8_convrot.safetensors` + shared `flux2-vae.safetensors` with `--normalvram` offloading on NVIDIA L4 / 24 GB GPUs.
- **Step-Distilled Speed:** Runs in **16 steps** with `cfg: 1.0` (no CFG overhead).
- **Multi-Reference Image Editing:** `/v1/images/edits` accepts 1 primary `image` plus up to 9 `extra_images` (10 total), dynamically chaining ComfyUI `ReferenceLatent` nodes so prompts can address `image 1` through `image 10`.
- **GCS Workflow Hot-Reload:** Place custom workflow JSONs (e.g., with the 9B `w4a8` prompt upsampler wired in) at `/models/flux3_klein/workflows/` to override bundled templates without rebuilding.
- **Zero-Trust Auth:** Enforces Bearer token verification against `IMAGE_API_KEY`.
- **License:** FLUX Kommunity License v1.0 (free commercial use under \$5M gross annualized revenue).

## Endpoints
- `GET /health` / `GET /healthz` — Readiness probe checking ComfyUI `/system_stats`
- `GET /v1/models` — Lists available model cards (`flux3-klein-distilled`, `flux3-klein-edit`)
- `POST /v1/images/generations` — Text-to-image synthesis
- `POST /v1/images/batch_generations` — Sequential warm-GPU batch synthesis (up to 20 items)
- `POST /v1/images/edits` — Single- or multi-reference image editing (`image` + optional `extra_images`, up to 10 total)

## Staging Weights (Required First)
`black-forest-labs/flux-3-image-klein-comfy` is gated on Hugging Face. Accept the license on HF, then stage weights to GCS:

```bash
gcloud builds submit --no-source \
  --project=tavern-swiper-dev \
  --config=services/llms/flux3_klein_comfyui/stage_flux3_models.yaml \
  --substitutions="_HF_TOKEN=${HF_TOKEN},_MODELS_BUCKET=tavern-swiper-dev-models-cache"
```

> **Note:** FLUX.3 Klein reuses `flux2-vae.safetensors`. If not already present in your bucket, run `services/llms/flux2_klein_comfyui/stage_flux2_vae.yaml`.

## Deployment
```bash
# Via deployment script
bash scripts/deploy_llm_containers.sh dev flux3-klein-comfyui

# Direct Cloud Build
gcloud builds submit services/llms/flux3_klein_comfyui \
  --project=tavern-swiper-dev \
  --config=services/llms/flux3_klein_comfyui/cloudbuild.yaml
```
