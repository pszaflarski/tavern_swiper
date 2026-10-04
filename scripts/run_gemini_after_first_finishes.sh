#!/bin/bash
set -e

echo "============================================================"
echo "Monitoring DEV and PROD environments to run Gemini test on whichever finishes first."
echo "Dev completion target:  FLUX.1 Dev (60/60 images)"
echo "Prod completion target: Kolors (60/60) AND Z-Image Turbo (60/60 images)"
echo "============================================================"

DEV_FINISHED=0
PROD_FINISHED=0

while true; do
    KOLORS_COUNT=$(ls -1 "examples/scraped images/test/generated_kolors"/*.png 2>/dev/null | wc -l || echo 0)
    Z_IMAGE_COUNT=$(ls -1 "examples/scraped images/test/generated_z_image"/*.png 2>/dev/null | wc -l || echo 0)
    FLUX1_COUNT=$(ls -1 "examples/scraped images/test/generated_flux1"/*.png 2>/dev/null | wc -l || echo 0)

    # Check PROD completion
    if [ "$KOLORS_COUNT" -ge 60 ] && [ "$Z_IMAGE_COUNT" -ge 60 ]; then
        PROD_FINISHED=1
        break
    fi

    # Check DEV completion
    if [ "$FLUX1_COUNT" -ge 60 ]; then
        DEV_FINISHED=1
        break
    fi

    sleep 15
done

if [ "$PROD_FINISHED" -eq 1 ]; then
    echo "============================================================"
    echo "PROD environment finished first! (Kolors: $KOLORS_COUNT/60, Z-Image: $Z_IMAGE_COUNT/60 vs FLUX1: $FLUX1_COUNT/60)"
    echo "Launching Agent Router Gemini batch generation in PROD..."
    echo "⚠️ WARNING: This command will interact with the PRODUCTION environment (tavern-swiper-prod)."
    echo "============================================================"
    .venv/bin/python3 scripts/generate_batch_images_agent_router_gemini.py --env prod --count 5
else
    echo "============================================================"
    echo "DEV environment finished first! (FLUX1: $FLUX1_COUNT/60 vs Kolors: $KOLORS_COUNT/60, Z-Image: $Z_IMAGE_COUNT/60)"
    echo "Launching Agent Router Gemini batch generation in DEV..."
    echo "============================================================"
    .venv/bin/python3 scripts/generate_batch_images_agent_router_gemini.py --env dev --count 5
fi

echo "Agent Router Gemini evaluation generation completed successfully."
