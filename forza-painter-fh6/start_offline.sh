#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${PYTHON:-$root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]] && [[ -z "${PYTHON:-}" ]]; then
    echo "Private Python environment is missing. Run: bash $root/setup_linux.sh" >&2
    exit 1
fi
exec "$python_bin" "$root/src/linux_offline.py" "$@"
