#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 "${GO:-go}" build -buildvcs=false -trimpath -ldflags="-s -w" -o ../../bin/livery-limits-helper.exe .
