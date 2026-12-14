# Contributing to Forza Painter Linux

Bug reports, documentation fixes, test cases and code contributions are welcome. The native desktop app and generator can be developed without launching FH6. See the [project overview](README.md), [agent instructions](AGENTS.md) and [performance guide](docs/PERFORMANCE.md).

## Report a problem

Include your distribution, CPU, GPU, driver, Python and Go versions, the commit tested, steps to reproduce and what you expected. For generation issues include the backend, preset, input dimensions, transparency, layer count, seed and whether the job resumed. A tiny synthetic input you can share is ideal.

For GUI problems, include desktop scaling and whether you use Wayland or X11. For game integration, describe the game build, Proton version and the last successful check. Redact names, paths and account identifiers. Keep raw memory reports, template backups, private designs and credentials out of issues.

## Set up a development checkout

Fork the repository and clone your fork into a user-owned directory. Follow the [Linux prerequisites](README.md#install-on-cachyos-or-arch-linux). The tested environment uses Python 3.14 with Tk, Go 1.24.12, a C toolchain, OpenCL and Vulkan development files, and shaderc. Commands below start at the repository root.

```bash
git switch -c fix/describe-the-change
./setup.sh
forza-painter-fh6/.venv/bin/python -m pip install pytest
./forza-painter-fh6/start_offline.sh --list-gpus
./forza-painter-fh6/start_app.sh
```

Setup creates a private environment, builds the generator and helper, and retrieves the pinned preview resources. For work unrelated to full-shape previews you can use `SKIP_VINYL_DATA=1 ./setup.sh`. Restore the resources before running the full suite. Use the checkout launchers so you test the intended build.

After editing Go or shader sources, rebuild locally with `./forza-painter-geometrize-gpu/build-linux.sh`. The optional livery helper has its own build script at `forza-painter-fh6/helpers/livery_limits/build.sh`. Keep personal installations separate.

## Run checks

Run the checks relevant to your change. For changes spanning both components, run the entire set.

```bash
(cd forza-painter-fh6 && .venv/bin/python -m pytest -q)
(cd forza-painter-geometrize-gpu && go test ./... && go test -race ./internal/engine && go vet ./...)
(cd forza-painter-fh6/helpers/livery_limits && go test ./...)
git diff --check
git diff --cached --check
```

- **GUI and CLI** — exercise launch, file paths with spaces, cancellation and error handling. Check scrolling and scaling if you changed layouts. Keep background work off the Tk event loop.
- **Generation** — add a small reference test for boundary cases. Use `gofmt` on changed Go files. For GPU work check odd batch sizes and verify matching host and kernel layouts. Report which backends you actually exercised.
- **Optimisation** — follow the [benchmark protocol](docs/PERFORMANCE.md#paired-comparison). Preserve Sharp Decals defaults. Separate any quality or sample-count change from exact-output improvements.
- **Game integration** — test with mocks, synthetic reports and disposable files. No live write is required for a contribution. Never write to another person's running game without their explicit approval. Use only a disposable template with a verified backup for an authorised live test. Stop on a failed check or uncertain restore.
- **Documentation** — test commands where practical, check internal links and clearly label platform-specific instructions.

## Submit a pull request

Keep the change focused. Explain the user-visible problem, the approach and how a reviewer can reproduce the result. Include relevant tests, any skipped checks and remaining risks. For performance work provide per-run times, medians, device details and file comparison results. For visible changes include a sanitised screenshot or example when helpful.

Before pushing, inspect `git status --short` and `git diff --cached`. Exclude environments, binaries, downloaded meshes, images, output JSON, settings from personal sessions and game reports. Keep test fixtures small, redistributable and free of personal information. Preserve the [upstream notices](README.md#credits-and-licences) and credit new dependencies or borrowed code with a source and licence. Update the README for changes to installation, commands or defaults.

If you used an AI assistant, review its changes and run the same checks. Describe what you verified yourself and flag assumptions a reviewer should check.
