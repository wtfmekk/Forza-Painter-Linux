#!/usr/bin/env bash
# Build a user-owned checkout. No sudo or game access.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
app=forza-painter-fh6
for tool in git go glslc pkg-config cc tar; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. See README.md." >&2; exit 1; }
done
"${PYTHON:-python3}" -c 'import tkinter, venv'
bash forza-painter-geometrize-gpu/build-linux.sh
bash "$app/helpers/livery_limits/build.sh"
bash "$app/setup_linux.sh"

# Keep the upstream preview meshes separate from local artwork.
dest="$app/src/data/fh6_vinyl_resources"
if [[ ! -d "$dest/Vinyls" && "${SKIP_VINYL_DATA:-0}" != 1 ]]; then
    rev=75cb365c2021ee8cd332b44757cd696234448a83
    tmp=$(mktemp -d "$app/src/data/.preview.XXXXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    git init -q "$tmp"
    git -C "$tmp" fetch --no-tags --depth=1 "${PAINTER_UPSTREAM:-https://github.com/bvzrays/forza-painter-fh6.git}" "$rev"
    [[ $(git -C "$tmp" rev-parse FETCH_HEAD:src/data/fh6_vinyl_resources) == 50a3cdd12dcc672b05e711ab5a64e1ff9512bce2 ]]
    git -C "$tmp" archive FETCH_HEAD:src/data/fh6_vinyl_resources | tar -x -C "$tmp"
    mkdir -p "$dest"
    mv -T "$tmp/Vinyls" "$dest/Vinyls"
fi
echo "Ready. Run ./forza-painter-fh6/start_app.sh"
