#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
out="${1:-../forza-painter-fh6/bin}"
mkdir -p "$out/shaders"
export CGO_ENABLED=1
export CGO_CFLAGS="${CGO_CFLAGS:-} -DCL_TARGET_OPENCL_VERSION=120 -DCL_DEPTH_STENCIL=0x10BE -DCL_UNORM_INT24=0x10DF"
for src in shaders/*.comp; do
    glslc -O --target-env=vulkan1.2 -fshader-stage=compute "$src" -o "$out/shaders/weights-v1-$(basename "$src").spv"
done
"${GO:-go}" build -buildvcs=false -o "$out/forza-painter-geometrize-go" ./cmd/forza-painter-geometrize
