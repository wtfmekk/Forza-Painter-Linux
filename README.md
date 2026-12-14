# Forza Painter Linux

Turn an image into a layered vinyl design for **Forza Horizon 6**. Generate the layers on your GPU, inspect the PNG preview, refine individual regions and export editable JSON.

The Python/Tk desktop app and Go generator run natively on Linux. **You can create and preview designs without Steam, Proton or a running game.** Optional live editor actions use Windows helpers in the game's existing Proton environment.

This is an unofficial community port, tested on CachyOS x86-64 with an NVIDIA RTX 3060, Python 3.14 and Go 1.24.12. Other distributions, GPUs and driver versions may work. The most extensively tested path is NVIDIA OpenCL.

[Install](#install-on-cachyos-or-arch-linux) · [First design](#create-your-first-design) · [Command line](#command-line) · [Game integration](#optional-fh6-integration) · [Credits](#credits-and-licences)

## What you can do

- **Generate** layered ellipses from transparent decals, logos and photographs. Choose a preset or set your own layer budget, resolution and search settings.
- **Inspect and refine** PNG previews, intermediate checkpoints and error heatmaps. Use Region Paint to focus extra detail on selected areas and reopen saved sessions.
- **Fit a layer budget** by compacting generated ellipse JSON into a separate output. Review the result because removing layers can change the image.
- **Work with text and existing designs** using font and character tools, text layout, full-shape JSON previews and configurable boundary masks.
- **Connect to FH6** for read-only export, template checks, import, restoration and optional session-specific livery limits.

## Install on CachyOS or Arch Linux

Use a writable folder in your home directory. The initial setup needs internet access for Go modules, Python wheels and upstream preview resources. Only the system package step requires administrator privileges.

### 1. Check your GPU and install build tools

Use the vendor OpenCL runtime that matches your installed graphics driver. For NVIDIA on Arch, the runtime package is typically `opencl-nvidia`. The OpenCL loader alone cannot provide a GPU.

```bash
sudo pacman -S --needed base-devel git go python python-pip tk pkgconf \
  opencl-headers ocl-icd clinfo vulkan-headers vulkan-icd-loader shaderc
clinfo -l
python3 -c 'import tkinter; print(tkinter.TkVersion)'
```

Check that `clinfo -l` lists your GPU. On NVIDIA, also check `nvidia-smi`. The generator links both graphics backends, so the Vulkan headers, loader and shader compiler are build requirements even when using OpenCL.

### 2. Build and launch

```bash
git clone https://github.com/wtfmekk/Forza-Painter-Linux.git
cd Forza-Painter-Linux
./setup.sh
./forza-painter-fh6/start_offline.sh --list-gpus
./forza-painter-fh6/start_app.sh
```

[Setup](setup.sh) builds the native generator and Vulkan shaders, cross-compiles the optional livery helper, creates a private Python environment in `forza-painter-fh6/.venv` and installs [pinned packages](forza-painter-fh6/requirements-linux.lock). It fetches the [upstream preview resources](https://github.com/bvzrays/forza-painter-fh6/tree/75cb365c2021ee8cd332b44757cd696234448a83/src/data/fh6_vinyl_resources) and checks their Git tree ID before extracting the meshes. Setup does not start or modify the game.

- To select a Python interpreter, run `PYTHON=python3.14 ./setup.sh`. Use the normal launcher afterward.
- For generation without full-shape preview resources, run `SKIP_VINYL_DATA=1 ./setup.sh`. Rerun setup without that variable to add them later.
- For larger interface text, run `./forza-painter-fh6/start_app.sh --ui-scale 1.5`.
- To update, close the app, back up your work, then run `git pull --ff-only` and `./setup.sh` from the repository root.

## Create your first design

The Generate tab and offline launcher accept 1–3,000 generated layers. Larger decals can appear to save in FH6 but fail to reload. Oversized requests stop before generation starts. Sharp Decals still defaults to 1,800.

For a 3,000-layer template, use at most **2,996** generated layers with four boundary masks, or **2,995** if the background is also visible. Reduce the budget further for any extra text or smaller surface limit. The Livery Limits override does not change the generator or import cap.

1. Open **Generate** and choose a PNG with a transparent background. A high-contrast logo makes a good first test.
2. Leave **Sharp Decals** selected. Choose a layer budget that fits your target surface, allowing space for any masks or additional text.
3. Start generation and inspect the periodic previews. Open the final JSON in **Preview** to check small gaps, corners and lettering.
4. Keep the original JSON before compacting or refining. Use a saved checkpoint to continue a longer job.

The [Sharp Decals preset](forza-painter-fh6/config/settings/g.%20Sharp%20Decals.ini) starts at 1,800 layers with 120,000 random samples, 5,000 mutations, a maximum resolution of 1,400 and previews every 50 layers. Its search samples different scales and edge directions, scores quantised geometry and rejects provably unsuitable proposals before GPU evaluation.

### Where your work goes

Paths below are relative to `forza-painter-fh6/`.

| Folder | Contents |
| --- | --- |
| `image/<extension>/` | Archived source images from the GUI |
| `out/<name>/<extension>/` | Generated JSON, checkpoints and previews |
| `runtime/` | Settings, sessions, backups and game-operation reports |
| `config/settings/` | Versioned generation presets |

These local work folders are excluded from Git except for the shared presets. **Back them up before deleting a checkout.** Region sessions can refer to absolute paths. Keep their original folders when possible.

## Command line

Run from the repository root. Replace the example image path with your own. The output argument is a filename prefix.

```bash
./forza-painter-fh6/start_offline.sh "$HOME/Pictures/logo.png" \
  --backend opencl --seed 3060 \
  --settings "forza-painter-fh6/config/settings/g. Sharp Decals.ini" \
  --output "$HOME/Pictures/vinyl/logo" \
  --preview "$HOME/Pictures/vinyl/logo.png"
```

Add `--resume "$HOME/Pictures/vinyl/logo.900.json"` for an existing 900-layer checkpoint and use a new output prefix. Keep the input, settings and seed consistent. Run `./forza-painter-fh6/start_offline.sh --help` for all options. The alternative `--backend vulkan` requires a working Vulkan driver.

## Optional FH6 integration

**Live imports and limit changes write to the running game process.** Game updates may break compatibility. Online compatibility is unverified. Use your own disposable designs, keep independent backups and review the game's rules before using these features. You can skip this section entirely for offline generation.

### Game Import (Proton)

1. Start FH6 through Steam at least once. The tested environment used Proton Experimental. Make sure `protontricks-launch` is available on your PATH.
2. Obtain `forza-painter-fh6-v1.9.7.exe` from [BVZRays’ upstream releases](https://github.com/bvzrays/forza-painter-fh6/releases). The bridge looks in `~/Downloads/` by default. Use **Choose Painter…** for another location. The default Steam App ID is `2483190`.
3. In **Create Vinyl Group**, open a disposable, editable template of ungrouped circles. Keep the editor unchanged. Enter its actual layer count in **Game Import (Proton)**.
4. Choose the JSON and decide whether to include four boundary masks. Count those layers in your budget. Select **Check template (read only)** and review the reported counts and backup location.
5. If the template and counts are correct, select **Import prepared JSON**. Inspect the result in the editor before saving. Use **Restore template backup** while the same session and template remain valid if you need to undo the import.

To export an editable group, keep it open and ungrouped, enter its layer count and choose **Export open group JSON… (read only)**. If any check fails, stop and inspect the reports before retrying. Do not post raw memory reports or personal designs in public issues.

### Livery Limits

The optional **Livery Limits** tab uses the [included helper](forza-painter-fh6/helpers/livery_limits/README.txt) through Proton. Scanning is read-only. Applying a custom limit affects all supported surfaces for the running session. Restoring the original limits does not remove artwork or restore a design. Restarting the game resets the override. Saving, reloading and sharing oversized designs are not guaranteed.

## Performance and reproducibility

On a Ryzen 5 5600X and RTX 3060 12 GB, the latest native generator produced a 965 × 965 transparent emblem with seed 3060 in the following median times. These are generator wall times including file writes. The 1,000-layer test disabled PNG previews.

| Workload | Runs per build | Before quantisation optimisation | Current |
| --- | ---: | ---: | ---: |
| 1,000 layers | 10 | 7.864 s | 7.769 s |
| 1,800 layers with previews | 8 | 15.285 s | 15.152 s |

The latest changes avoid redundant radius snapping and colour conversion. Output matched byte-for-byte across six test workloads, including resumed generation. CPU preparation overlaps GPU work, so CPU savings translate into smaller total speedups. Dense photos can take much longer. Different hardware, toolchains or drivers may produce different results.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| OpenCL error `-1001` or no devices | Run `clinfo -l` in the same terminal. Check the vendor runtime and device access, especially inside sandboxes. |
| Missing `OpenCL.pc`, Vulkan headers or `glslc` | Check `pkg-config --modversion OpenCL` and `glslc --version`. Install the development packages above and rerun setup. |
| Missing Tk or no matching Python wheel | Check the system Tk package and use Python 3.14 on x86-64. A virtual environment alone cannot supply Tk. |
| Missing shape previews | Rerun setup with access to the pinned upstream repository and without `SKIP_VINYL_DATA`. |
| Game helper unavailable | Check `command -v protontricks-launch`, the selected executable and Steam App ID. Leave the game editor open during checks. |

## Development

The [desktop app](forza-painter-fh6/src/linux_gui.py) orchestrates the [Go engine](forza-painter-geometrize-gpu/internal/engine) and [GPU backends](forza-painter-geometrize-gpu/internal/gpu). Run these checks after setup from the repository root.

```bash
(cd forza-painter-geometrize-gpu && go test ./... && go test -race ./internal/engine && go vet ./...)
(cd forza-painter-fh6/helpers/livery_limits && go test ./...)
(cd forza-painter-fh6 && .venv/bin/python -m pip install pytest && .venv/bin/python -m pytest -q)
```

For performance changes, compare the same image, seed, layer count, backend and preview settings. Check every checkpoint, final JSON and PNG. Report any visual tradeoffs separately.

## Credits and licences

This port builds on the work of the original developers and community researchers.

- **[BVZRays](https://github.com/bvzrays/forza-painter-fh6)** and contributors — the FH6 Painter application, editor workflow, generation tools and integration work. [Source revision](https://github.com/bvzrays/forza-painter-fh6/commit/75cb365c2021ee8cd332b44757cd696234448a83).
- **[zjl88858 / 神龟](https://github.com/zjl88858/forza-painter-geometrize-gpu)** — Go GPU geometry generator, OpenCL and Vulkan backends. [Source revision](https://github.com/zjl88858/forza-painter-geometrize-gpu/commit/894a26739234effd63caf96242e09099f408baab).
- **[AE / A-Dawg](https://github.com/forza-painter/forza-painter)** — original Forza Painter and importer.
- **[Sam Twidale](https://github.com/Tw1ddle/geometrize)** and **[Michael Fogleman](https://github.com/fogleman/primitive)** — Geometrize and Primitive, the foundations of the image approximation approach.
- **heyitshestia / Kloudy** — handmade and universal importer, font and vinyl resource work. See the [custom importer notice](forza-painter-fh6/LICENSE.custom-importer) for the shape-code researchers and community sources.
- **Tilted42o** — LLO v0.4.5 research behind the separate livery-limit helper. **[hjc4869](https://github.com/hjc4869)** contributed upstream GPU performance testing.
- **[wtfmekk](https://github.com/wtfmekk)** — Linux port, integration, testing and optimisation with OpenAI Codex assistance.

The original MIT notices are preserved in the [Painter licence](forza-painter-fh6/LICENSE), [custom importer licence](forza-painter-fh6/LICENSE.custom-importer) and [generator licence](forza-painter-geometrize-gpu/LICENSE). Separately obtained resources and software remain subject to their respective terms. This project is independent of Microsoft, Xbox and Playground Games.
