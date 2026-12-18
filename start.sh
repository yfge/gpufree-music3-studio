#!/usr/bin/env bash
# Run both processes in the foreground, under a supervisor if desired.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
export MUSIC_DATA="${MUSIC_DATA:-$PWD/data}"
mkdir -p "$MUSIC_DATA"
MUSIC_DATA="$(cd "$MUSIC_DATA" && pwd)"
export MUSIC_DATA
export PYTHONUNBUFFERED=1
comfy="${COMFY_DIR:-$PWD/ComfyUI}"
py="${MUSIC_PYTHON:-$PWD/.venv/bin/python}"
[[ -f "$comfy/main.py" && -x "$py" ]] || { echo "Check COMFY_DIR and MUSIC_PYTHON" >&2; exit 1; }
command -v ffmpeg >/dev/null
exec 9>"$MUSIC_DATA/studio.lock"
flock -n 9 || { echo "Already running" >&2; exit 1; }
"$py" - <<'PY'
import socket, aiohttp, torch
assert torch.cuda.is_available(), "CUDA unavailable"
print(torch.__version__, torch.cuda.get_device_name(0))
for port in (8188, 7860):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",port))
PY
mkdir -p "$MUSIC_DATA"/{output,input,tmp,user}
cleanup() {
  trap - EXIT TERM INT
  for pid in "${ui:-}" "${engine:-}"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
  done
  wait || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
"$py" "$comfy/main.py" --listen 127.0.0.1 --port 8188 --disable-auto-launch \
  --disable-metadata --disable-all-custom-nodes --disable-partner-nodes \
  --user-directory "$MUSIC_DATA/user" --output-directory "$MUSIC_DATA/output" \
  --input-directory "$MUSIC_DATA/input" --temp-directory "$MUSIC_DATA/tmp" &
engine=$!
"$py" studio.py &
ui=$!
wait -n "$engine" "$ui"
