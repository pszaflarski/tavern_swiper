"""Unit tests for FLUX.3 Klein Distilled ComfyUI FastAPI service."""

import io
import os
from fastapi.testclient import TestClient

from services.llms.flux3_klein_comfyui.app import app


def test_health_endpoint():
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert data["comfyui"] is False


def test_auth_protection():
    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    r_no_auth = client.get("/v1/models")
    assert r_no_auth.status_code == 401
    assert "Invalid or missing API key" in r_no_auth.json()["detail"]

    r_wrong_auth = client.get(
        "/v1/models", headers={"Authorization": "Bearer wrong-key"}
    )
    assert r_wrong_auth.status_code == 401

    r_valid = client.get(
        "/v1/models", headers={"Authorization": "Bearer test-secret-flux3"}
    )
    assert r_valid.status_code == 200
    model_ids = [m["id"] for m in r_valid.json()["data"]]
    assert "flux3-klein-distilled" in model_ids
    assert "flux3-klein-edit" in model_ids

    del os.environ["IMAGE_API_KEY"]


def test_generate_image_validation():
    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    # Non-WxH size
    r_bad = client.post(
        "/v1/images/generations",
        headers={"Authorization": "Bearer test-secret-flux3"},
        json={"prompt": "test prompt", "size": "not-a-size"},
    )
    assert r_bad.status_code == 400
    assert "Invalid size" in r_bad.json()["detail"]

    # Non-multiple of 16
    r_mod16 = client.post(
        "/v1/images/generations",
        headers={"Authorization": "Bearer test-secret-flux3"},
        json={"prompt": "test prompt", "size": "500x500"},
    )
    assert r_mod16.status_code == 400
    assert "multiples of 16" in r_mod16.json()["detail"]

    # n > 8
    r_max_n = client.post(
        "/v1/images/generations",
        headers={"Authorization": "Bearer test-secret-flux3"},
        json={"prompt": "test prompt", "size": "896x1152", "n": 9},
    )
    assert r_max_n.status_code == 400
    assert "cannot exceed 8" in r_max_n.json()["detail"]

    del os.environ["IMAGE_API_KEY"]


def test_batch_generations_validation():
    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    r_empty = client.post(
        "/v1/images/batch_generations",
        headers={"Authorization": "Bearer test-secret-flux3"},
        json=[],
    )
    assert r_empty.status_code == 400
    assert "cannot be empty" in r_empty.json()["detail"]

    r_bad_size = client.post(
        "/v1/images/batch_generations",
        headers={"Authorization": "Bearer test-secret-flux3"},
        json=[
            {"prompt": "prompt 1", "size": "896x1152"},
            {"prompt": "prompt 2", "size": "invalid_size"},
        ],
    )
    assert r_bad_size.status_code == 400
    assert "Invalid size" in r_bad_size.json()["detail"]

    del os.environ["IMAGE_API_KEY"]


def test_mocked_t2i_execution(monkeypatch):
    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    captured_wf = {}

    async def mock_execute(workflow, client_id):
        nonlocal captured_wf
        captured_wf = workflow
        return ["fake_b64_0", "fake_b64_1"]

    monkeypatch.setattr(
        "services.llms.flux3_klein_comfyui.app._execute_comfy_workflow", mock_execute
    )

    r = client.post(
        "/v1/images/generations",
        headers={"Authorization": "Bearer test-secret-flux3"},
        json={
            "prompt": "an elven tavern keeper",
            "size": "768x1152",
            "n": 2,
            "apply_candid_style": False,
        },
    )
    assert r.status_code == 200
    data = r.json()["data"]
    assert len(data) == 2
    assert captured_wf["4"]["inputs"]["batch_size"] == 2
    assert captured_wf["4"]["inputs"]["width"] == 768
    assert captured_wf["4"]["inputs"]["height"] == 1152
    assert captured_wf["5"]["inputs"]["text"] == "an elven tavern keeper"
    assert captured_wf["7"]["inputs"]["steps"] == 16
    assert captured_wf["7"]["inputs"]["cfg"] == 1.0

    del os.environ["IMAGE_API_KEY"]


def test_mocked_multi_reference_edit(monkeypatch):
    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    uploaded = []
    captured_wf = {}

    async def mock_upload(filename, content, content_type):
        uploaded.append(filename)

    async def mock_execute(workflow, client_id):
        nonlocal captured_wf
        captured_wf = workflow
        return ["edited_b64"]

    monkeypatch.setattr(
        "services.llms.flux3_klein_comfyui.app._upload_image_to_comfy", mock_upload
    )
    monkeypatch.setattr(
        "services.llms.flux3_klein_comfyui.app._execute_comfy_workflow", mock_execute
    )

    files = [
        ("image", ("hero.png", io.BytesIO(b"fake-png-1"), "image/png")),
        ("extra_images", ("cloak.png", io.BytesIO(b"fake-png-2"), "image/png")),
        ("extra_images", ("tavern.png", io.BytesIO(b"fake-png-3"), "image/png")),
    ]
    r = client.post(
        "/v1/images/edits",
        headers={"Authorization": "Bearer test-secret-flux3"},
        data={"prompt": "put the cloak from image 2 on the person in image 1 inside image 3", "size": "1024x1024"},
        files=files,
    )
    assert r.status_code == 200
    assert len(uploaded) == 3
    assert r.json()["data"][0]["b64_json"] == "edited_b64"
    # Primary reference is node 7, extra_images chained via nodes 100..105
    assert captured_wf["7"]["inputs"]["image"] == uploaded[0]
    assert captured_wf["100"]["inputs"]["image"] == uploaded[1]
    assert captured_wf["103"]["inputs"]["image"] == uploaded[2]
    # KSampler positive input points to the final ReferenceLatent node (105)
    assert captured_wf["10"]["inputs"]["positive"] == ["105", 0]
    assert captured_wf["10"]["inputs"]["steps"] == 16
    assert captured_wf["10"]["inputs"]["cfg"] == 1.0

    del os.environ["IMAGE_API_KEY"]


def test_edit_rejects_over_10_reference_images():
    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    files = [("image", ("img0.png", io.BytesIO(b"x"), "image/png"))] + [
        ("extra_images", (f"img{i}.png", io.BytesIO(b"x"), "image/png"))
        for i in range(1, 11)
    ]
    r = client.post(
        "/v1/images/edits",
        headers={"Authorization": "Bearer test-secret-flux3"},
        data={"prompt": "too many refs", "size": "1024x1024"},
        files=files,
    )
    assert r.status_code == 400
    assert "Cannot exceed 10" in r.json()["detail"]

    del os.environ["IMAGE_API_KEY"]


def test_reference_image_normalized_to_1mp(monkeypatch):
    from PIL import Image

    os.environ["IMAGE_API_KEY"] = "test-secret-flux3"
    client = TestClient(app)

    uploaded_sizes = []

    async def mock_upload(filename, content, content_type):
        with Image.open(io.BytesIO(content)) as img:
            uploaded_sizes.append(img.size)

    async def mock_execute(workflow, client_id):
        return ["edited_b64"]

    monkeypatch.setattr(
        "services.llms.flux3_klein_comfyui.app._upload_image_to_comfy", mock_upload
    )
    monkeypatch.setattr(
        "services.llms.flux3_klein_comfyui.app._execute_comfy_workflow", mock_execute
    )

    # Create a large 3000x2000 image and a small 400x600 image
    buf1 = io.BytesIO()
    Image.new("RGB", (3000, 2000), color=(120, 80, 200)).save(buf1, format="PNG")
    buf2 = io.BytesIO()
    Image.new("RGB", (400, 600), color=(40, 180, 90)).save(buf2, format="PNG")

    files = [
        ("image", ("large.png", io.BytesIO(buf1.getvalue()), "image/png")),
        ("extra_images", ("small.png", io.BytesIO(buf2.getvalue()), "image/png")),
    ]
    r = client.post(
        "/v1/images/edits",
        headers={"Authorization": "Bearer test-secret-flux3"},
        data={"prompt": "swap <ref_image_1> into <ref_image_0>", "size": "896x1152"},
        files=files,
    )
    assert r.status_code == 200
    assert len(uploaded_sizes) == 2
    for w, h in uploaded_sizes:
        assert w % 16 == 0 and h % 16 == 0
        assert 900_000 <= w * h <= 1_200_000

    del os.environ["IMAGE_API_KEY"]
