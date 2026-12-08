# Tavern Swiper — Image Container Tester

A standalone static testing dashboard for prompt generation and identity verification across all Tavern Swiper image generation microservices deployed to **Dev** and **Prod** on Google Cloud Run.

---

## 🚀 Quickstart

You can use this tool in two ways:

### Option 1: Direct Browser File (Zero Setup)
Simply open `index.html` directly in your browser:
```bash
# On Linux / Chrome
google-chrome examples/image_tester/index.html
# Or open file:///.../examples/image_tester/index.html
```

### Option 2: Local HTTP Server
Run the built-in lightweight Python server (zero external dependencies):
```bash
python3 examples/image_tester/server.py
```
Then navigate to: **`http://localhost:3000`**

---

## 🔑 Authentication (API Keys)

Tavern Swiper self-hosted GPU containers enforce Zero-Trust Bearer authentication.

1. Click the **API Keys** button in the top right header.
2. Enter your **Development** or **Production** API key:
   - **Dev Key default:** `sk-tavern-img-dev-8f92b7c4a1e35d6092f1b4e7c3a8e9d2` *(or click "Load Default Dev Key")*
   - **Prod Key default:** `sk-tavern-img-prod-4b7e9a12c8d5e6f301827493a5c7e1b9` *(or click "Load Default Prod Key")*
3. Click **Save Keys**. Keys are stored securely in your browser's `localStorage` and automatically selected when you switch between **Dev** and **Prod**.

---

## 🎨 Supported Containers & Architecture

| Container Name | Dev Cloud Run URL | Prod Cloud Run URL | Model ID | Default Size | Sampling Specs |
|---|---|---|---|---|---|
| **SDXL Lightning** | `sdxl-comfyui-dev` | `sdxl-comfyui-prod` | `sdxl-lightning` | `1024x1024` | 8 steps, CFG 1.2 |
| **Z-Image Turbo** | `z-image-comfyui-dev` | `z-image-comfyui-prod` | `z-image-turbo` | `896x1152` | 8 steps, CFG 1.0 |
| **Z-Image Omni** | `z-image-omni-comfyui-dev` | `z-image-omni-comfyui-prod` | `z-image-omni` | `896x1152` | 14 steps, CFG 4.0 |
| **Krea 2 Turbo** | `krea2-comfyui-dev` | `krea2-comfyui-prod` | `krea-2-turbo` | `1024x1024` | 8 steps, CFG 1.0 |
| **Chronos Krea 2** | `chronos-krea2-comfyui-dev` | `chronos-krea2-comfyui-prod` | `chronos-krea-2` | `1024x1024` | 8 steps, CFG 1.0 |
| **Kolors** | `kolors-comfyui-dev` | `kolors-comfyui-prod` | `kolors-t2i` | `1080x1350` | 25 steps, CFG 2.5 |
| **FLUX.2 Klein** | `flux2-klein-comfyui-dev` | `flux2-klein-comfyui-prod` | `flux2-klein-4b` | `896x1152` | 4 steps, CFG 1.0 |
| **FLUX.3 Klein** | `flux3-klein-comfyui-dev` | `flux3-klein-comfyui-prod` | `flux3-klein-distilled` | `896x1152` | 16 steps, CFG 1.0 |
| **FLUX.1 Realism** | `flux-comfyui-dev` | `flux-comfyui-prod` | `flux-1-realism` | `896x1152` | 20 steps, CFG 1.0 |
| **OmniGen** | `omnigen-comfyui-dev` | `omnigen-comfyui-prod` | `omnigen-v1` | `1024x1024` | 30 steps, CFG 2.5 |

---

## ⚙️ Features

- **Environment Switcher**: Instant toggle between `Dev` and `Prod`.
- **Health Check Ping**: Test container availability and latency before generating.
- **Stopwatch Timer**: Real-time counter accounting for scale-to-zero cold boots (~45–90s) vs warm generation (~8–18s).
- **Prompt Presets**: Quick buttons for Adventurer Portraits, Candid Selfies, Tavern Scenes, and Full-Body poses.
- **Reference Image Edits**: Drag-and-drop a canonical face image to test identity-preserving generation via `/v1/images/edits`.
- **Output Inspection**: Lightbox full-screen view, PNG download, Base64 copying, and cURL generation.
- **Session History**: Filmstrip preserving past test runs for side-by-side comparison across different containers.
