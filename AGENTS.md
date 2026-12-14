# Working on Forza Painter Linux

These instructions cover the whole repository. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and checks, and [the performance guide](docs/PERFORMANCE.md) before changing generation. The [README](README.md#credits-and-licences) identifies the upstream projects, revisions and licences.

## Find the right code

| Task | Start here |
| --- | --- |
| Launch, tabs, scrolling and scaling | `forza-painter-fh6/start_app.sh`, `src/linux_gui.py`, `src/linux_desktop.py` |
| Offline CLI, subprocesses and GPU discovery | In the same app, `src/linux_offline.py`, `src/generator_backend.py`, `src/gpu_devices.py` |
| Image preparation, region sessions, text and JSON | App directories under `src/` named `preprocess/`, `region_painter/`, `text/`, plus `geometry_json.py` |
| Optional game actions | App files `src/proton_import.py`, `src/livery_limits*.py` and `helpers/livery_limits/` |
| Generator CLI and settings | `forza-painter-geometrize-gpu/cmd/forza-painter-geometrize/` and `internal/config/` |
| Sampling, scoring, compaction and resume | Generator directory `internal/engine/`, especially `detail_pipeline.go`, `detail_source.go`, `transparent_filter.go`, `compact.go` and `resume.go` |
| Device code | Generator directory `internal/gpu/` for OpenCL and Vulkan hosts plus OpenCL kernels, `shaders/*.comp` for Vulkan |

## Before editing

- Check the working tree and preserve unrelated changes. Work in this Linux checkout. Leave upstream clones, existing installations, personal artwork and saved designs alone.
- Use the private app environment and the repository build scripts. Run `./setup.sh` in a fresh writable checkout after checking the [prerequisites](README.md#install-on-cachyos-or-arch-linux). Setup downloads dependencies and builds into the checkout. Ask before system package changes.
- Keep generation, previews and text usable without Steam, Proton or a running game. Do not introduce Windows-only imports on native startup paths.
- Never perform live game writes without explicit user authorisation for that operation. Use a disposable template, preserve backups and stop on failed validation. Do not change game files, Steam prefixes or system access controls. Prefer mocks and fixtures for tests.

## Implementation rules

- **Python** — follow nearby conventions, keep Tk changes on the UI thread, pass subprocess arguments as lists and preserve cancellation, error reporting and paths containing spaces.
- **Go** — run `gofmt` on touched files. Preserve the seeded random sequence, conditional draws, proposal order, batch ordering, tie resolution and checkpoint semantics. Test worker changes with the race detector.
- **GPU** — keep host and kernel argument order, data layout, alignment and bounds in sync. Check edge batches and images with transparency. Rebuild affected shaders. Avoid fast math or reordered floating-point operations in the exact path without equivalence evidence.
- Keep **Sharp Decals** the GUI default. Preserve the preset, sample counts, scoring, geometry and export grid during runtime optimisation. A proposed quality tradeoff belongs in a separate opt-in experiment with an explicit visual comparison.
- Never discard candidates on a heuristic alone in the exact path. Demonstrate why rejection is safe and test against the reference implementation. Preserve the serial and general-purpose reference paths used by regression tests.

## Before handing off

1. Add a regression test for changed behaviour. Run the [relevant checks](CONTRIBUTING.md#run-checks) and document anything blocked. A missing OpenCL device is a limitation of that run.
2. For speed claims, compare production binaries on the same device using the [paired protocol](docs/PERFORMANCE.md#paired-comparison). Report CPU preparation separately. Compare **every** JSON, checkpoint and PNG byte-for-byte, including resumed jobs.
3. Keep experimental binaries separate. Before an authorised installation, confirm a repeatable end-to-end benefit without meaningful regressions, back up the working binary, verify the replacement and provide rollback instructions.
4. Inspect the staged diff. Exclude local paths, credentials, generated files, logs, game reports and personal inputs. Keep upstream licence notices and attribution. Update user-facing documentation when commands, defaults or dependencies change.
5. Summarise changed files, tests, measured results and unresolved limitations. Distinguish source edits from installation or publication.
