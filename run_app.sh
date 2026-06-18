#!/usr/bin/env bash
# Launch LipSync Studio — a local web app (third-party tool) that connects to a
# running DaVinci Resolve Studio. Open Resolve first, then run this; your browser
# opens at http://127.0.0.1:8765
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$REPO_DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
cd "$REPO_DIR"
exec "$PY" -m lipsync_studio.server
