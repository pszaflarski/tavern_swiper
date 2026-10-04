#!/usr/bin/env python3
"""
Generate Images Per Batch Using Krea 2 Turbo Dev Container.

Reads Gemini-generated descriptions from image_descriptions.jsonl,
selects unique photos per batch (without repeating any previously used prompts),
and generates 1024x1024 photorealistic images with Krea 2 Turbo on Cloud Run.

Naming Convention:
  krea2_{batch}_{image_id}.png  (e.g., krea2_batch1_image_02.png)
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
from typing import Dict, List, Optional, Set
from collections import defaultdict

KREA2_DEV_URL = os.environ.get(
    "KREA2_URL",
    "https://krea2-comfyui-dev-hhqol7siba-uc.a.run.app/v1/images/generations"
)
KREA2_API_KEY = os.environ.get(
    "IMAGE_API_KEY",
    "sk-tavern-img-dev-8f92b7c4a1e35d6092f1b4e7c3a8e9d2"
)

NEGATIVE_PROMPT = (
    "blurry, low quality, deformed, distorted, cartoon, anime, 3d render, "
    "illustration, painting, plastic skin, waxy skin, airbrushed, shiny skin, "
    "glossy highlights, bad hands, deformed hands, extra fingers, missing fingers, "
    "fused fingers, distorted fingers, malformed limbs, unnatural anatomy"
)

REALISM_SUFFIX = (
    "Captured on 35mm color negative film, authentic fine film grain, "
    "lifted soft shadows, low-contrast natural tone curve, soft directional light, "
    "candid unposed photography, photorealistic, natural anatomy, high detail."
)


def load_all_batch_descriptions(jsonl_path: Path) -> Dict[str, List[dict]]:
    """Load all descriptions grouped by batch."""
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


def build_krea_prompt(description: str) -> str:
    """Clean markdown markup into a rich narrative prompt for Qwen3-VL text encoder."""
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
    return f"Raw authentic candid photograph. {narrative} {REALISM_SUFFIX}"


def get_clean_stem(batch_name: str, filename: str) -> str:
    """Extract standard image identifier like 'image_01' or 'image_02'."""
    stem = Path(filename).stem
    # If stem starts with batch name (e.g. batch2_image_01), strip it
    prefix = f"{batch_name}_"
    if stem.lower().startswith(prefix.lower()):
        return stem[len(prefix):]
    return stem


def get_image_seed(batch_name: str, clean_stem: str) -> int:
    """Deterministic 6-digit seed for reproducible generation without collisions."""
    h = hashlib.md5(f"{batch_name}_{clean_stem}".encode("utf-8")).hexdigest()
    return (int(h[:8], 16) % 900000) + 100000


def generate_single_image(
    prompt: str,
    output_path: Path,
    seed: int = 42,
    size: str = "1024x1024",
    max_retries: int = 3
) -> bool:
    """Call Krea 2 Turbo ComfyUI API and write PNG output."""
    headers = {
        "Authorization": f"Bearer {KREA2_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "prompt": prompt,
        "size": size,
        "steps": 8,
        "cfg": 1.0,
        "seed": seed,
        "negative_prompt": NEGATIVE_PROMPT
    }

    for attempt in range(1, max_retries + 1):
        try:
            print(f" -> Calling Krea 2 (attempt {attempt}/{max_retries})...", end="", flush=True)
            t0 = time.time()
            resp = requests.post(KREA2_DEV_URL, headers=headers, json=payload, timeout=1200)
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
                time.sleep(4)
        except Exception as e:
            print(f" Error: {e}")
            time.sleep(4)

    return False


def update_gallery_readme(out_dir: Path, all_records: List[dict]):
    """Write or update gallery README with all generated images and prompts."""
    readme_path = out_dir / "README.md"
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("# Krea 2 Turbo — Generated Images Catalog\n\n")
        f.write("Generated using `krea-2-turbo` (8 steps, CFG 1.0, 1024x1024) on `krea2-comfyui-dev` (NVIDIA L4 GPU).\n\n")
        f.write(f"**Total Generated Images**: {len(all_records)}\n\n---\n\n")

        # Group by batch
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
                f.write(f"![{r['image_file']}]({r['image_file']})\n\n")
                f.write(f"- **Model**: `krea-2-turbo`\n")
                f.write(f"- **Source Image**: `{r['source_relative']}`\n")
                f.write(f"- **Seed**: `{r.get('seed', 'N/A')}`\n\n")
                f.write(f"<details><summary><b>View Original Description & Krea Prompt</b></summary>\n\n")
                f.write(f"#### Original Description\n\n{r['description']}\n\n")
                f.write(f"#### Krea 2 Prompt\n\n```text\n{r['prompt']}\n```\n\n")
                f.write(f"</details>\n\n")
            f.write("---\n\n")


def main():
    parser = argparse.ArgumentParser(description="Generate images with Krea 2 Turbo from batch prompts.")
    parser.add_argument("--count", type=int, default=None, help="Number of photos per batch to generate (default: all remaining)")
    parser.add_argument("--skip", type=int, default=0, help="Number of photos per batch to skip (default: 0)")
    parser.add_argument("--all", action="store_true", help="Generate all remaining photos across all batches")
    args = parser.parse_args()

    jsonl_path = Path("examples/scraped images/test/image_descriptions.jsonl")
    if not jsonl_path.exists():
        print(f"Error: {jsonl_path} does not exist.")
        sys.exit(1)

    out_dir = Path("examples/scraped images/test/generated_krea2")
    out_dir.mkdir(parents=True, exist_ok=True)

    batch_map = load_all_batch_descriptions(jsonl_path)

    # Collect metadata for all already existing images across previous runs
    all_gallery_records = []
    seen_prompts: Set[str] = set()

    for b_idx in range(1, 13):
        b_name = f"batch{b_idx}"
        if b_name not in batch_map:
            continue
        for rec in batch_map[b_name]:
            clean_stem = get_clean_stem(b_name, rec["filename"])
            img_name = f"krea2_{b_name}_{clean_stem}.png"
            img_path = out_dir / img_name
            if img_path.exists() and img_path.stat().st_size > 10000:
                prompt = build_krea_prompt(rec["description"])
                seen_prompts.add(rec["description"].strip())
                seed = get_image_seed(b_name, clean_stem)
                all_gallery_records.append({
                    "batch": b_name,
                    "source_file": rec["filename"],
                    "source_relative": rec["relative_path"],
                    "image_file": img_name,
                    "description": rec["description"],
                    "prompt": prompt,
                    "seed": seed,
                    "status": "cached"
                })

    print(f"Found {len(all_gallery_records)} existing generated images across previous runs.")

    # Build queue of images to generate
    queue = []
    for b_idx in range(1, 13):
        b_name = f"batch{b_idx}"
        if b_name not in batch_map:
            continue

        images_in_batch = batch_map[b_name]
        if args.count is not None:
            target_slice = images_in_batch[args.skip : args.skip + args.count]
        else:
            target_slice = images_in_batch[args.skip :]

        for rec in target_slice:
            clean_stem = get_clean_stem(b_name, rec["filename"])
            out_filename = f"krea2_{b_name}_{clean_stem}.png"
            out_file = out_dir / out_filename
            desc = rec["description"].strip()

            if out_file.exists() and out_file.stat().st_size > 10000:
                if desc not in seen_prompts:
                    seen_prompts.add(desc)
                    seed = get_image_seed(b_name, clean_stem)
                    all_gallery_records.append({
                        "batch": b_name,
                        "source_file": rec["filename"],
                        "source_relative": rec["relative_path"],
                        "image_file": out_filename,
                        "description": rec["description"],
                        "prompt": build_krea_prompt(rec["description"]),
                        "seed": seed,
                        "status": "cached"
                    })
                continue

            if desc in seen_prompts:
                print(f"Skipping {b_name}/{rec['filename']} - prompt already used!")
                continue

            seed = get_image_seed(b_name, clean_stem)
            krea_prompt = build_krea_prompt(rec["description"])

            queue.append({
                "batch": b_name,
                "batch_idx": b_idx,
                "clean_stem": clean_stem,
                "source_file": rec["filename"],
                "source_relative": rec["relative_path"],
                "out_filename": out_filename,
                "out_file": out_file,
                "desc": desc,
                "prompt": krea_prompt,
                "seed": seed
            })

    total_to_generate = len(queue)
    print(f"Queued {total_to_generate} remaining images to generate.")
    if total_to_generate == 0:
        print("All images are already generated! Updating catalog...")
        update_gallery_readme(out_dir, all_gallery_records)
        return

    est_hours = (total_to_generate * 28.6) / 3600.0
    print(f"Estimated Duration: ~{est_hours:.1f} hours ({total_to_generate * 28.6:.0f} seconds)")

    overall_start_time = time.time()
    start_time_str = time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(overall_start_time))
    print(f"Start Time: {start_time_str}\n")

    failed_images = []
    current_batch = None

    for idx, item in enumerate(queue, start=1):
        if item["batch"] != current_batch:
            current_batch = item["batch"]
            print(f"\n{'='*20} Processing {current_batch.upper()} {'='*20}")

        now = time.time()
        elapsed = now - overall_start_time
        completed = idx - 1
        if completed > 0:
            avg_per_img = elapsed / completed
            secs_remaining = avg_per_img * (total_to_generate - completed)
            m_rem, s_rem = divmod(int(secs_remaining), 60)
            h_rem, m_rem = divmod(m_rem, 60)
            eta_str = f"{h_rem}h {m_rem:02d}m" if h_rem > 0 else f"{m_rem}m {s_rem:02d}s"
        else:
            eta_str = "calculating..."

        m_elap, s_elap = divmod(int(elapsed), 60)
        h_elap, m_elap = divmod(m_elap, 60)
        elapsed_str = f"{h_elap}h {m_elap:02d}m" if h_elap > 0 else f"{m_elap}m {s_elap:02d}s"

        print(
            f"[{idx}/{total_to_generate}] {item['batch']} -> {item['out_filename']} "
            f"(src: {item['source_file']}) | Elapsed: {elapsed_str} | ETA: {eta_str}"
        )

        ok = generate_single_image(item["prompt"], item["out_file"], seed=item["seed"])
        if ok:
            seen_prompts.add(item["desc"])
            all_gallery_records.append({
                "batch": item["batch"],
                "source_file": item["source_file"],
                "source_relative": item["source_relative"],
                "image_file": item["out_filename"],
                "description": item["desc"],
                "prompt": item["prompt"],
                "seed": item["seed"],
                "status": "generated"
            })
        else:
            print(f" -> ERROR: Generation failed for {item['out_filename']}")
            failed_images.append(item["out_filename"])
            time.sleep(4)

        # Periodically update README every 5 images or on last item to keep catalog live
        if idx % 5 == 0 or idx == total_to_generate:
            update_gallery_readme(out_dir, all_gallery_records)

        time.sleep(2)

    # Final README update
    update_gallery_readme(out_dir, all_gallery_records)

    overall_end_time = time.time()
    elapsed_total = overall_end_time - overall_start_time
    end_time_str = time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(overall_end_time))
    mins, secs = divmod(int(elapsed_total), 60)
    hrs, mins = divmod(mins, 60)
    duration_str = f"{hrs}h {mins}m {secs}s" if hrs > 0 else f"{mins}m {secs}s"

    print("\n" + "=" * 60)
    print("All batch generations finished!")
    print(f"Start Time:     {start_time_str}")
    print(f"End Time:       {end_time_str}")
    print(f"Total Duration: {duration_str} ({elapsed_total:.2f}s)")
    print(f"Succeeded:      {len(queue) - len(failed_images)} / {len(queue)}")
    if failed_images:
        print(f"Failed ({len(failed_images)}): {', '.join(failed_images)}")
    print(f"Total Cataloged Images: {len(all_gallery_records)}")
    print(f"Output directory:       {out_dir}")
    print(f"Catalog README:         {out_dir / 'README.md'}")
    print("=" * 60)


if __name__ == "__main__":
    main()
