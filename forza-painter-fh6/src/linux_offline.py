"""Native offline entry point. Never imports or invokes the game memory helpers."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess

from app_paths import ROOT
from generator_backend import GENERATOR_EXE, build_generator_env, parse_settings, validate_generation_layers
from gpu_devices import list_gpu_devices


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline image-to-vinyl JSON and PNG generation")
    parser.add_argument("image", nargs="?", type=Path)
    parser.add_argument("--list-gpus", action="store_true")
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--output", type=Path, help="Output prefix; omit .json")
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--backend", choices=("opencl", "vulkan"), default="opencl")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--resume", type=Path)
    args = parser.parse_args(argv)
    if args.list_gpus:
        devices = list_gpu_devices(refresh=True)
        for device in devices:
            print(f"{device.platform_name}: {device.label}")
        if not devices:
            print("No OpenCL GPUs found in this session.")
        return 0 if devices else 1
    if args.image is None or args.settings is None or args.output is None:
        parser.error("image, --settings and --output are required for generation")
    for path in (args.image, args.settings, args.resume):
        if path is not None and not path.is_file():
            parser.error(f"File does not exist: {path}")
    try:
        validate_generation_layers(parse_settings(args.settings).get("stopAt", "3000"))
    except ValueError as exc:
        parser.error(str(exc))
    if not GENERATOR_EXE.is_file():
        parser.error(f"Build the native generator first: {GENERATOR_EXE}")
    output = args.output.expanduser().resolve()
    preview = (args.preview or Path(str(output) + ".png")).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    preview.parent.mkdir(parents=True, exist_ok=True)
    command = [str(GENERATOR_EXE), "--backend", args.backend,
               "--settings", str(args.settings.resolve()), "--output", str(output),
               "--preview", str(preview), "--seed", str(args.seed)]
    if args.resume:
        command += ["--resume", str(args.resume.resolve())]
    command.append(str(args.image.resolve()))
    try:
        return subprocess.call(command, cwd=ROOT, env=build_generator_env())
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        print(f"Unable to run native generator: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
