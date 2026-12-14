#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
"${PYTHON:-python3}" -m venv "$root/.venv"
if compgen -G "$root/linux/wheels/*.whl" > /dev/null; then
    "$root/.venv/bin/python" -m pip install --no-index --find-links "$root/linux/wheels" -r "$root/requirements-linux.lock"
else
    "$root/.venv/bin/python" -m pip install -r "$root/requirements-linux.lock"
fi
"$root/.venv/bin/python" -c 'import tkinter, cv2, PIL, numpy, psutil; print("Native GUI and image dependencies are ready.")'
