#!/usr/bin/env bash
# Download just the three ComfyUI weights. Never overwrite an unexpected file.
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
target="${COMFY_DIR:-$root/ComfyUI}/models"
mkdir -p "$target"
cd "$target"
while read -r checksum name; do
  if [[ ! -f "$name" ]]; then
    if [[ "${1:-}" == --check ]]; then echo "Missing: $name" >&2; exit 1; fi
    mkdir -p "$(dirname "$name")"
    curl -fL --retry 3 --continue-at - -o "$name.part" \
      "https://huggingface.co/Comfy-Org/MiniMax-Music-3/resolve/main/$name"
    printf '%s  %s\n' "$checksum" "$name.part" | sha256sum --check -
    mv "$name.part" "$name"
  else
    printf '%s  %s\n' "$checksum" "$name" | sha256sum --check -
  fi
done < "$root/models.sha256"
