#!/usr/bin/env python3
"""
Sequential Image Description Generator using Gemini Vision (Google AI Studio API).

Processes images across batch1 through batch12 (or specified batches) and generates
detailed structured descriptions following a strict 4-part schema.

Usage:
  .venv/bin/python3 scripts/describe_images_gemini.py --api-key YOUR_API_KEY
  or:
  export GEMINI_API_KEY="YOUR_API_KEY"
  .venv/bin/python3 scripts/describe_images_gemini.py
"""

import os
import sys
import time
import json
import re
import argparse
from pathlib import Path
from typing import Dict, List, Optional

try:
    from google import genai
    from google.genai import types
except ImportError:
    print("Error: google-genai is not installed in the current environment.")
    print("Run with the project virtualenv: .venv/bin/python3 scripts/describe_images_gemini.py")
    sys.exit(1)


SYSTEM_PROMPT = """Analyze this image in meticulous detail. Provide a structured description adhering strictly to the following 4-section format:

**1. Subject & Pose**
- **Pose**: [Detailed description of body orientation, posture, action, gesture, where they are seated/standing, lean, arm placement, gaze, expression]
- **Body Type & Figure**: [Slender, athletic, curvy, build, frame, skin tone, visible features]
- **Facial Features & Makeup**: [Gaze, expression, eyes, eyeliner/eyeshadow, brows, contour, blush, lips/lip color]
- **Hair**: [Length, texture, color, parting, how it falls around the shoulders or face, styling]

**2. Outfit & Props**
- **[Main Outfit Item(s)]**:
  - Color: [Exact color/shade and transparency if applicable]
  - Style: [Garment type, neckline, sleeve length, fabric, patterns, embroidery, layers, fit]
- **Props**:
  - [List any physical objects, table items, accessories, drinks, jewelry, or held items]

**3. Setting & Background**
- [Detailed description of the environment, location type, indoor/outdoor, architectural features, windows, scenery, decor, furniture, background elements]

**4. Lighting, Framing & Photography**
- **Framing & Angle**: [Shot type e.g. medium close-up, full body, eye level, high angle, orientation]
- **Lighting**: [Lighting source, temperature, direction, shadows, highlights, ambient glow, bokeh]
- **Color Palette**: [Key colors, contrasts, tones present in the scene]

Important instructions:
- Output only the 4 numbered sections.
- Do not output any conversational preamble, intro or outro text.
- Fill out every bullet point thoroughly with realistic, precise descriptions based on what is visible in the photo."""


def natural_sort_key(s: Path):
    """Sort filenames with numbers naturally (e.g. batch1, batch2, ... batch10)."""
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', str(s))]


def get_image_list(base_dir: Path, batches: Optional[List[str]] = None) -> List[Path]:
    """Find all jpg/png images in batch directories."""
    all_images = []
    
    # Locate batch directories
    batch_dirs = [d for d in base_dir.iterdir() if d.is_dir() and re.match(r"^batch\d+$", d.name, re.IGNORECASE)]
    batch_dirs.sort(key=natural_sort_key)
    
    if batches:
        selected_batches = set(b.lower() for b in batches)
        batch_dirs = [d for d in batch_dirs if d.name.lower() in selected_batches]
    
    for b_dir in batch_dirs:
        images = [f for f in b_dir.iterdir() if f.is_file() and f.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp')]
        images.sort(key=natural_sort_key)
        all_images.extend(images)
        
    return all_images


def load_existing_results(jsonl_path: Path) -> Dict[str, dict]:
    """Load previously completed results from JSONL file for resume capability."""
    results = {}
    if jsonl_path.exists():
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        record = json.loads(line)
                        if "relative_path" in record and record.get("description"):
                            results[record["relative_path"]] = record
                    except json.JSONDecodeError:
                        continue
    return results


def append_result(jsonl_path: Path, md_path: Path, record: dict):
    """Append a single record immediately to both JSONL and Markdown files."""
    # Append to JSONL
    with open(jsonl_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    
    # Append to Markdown
    with open(md_path, "a", encoding="utf-8") as f:
        f.write(f"\n## Image: `{record['relative_path']}`\n\n")
        f.write(f"**Batch**: {record['batch']}  \n")
        f.write(f"**Filename**: `{record['filename']}`  \n\n")
        f.write(record["description"].strip() + "\n\n")
        f.write("---\n")


def rebuild_markdown(jsonl_path: Path, md_path: Path, model_name: str):
    """Rebuild markdown sorted naturally by batch and image name from JSONL."""
    if not jsonl_path.exists():
        return
    records = {}
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rec = json.loads(line)
                    if rec.get("relative_path") and rec.get("description"):
                        records[rec["relative_path"]] = rec
                except json.JSONDecodeError:
                    continue

    sorted_keys = sorted(records.keys(), key=lambda p: natural_sort_key(Path(p)))

    # Re-write clean JSONL with unique valid records
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for k in sorted_keys:
            f.write(json.dumps(records[k], ensure_ascii=False) + "\n")

    # Write sorted markdown
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# Image Descriptions\n\n")
        f.write(f"Generated using Gemini Vision (`{model_name}`). Total Descriptions: {len(sorted_keys)}\n\n---\n")
        for k in sorted_keys:
            rec = records[k]
            f.write(f"\n## Image: `{rec['relative_path']}`\n\n")
            f.write(f"**Batch**: {rec['batch']}  \n")
            f.write(f"**Filename**: `{rec['filename']}`  \n\n")
            f.write(rec["description"].strip() + "\n\n")
            f.write("---\n")


def describe_image(client: genai.Client, model_name: str, image_path: Path, max_retries: int = 5) -> str:
    """Call Gemini Vision API with retry backoff for rate limits."""
    suffix = image_path.suffix.lower()
    mime_type = "image/jpeg"
    if suffix == ".png":
        mime_type = "image/png"
    elif suffix == ".webp":
        mime_type = "image/webp"

    with open(image_path, "rb") as f:
        image_bytes = f.read()

    image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)

    retries = 0
    backoff = 2.0
    while retries <= max_retries:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[
                    image_part,
                    SYSTEM_PROMPT
                ]
            )
            if response.text and response.text.strip():
                return response.text.strip()
            if response.candidates and response.candidates[0].content:
                parts_text = "".join(
                    [p.text for p in response.candidates[0].content.parts if getattr(p, "text", None)]
                ).strip()
                if parts_text:
                    return parts_text
            raise RuntimeError("Empty response text returned from model")
        except Exception as e:
            err_msg = str(e)
            retries += 1
            if retries > max_retries:
                raise RuntimeError(f"Failed after {max_retries} retries: {err_msg}")
            
            # Check for rate limiting
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg or "rate limit" in err_msg.lower():
                wait_time = backoff * (2 ** (retries - 1))
                print(f"\n[Rate Limit / 429] Waiting {wait_time:.1f}s before retry {retries}/{max_retries}...")
                time.sleep(wait_time)
            else:
                print(f"\n[API Error] {err_msg}. Retrying in {backoff}s ({retries}/{max_retries})...")
                time.sleep(backoff)


def main():
    parser = argparse.ArgumentParser(description="Describe images sequentially using Gemini Vision API.")
    parser.add_argument("--api-key", help="Gemini API Key (or set GEMINI_API_KEY environment variable)")
    parser.add_argument("--model", default="gemini-3.8-flash", help="Gemini model name (default: gemini-3.8-flash)")
    parser.add_argument("--input-dir", default="examples/scraped images/test/downloaded_images", help="Base images directory")
    parser.add_argument("--output-dir", default="examples/scraped images/test", help="Output directory for results")
    parser.add_argument("--batch", nargs="*", help="Optional specific batches to run (e.g. --batch batch1 batch2)")
    parser.add_argument("--limit", type=int, default=None, help="Limit total images processed (for testing)")
    parser.add_argument("--delay", type=float, default=1.5, help="Delay in seconds between requests (default: 1.5s)")
    parser.add_argument("--no-resume", action="store_true", help="Do not resume from existing results (re-run all)")

    args = parser.parse_args()

    api_key = (
        args.api_key
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GOOGLE_API_KEY")
        or os.environ.get("GOOGLE_AI_STUDIO_API_KEY")
    )

    if not api_key:
        # Check services/agent_router/.env
        agent_router_env = Path("services/agent_router/.env")
        if agent_router_env.exists():
            try:
                from dotenv import dotenv_values
                env_vals = dotenv_values(agent_router_env)
                api_key = (
                    env_vals.get("GOOGLE_AI_STUDIO_API_KEY")
                    or env_vals.get("GEMINI_API_KEY")
                    or env_vals.get("GOOGLE_API_KEY")
                )
                if api_key:
                    print("Loaded API key from services/agent_router/.env")
            except Exception:
                pass

    if not api_key:
        print("ERROR: No API key found.")
        print("Please provide it via --api-key or export GEMINI_API_KEY=\"your_key\"")
        sys.exit(1)

    base_dir = Path(args.input_dir).resolve()
    if not base_dir.exists():
        print(f"ERROR: Input directory does not exist: {base_dir}")
        sys.exit(1)

    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "image_descriptions.jsonl"
    md_path = out_dir / "image_descriptions.md"

    # Setup client
    client = genai.Client(api_key=api_key)

    # Collect images
    images = get_image_list(base_dir, batches=args.batch)
    if args.limit:
        images = images[:args.limit]

    total_images = len(images)
    print(f"Found {total_images} images to process across selected batches.")
    print(f"Using model: {args.model}")
    print(f"Results will be written to:")
    print(f"  - Markdown: {md_path}")
    print(f"  - JSONL:    {jsonl_path}")

    # Resume handling
    existing_results = {}
    if not args.no_resume:
        existing_results = load_existing_results(jsonl_path)
        if existing_results:
            print(f"Resuming: Found {len(existing_results)} already completed images.")

    # Init markdown header if not exists
    if not md_path.exists():
        with open(md_path, "w", encoding="utf-8") as f:
            f.write("# Image Descriptions\n\n")
            f.write(f"Generated using Gemini Vision (`{args.model}`).\n\n---\n")

    processed = 0
    skipped = 0

    for idx, img_path in enumerate(images, start=1):
        rel_path = str(img_path.relative_to(base_dir))
        batch_name = img_path.parent.name
        filename = img_path.name

        if not args.no_resume and rel_path in existing_results:
            skipped += 1
            continue

        print(f"[{idx}/{total_images}] Processing {rel_path}...", end="", flush=True)

        try:
            start_time = time.time()
            desc = describe_image(client, args.model, img_path)
            elapsed = time.time() - start_time

            record = {
                "batch": batch_name,
                "filename": filename,
                "relative_path": rel_path,
                "full_path": str(img_path),
                "model": args.model,
                "description": desc,
                "timestamp": time.time(),
                "elapsed_seconds": round(elapsed, 2)
            }

            append_result(jsonl_path, md_path, record)
            processed += 1
            print(f" Done ({elapsed:.1f}s)")

            # Polite delay to prevent rate limits
            if args.delay > 0:
                time.sleep(args.delay)

        except Exception as e:
            print(f" FAILED: {e}")

    # Rebuild and sort markdown cleanly by batch and image name
    print("\nSorting and synchronizing markdown output...")
    rebuild_markdown(jsonl_path, md_path, args.model)

    print("\n" + "="*50)
    print(f"Processing Complete!")
    print(f"Newly processed: {processed}")
    print(f"Previously skipped: {skipped}")
    print(f"Total in run: {total_images}")
    print(f"Output files:")
    print(f"  - {md_path}")
    print(f"  - {jsonl_path}")
    print("="*50)


if __name__ == "__main__":
    main()
