# Forza Painter Linux

Forza Painter Linux converts images and lettering into editable vinyl groups for Forza Horizon 6. It moves the interface, image processing, previews, geometry search and editing to native Linux, where the original Windows Painter GUI failed to enumerate OpenCL devices under Proton. Game import still relies on Windows Painter helpers launched through Proton.

## Key Features

**Generation and editing**
- GPU geometry search in Go using NVIDIA OpenCL
- Default **Sharp Decals** preset for thin strokes, lettering, outlines and transparency
- PNG previews, JSON output and resumable numbered checkpoints
- Image preprocessing and refinement
- **Region Paint**: assign extra layers to selected areas, with exclusion zones, density heatmaps and checkpoint branching
- **Fit to layer budget**: compact a detailed design to a lower ellipse count

**Text**
- Typed text using installed fonts or font files, with font filtering and missing-glyph checks
- Tracing of existing text images and character libraries
- Colour, masks and layer-budget simplification
- Latin/Universal, Japanese, Korean and Chinese language choices

**Forza Horizon 6 integration**
- Vinyl import and export, including full FH6 shape data (type codes, scale, rotation, skew, masking, colour, transparency and layer order)
- Template restoration within the same game session
- Configurable per-surface livery limits

**Constraints**
- Export supports editable, ungrouped groups of 100–3,000 layers
- Grouped, locked and community designs, and unknown coordinate systems, are not supported
- Game import requires an external Windows helper running under Proton
- Online compatibility is **unverified**

## Architecture

```text
image / text
   │
   ▼
Python/Tk GUI ──► Go generator (OpenCL, GPU) ──► JSON + PNG previews
   │                                                   │
   │◄──────────── review / refine / fit ◄──────────────┘
   ▼
proton_import.py ──► protontricks-launch ──► Windows Painter helper ──► FH6
```

```text
native-linux/
├── forza-painter-fh6/                  # Application
│   ├── start_app.sh                    # Launcher
│   ├── bin/                            # Generator executable
│   ├── config/settings/                # Presets
│   ├── helpers/livery_limits/          # Livery limit helper
│   ├── linux/                          # Desktop and livery limit documentation
│   └── src/
│       ├── linux_gui.py                # Linux interface
│       ├── linux_desktop.py            # Desktop input and actions
│       ├── generator_backend.py        # Generator invocation
│       ├── gpu_devices.py              # Device handling
│       ├── geometry_json.py            # Geometry handling
│       ├── preprocess/                 # Image processing
│       ├── region_painter/             # Region Paint workflow and session state
│       ├── text/                       # Fonts, layout, tracing and text UI
│       ├── proton_import.py            # Game bridge
│       ├── fh6_typecode_*.py           # Shape formats
│       ├── fh6_shape_catalog.py        # Shape catalogue
│       └── livery_limits*.py           # Livery limit feature and UI
└── forza-painter-geometrize-gpu/       # Go generator
    ├── cmd/forza-painter-geometrize/   # CLI, backend, resume and compaction flags
    └── internal/
        ├── engine/                     # Search, mutation, quantisation, filtering,
        │                               # compaction and resume
        ├── gpu/                        # GPU evaluation
        ├── render/                     # Rendering
        └── output/                     # Export
```

## Prerequisites

**Tested environment**
- CachyOS, KDE/Wayland (Tk runs through XWayland)
- AMD Ryzen 5 5600X, NVIDIA RTX 3060 12 GB

**Generation**
- NVIDIA GPU with working OpenCL
- Go 1.24.12 (linux/amd64)
- OpenCL and Vulkan development headers, plus package configuration  
  `[TODO: list CachyOS package names; confirm whether Vulkan is required]`

**Application**
- System Python with Tk `[TODO: minimum Python version]`
- A private virtual environment containing:

| Package | Last recorded version |
|---|---|
| NumPy | 2.5.5 |
| OpenCV (headless) | 5.1.0 |
| Pillow | 13.0.0 |
| psutil | 7.2.2 |

**Game import and livery tools (optional for generation)**
- Forza Horizon 6 on Steam (App ID `2483190`) with Proton Experimental
- protontricks (`protontricks-launch`)
- Windows Painter 1.9.7 (`forza-painter-fh6-v1.9.7.exe`)  
  `[TODO: download source and how to configure its path]`

## Installation

1. Clone the repository.

   ```bash
   git clone [TODO: repository URL]
   cd [TODO: repository directory]/native-linux
   ```

2. Check that the GPU is visible.

   ```bash
   nvidia-smi -L
   clinfo -l
   ```

3. Build the generator. This overwrites any existing generator binary, so back it up first.

   ```bash
   cd forza-painter-geometrize-gpu
   export GOFLAGS=-buildvcs=false
   go build -o ../forza-painter-fh6/bin/forza-painter-geometrize-go ./cmd/forza-painter-geometrize
   cd ..
   ```

4. Create the Python environment at `forza-painter-fh6/.venv`.

   ```bash
   # [TODO: commands to create .venv and install the dependencies listed above]
   ```

5. Launch the application.

   ```bash
   ./forza-painter-fh6/start_app.sh
   ```

`[TODO: desktop menu entry installation steps]`

## Usage

Commands below are run from `native-linux/forza-painter-fh6/`.

### Launching

```bash
./start_app.sh                        # Open the GUI
./start_app.sh artwork.png            # Open an image in Generate
./start_app.sh design.json            # Open geometry in Game Import
./start_app.sh --ui-scale 1.5         # Override UI scale (0.75–2.5)
PYTHON=/path/to/python ./start_app.sh # Use a different Python interpreter
```

UI scale follows desktop DPI unless overridden.

Generator CLI: `[TODO: document command-line flags and an example invocation]`

### Generating artwork

1. Open an image, choose a preset and set the layer budget.
2. Generate and review the preview.
3. Use the final JSON once the search completes. Numbered intermediate files can be inspected or resumed.
4. Keep the source image with the geometry for later fitting and comparison.

The default preset is `config/settings/g. Sharp Decals.ini`:

| Setting | Value |
|---|---|
| Random samples | 120,000 |
| Mutations | 5,000 |
| Layers | 1,800 |
| Maximum resolution | 1,400 |
| Error grid | 64 |
| Detail search | On |
| Preview interval | 50 layers |
| Preprocessing | Off |

`saveEvery` controls intermediate PNG snapshots when a preview path is supplied.

As a reference point, 1,800 layers with previews took about 15 s on the tested hardware for a transparent 965 × 965 emblem. Other artwork will differ.

### Region Paint

1. Run a first pass using part of the total layer budget.
2. Draw rectangles or ellipses over areas that need more detail. Move, resize or rotate them as required.
3. Use **Exclude** to protect parts of a selection.
4. Allocate more layers to the selection, then compare the preview and heatmap.

Restoring a checkpoint and refining again creates a branch. Sessions are stored in `runtime/region-painter/`. Stored paths can be absolute, so reopen a session from its original folder.

### Fitting to a layer budget

Use **Fit to layer budget** in Generate to reduce a detailed design. It writes new files and will not overwrite existing ones. Keep the detailed original, and judge the result visually at its intended display size.

### Importing into FH6

1. In game, prepare a **disposable, editable, ungrouped** template with enough layers. Allow for the opaque background, if any, and the four optional boundary masks.
2. Open the JSON in Game Import and follow the import steps.
3. Inspect the result in game.

> [!WARNING]
> - If an import times out, the game state is uncertain. Inspect it before doing anything else.
> - Restore a template **before** closing or reopening the group or restarting FH6. Historical import plans cannot be reopened.
> - Never reuse a plan or memory addresses from another game session.

### Livery limits

- Default value 10,000, a 30,000 preset, or any whole number from 3,000 to 30,000
- Applies to all eleven surfaces together
- Nothing is applied by startup, scanning or preset selection
- Scans expire after ten minutes and are invalid after a game restart
- Restoring the original limits does not restore or delete design layers

### Controls

- The mouse wheel scrolls the widget under the pointer or its nearest scrollable parent.
- Numeric fields resist accidental wheel edits.
- In Region Paint, the wheel rotates the selection.

### Appearance tips

- Higher FH6 graphics quality can noticeably improve how vinyls look.
- Curved or raised panels can distort a design. Compare the source, rendered JSON, flat editor view and car surface before blaming the geometry.

## Development

Run from `native-linux/forza-painter-geometrize-gpu/`:

```bash
export GOFLAGS=-buildvcs=false
go test ./...
go test -race ./internal/engine
go vet ./...
go test ./internal/engine -run '^$' -bench SharpPrepare -count 5
```

- Exact-output mode is the default: performance changes must produce byte-identical JSON and PNG output.
- Preserve random draw order and evaluation order.
- Rerun `detail_radius_test.go` after changing Go version or architecture.

Python tests: `[TODO: test command]`

## Current Status and Roadmap

**Verified in game**
- Import and save/reload of image and text samples
- Template restoration
- One 1,996-layer front bumper stayed intact after restoring the stock limit and restarting

**Not yet verified**
- Save/reload of mixed-shape designs
- In-game appearance of every bundled shape
- Editing beyond the stock limit after a restart, all vehicle surfaces, sharing and online use

**Roadmap**
- [ ] Speed up candidate quantisation while keeping output identical
- [ ] Add differential tests for quantisation edge cases
- [ ] Profile GPU execution, queue waits, mutation and error-grid updates, including opaque workloads
- [ ] Verify mixed-shape persistence in game
- [ ] Test other desktop configurations
- [ ] Validate the offline package against the current source
- [ ] Investigate a fully native game bridge

## Credits

Based on:
- [`bvzrays/forza-painter-fh6`](https://github.com/bvzrays/forza-painter-fh6)
- [`zjl88858/forza-painter-geometrize-gpu`](https://github.com/zjl88858/forza-painter-geometrize-gpu)

The livery limit feature is based on the Livery Limit Override project. `[TODO: author and link]`

## License

`[TODO: license]`
