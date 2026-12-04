#!/bin/sh
# Runpod Serverless (Load balancer) entrypoint for MoneyPrinterTurbo.
#
# 1. Render config.toml from environment variables / Runpod Secrets.
#    Values are never echoed; do not add `set -x` here.
# 2. Optionally point storage/ at a network volume.
# 3. Start the FastAPI server (main.py) on 0.0.0.0:$PORT.
set -eu

cd /MoneyPrinterTurbo

export PORT="${PORT:-80}"
export PORT_HEALTH="${PORT_HEALTH:-$PORT}"

python deploy/runpod/render_config.py

# Keep generated videos on a Runpod network volume (mounted at /runpod-volume)
# so they survive worker scale-down, e.g. MPT_STORAGE_DIR=/runpod-volume/mpt-storage
if [ -n "${MPT_STORAGE_DIR:-}" ]; then
    mkdir -p "$MPT_STORAGE_DIR"
    if [ -d storage ] && [ ! -L storage ]; then
        # Carry over anything already in the image-local directory once.
        cp -an storage/. "$MPT_STORAGE_DIR"/ 2>/dev/null || true
        rm -rf storage
    fi
    ln -sfn "$MPT_STORAGE_DIR" storage
    echo "[runpod] storage -> $MPT_STORAGE_DIR"
fi

if [ "$PORT_HEALTH" != "$PORT" ]; then
    echo "[runpod] health checks on :$PORT_HEALTH forward to the API on :$PORT"
    python deploy/runpod/health_proxy.py &
fi

exec python main.py
