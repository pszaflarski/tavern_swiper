#!/bin/bash
set -e

echo "Waiting for Kolors batch generation to finish (target: 60 images)..."
while true; do
    COUNT=$(ls -1 "examples/scraped images/test/generated_kolors"/*.png 2>/dev/null | wc -l || echo 0)
    if [ "$COUNT" -ge 60 ]; then
        echo "Kolors batch generation complete ($COUNT / 60)!"
        break
    fi
    sleep 15
done

echo "⚠️ WARNING: This command will interact with the PRODUCTION environment (tavern-swiper-prod)."
echo "Starting Z-Image Turbo batch generation in PROD..."
.venv/bin/python3 scripts/generate_batch_images_z_image.py --env prod --count 5
