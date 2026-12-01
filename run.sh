#!/usr/bin/env bash
# Launch the reCameraLab desktop console.
set -e
cd "$(dirname "$0")"
exec python3 app.py "$@"
