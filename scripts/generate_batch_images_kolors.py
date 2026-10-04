#!/usr/bin/env python3
"""
Generate Images Per Batch Using Kolors (ChatGLM3 + SDXL UNet) Microservice.

Reads Gemini-generated descriptions from image_descriptions.jsonl,
selects 5 unique photos per batch across all batches (1 to 12),
and generates 1080x1350 photorealistic images with Kolors (25 steps, DPM++ 2M SDE, CFG 5.0).

Outputs to:
  examples/scraped images/test/generated_kolors/
  with live catalog README.md comparing:
  - Scraped Original Photo
  - Krea 2 Turbo Generated Photo
  - FLUX.2 Klein Generated Photo
  - Kolors Generated Photo
"""

import os
import sys
import re
import time
import json
import base64
import hashlib
import argparse
import requests
from pathlib import Path
from typing import Dict, List, Optional
from collections import defaultdict

KOLORS_URLS = {
    "dev": "https://kolors-comfyui-dev-hhqol7siba-uc.a.run.app/v1/images/generations",
    "prod": "https://kolors-comfyui-prod-df3srduaua-uc.a.run.app/v1/images/generations"
}

API_KEYS = {
    "dev": "sk-tavern-img-dev-8f92b7c4a1e35d6092f1b4e7c3a8e9d2",
    "prod": "sk-tavern-img-prod-4b7e9a12c8d5e6f301827493a5c7e1b9"
}

NEGATIVE_PROMPT = (
    "blurry, low quality, deformed, distorted, cartoon, anime, 3d render, plastic skin, "
    "bad hands, extra fingers, missing fingers, fused limbs, unnatural anatomy"
)


def load_all_batch_descriptions(jsonl_path: Path) -> Dict[str, List[dict]]:
    """Load all descriptions grouped by batch, ordered by filename."""
    batches = defaultdict(list)
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rec = json.loads(line)
                    if rec.get("description") and rec.get("batch"):
                        batches[rec["batch"]].append(rec)
                except json.JSONDecodeError:
                    continue
    return batches


def build_kolors_prompt(description: str) -> str:
    """Clean markdown markup into a rich narrative prompt for ChatGLM3 text encoder."""
    cleaned = re.sub(r"\*\*|\*", "", description)
    lines = []
    for line in cleaned.splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^[-–—•\d\.]+\s*", "", line)
        lower_line = line.lower()
        if lower_line in (
            "subject & pose",
            "outfit & props",
            "setting & background",
            "lighting, framing & photography",
            "main outfit item(s):",
            "props:"
        ):
            continue
        lines.append(line)
    
    narrative = " ".join(lines)
    return f"Raw authentic candid photograph. {narrative}"


def get_clean_stem(batch_name: str, filename: str) -> str:
    """Extract standard image identifier like 'image_01' or 'image_02'."""
    stem = Path(filename).stem
    prefix = f"{batch_name}_"
    if stem.lower().startswith(prefix.lower()):
        return stem[len(prefix):]
    return stem


def get_image_seed(batch_name: str, clean_stem: str) -> int:
    """Deterministic 6-digit seed for reproducible generation without collisions."""
    h = hashlib.md5(f"kolors_{batch_name}_{clean_stem}".encode("utf-8")).hexdigest()
    return (int(h[:8], 16) % 900000) + 100000


def generate_single_image(
    endpoint_url: str,
    api_key: str,
    prompt: str,
    output_path: Path,
    seed: int = 42,
    size: str = "1080x1350",
    steps: int = 25,
    cfg: float = 5.0,
    max_retries: int = 3
) -> bool:
    """Call Kolors ComfyUI API and write PNG output."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "kolors-t2i",
        "prompt": prompt,
        "negative_prompt": NEGATIVE_PROMPT,
        "size": size,
        "steps": steps,
        "cfg": cfg,
        "seed": seed
    }

    for attempt in range(1, max_retries + 1):
        try:
            print(f" -> Calling Kolors (attempt {attempt}/{max_retries})...", end="", flush=True)
            t0 = time.time()
            resp = requests.post(endpoint_url, headers=headers, json=payload, timeout=600)
            elapsed = time.time() - t0

            if resp.status_code == 200:
                data = resp.json()["data"][0]
                img_bytes = base64.b64decode(data["b64_json"])
                with open(output_path, "wb") as f:
                    f.write(img_bytes)
                print(f" Success! ({elapsed:.1f}s, {len(img_bytes) // 1024} KB)")
                return True
            else:
                print(f" HTTP {resp.status_code}: {resp.text[:150]}")
                time.sleep(3)
        except Exception as e:
            print(f" Error: {e}")
            time.sleep(3)

    return False


def update_gallery_readme(out_dir: Path, all_records: List[dict]):
    """Write or update gallery README with all generated images, comparisons, and prompts."""
    readme_path = out_dir / "README.md"
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("# Kolors — Generated Images Catalog\n\n")
        f.write("Generated using `kolors-t2i` (ChatGLM3-6B, SDXL UNet, 25 steps DPM++ 2M SDE, CFG 5.0, 1080x1350 portrait) on NVIDIA L4 GPU.\n\n")
        f.write(f"**Total Generated Images**: {len(all_records)} / 60 (5 images per batch across 12 batches)\n\n---\n\n")

        grouped = defaultdict(list)
        for r in all_records:
            grouped[r["batch"]].append(r)

        for b_idx in range(1, 13):
            b_name = f"batch{b_idx}"
            if b_name not in grouped:
                continue

            f.write(f"## {b_name.upper()}\n\n")
            for r in grouped[b_name]:
                f.write(f"### `{r['image_file']}` (Source: `{r['source_file']}`)\n\n")

                # Comparison Table: Original vs Krea 2 vs FLUX.2 Klein vs Kolors
                original_rel = f"../{r['source_relative']}"
                krea2_file = f"krea2_{b_name}_{r['clean_stem']}.png"
                krea2_rel = f"../generated_krea2/{krea2_file}"
                flux2_file = f"flux2_{b_name}_{r['clean_stem']}.png"
                flux2_rel = f"../generated_flux2/{flux2_file}"

                f.write("| Scraped Original | Krea 2 Turbo | FLUX.2 Klein | Kolors (ChatGLM3) |\n")
                f.write("| :---: | :---: | :---: | :---: |\n")
                f.write(f"| ![{r['source_file']}]({original_rel}) | ![{krea2_file}]({krea2_rel}) | ![{flux2_file}]({flux2_rel}) | ![{r['image_file']}]({r['image_file']}) |\n")
                f.write(f"| `{r['source_file']}` | `krea-2-turbo` (8 steps) | `flux2-klein-4b` (6 steps) | `kolors-t2i` (25 steps, CFG 5.0) |\n\n")

                f.write(f"- **Seed**: `{r.get('seed', 'N/A')}`\n")
                f.write(f"- **Size**: `{r.get('size', '1080x1350')}`\n")
                f.write(f"- **Steps**: `{r.get('steps', 25)}` | **CFG**: `{r.get('cfg', 5.0)}`\n\n")
                f.write(f"<details><summary><b>View Prompt & Description</b></summary>\n\n")
                f.write(f"#### Gemini Visual Description\n\n{r['description']}\n\n")
                f.write(f"#### Kolors Prompt\n\n```text\n{r['prompt']}\n```\n\n")
                f.write(f"</details>\n\n")
            f.write("---\n\n")


def main():
    parser = argparse.ArgumentParser(description="Generate 5 images per batch with Kolors.")
    parser.add_argument("--count", type=int, default=5, help="Number of photos per batch to generate (default: 5)")
    parser.add_argument("--size", type=str, default="1080x1350", help="Resolution WxH (default: 1080x1350)")
    parser.add_argument("--steps", type=int, default=25, help="Inference steps (default: 25)")
    parser.add_argument("--cfg", type=float, default=5.0, help="Guidance scale (default: 5.0)")
    parser.add_argument("--env", choices=["dev", "prod"], default="prod", help="Target environment (default: prod)")
    args = parser.parse_args()

    endpoint_url = KOLORS_URLS[args.env]
    api_key = API_KEYS[args.env]

    jsonl_path = Path("examples/scraped images/test/image_descriptions.jsonl")
    if not jsonl_path.exists():
        print(f"Error: {jsonl_path} does not exist.")
        sys.exit(1)

    out_dir = Path("examples/scraped images/test/generated_kolors")
    out_dir.mkdir(parents=True, exist_ok=True)

    batch_map = load_all_batch_descriptions(jsonl_path)

    # Build queue of target images: first `args.count` per batch
    queue = []
    for b_idx in range(1, 13):
        b_name = f"batch{b_idx}"
        if b_name not in batch_map:
            continue
        selected_records = batch_map[b_name][:args.count]
        for rec in selected_records:
            clean_stem = get_clean_stem(b_name, rec["filename"])
            img_name = f"kolors_{b_name}_{clean_stem}.png"
            img_path = out_dir / img_name
            prompt = build_kolors_prompt(rec["description"])
            seed = get_image_seed(b_name, clean_stem)
            queue.append({
                "batch": b_name,
                "clean_stem": clean_stem,
                "source_file": rec["filename"],
                "source_relative": rec["relative_path"],
                "image_file": img_name,
                "image_path": img_path,
                "prompt": prompt,
                "seed": seed,
                "size": args.size,
                "steps": args.steps,
                "cfg": args.cfg,
                "description": rec["description"]
            })

    total_target = len(queue)
    print(f"============================================================")
    print(f"Target: {total_target} images ({args.count} images per batch across 12 batches)")
    print(f"Model:  kolors-t2i ({args.steps} steps, CFG {args.cfg}, {args.size})")
    print(f"Env:    {args.env.upper()} ({endpoint_url})")
    print(f"Output: {out_dir}")
    print(f"============================================================")

    completed_records = []
    start_time = time.time()
    gen_times = []

    for idx, item in enumerate(queue, 1):
        img_path = item["image_path"]
        b_name = item["batch"]
        img_name = item["image_file"]
        src_file = item["source_file"]

        if img_path.exists() and img_path.stat().st_size > 10000:
            print(f"[{idx}/{total_target}] {b_name} -> {img_name} already exists. Skipping.")
            completed_records.append(item)
            continue

        elapsed_sec = time.time() - start_time
        if gen_times:
            avg_per_img = sum(gen_times) / len(gen_times)
            remaining_imgs = total_target - idx + 1
            eta_sec = avg_per_img * remaining_imgs
            eta_str = f"ETA: {int(eta_sec // 60)}m {int(eta_sec % 60):02d}s"
        else:
            eta_str = "ETA: calculating..."

        print(f"[{idx}/{total_target}] {b_name} -> {img_name} (src: {src_file}) | Elapsed: {int(elapsed_sec // 60)}m {int(elapsed_sec % 60):02d}s | {eta_str}")

        t_call_start = time.time()
        ok = generate_single_image(
            endpoint_url=endpoint_url,
            api_key=api_key,
            prompt=item["prompt"],
            output_path=img_path,
            seed=item["seed"],
            size=item["size"],
            steps=item["steps"],
            cfg=item["cfg"]
        )

        if ok:
            call_dur = time.time() - t_call_start
            gen_times.append(call_dur)
            completed_records.append(item)
            update_gallery_readme(out_dir, completed_records)
        else:
            print(f"  ❌ FAILED to generate {img_name}")

        time.sleep(0.5)

    total_time = time.time() - start_time
    print(f"============================================================")
    print(f"Kolors batch generation finished!")
    print(f"Total Duration: {int(total_time // 60)}m {int(total_time % 60):02d}s ({total_time:.2f}s)")
    print(f"Generated:      {len(completed_records)} / {total_target}")
    print(f"Catalog:        {out_dir / 'README.md'}")
    print(f"============================================================")


if __name__ == "__main__":
    main()
