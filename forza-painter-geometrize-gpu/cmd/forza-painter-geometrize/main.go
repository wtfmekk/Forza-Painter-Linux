package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"forza-painter-geometrize-go/internal/engine"
)

func main() {
	fmt.Println("Version: v1.2-Canary-20260613")
	settingsPath := flag.String("settings", "", "Path to settings ini file")
	profile := flag.String("profile", "", "Profile name fragment under ./settings")
	outputPath := flag.String("output", "", "Output path prefix (default: input image path)")
	previewPath := flag.String("preview", "", "Optional preview PNG output path")
	seed := flag.Int64("seed", 0, "Optional RNG seed for reproducible output")
	backend := flag.String("backend", "opencl", "GPU backend: opencl (default) or vulkan")
	resumePath := flag.String("resume", "", "Resume from a saved geometry checkpoint JSON")
	preserveResume := flag.Bool("preserve-resume", false, "Preserve resumed shapes and background for additive region refinement")
	compactFrom := flag.String("compact-from", "", "Reduce an existing ellipse JSON to a smaller layer budget")
	compactTo := flag.Int("compact-to", 0, "Target number of drawable layers for --compact-from")
	flag.Parse()
	applyTrailingOptions(flag.Args()[1:], settingsPath, profile, outputPath, previewPath, seed, backend, resumePath)

	if flag.NArg() < 1 {
		fmt.Println("Usage: forza-painter-geometrize [--backend opencl|vulkan] [--settings path.ini|--profile name] [--output path] [--preview path] [--seed n] [--resume checkpoint.json] <image-path>")
		os.Exit(1)
	}

	imagePath := flag.Arg(0)
	if *compactFrom != "" || *compactTo != 0 {
		if *compactFrom == "" || *compactTo < 1 || *outputPath == "" {
			fmt.Println("Compaction requires --compact-from, --compact-to and --output before the source image.")
			os.Exit(1)
		}
		if err := engine.CompactFile(imagePath, *compactFrom, normalizeOutput(*outputPath), normalizePreviewPath(*previewPath), *compactTo); err != nil {
			fmt.Printf("Error: %v\n", err)
			os.Exit(1)
		}
		fmt.Println("FINISHED")
		return
	}
	absRoot, _ := os.Getwd()

	opts := engine.Options{
		ImagePath:      imagePath,
		SettingsPath:   *settingsPath,
		Profile:        *profile,
		OutputPath:     normalizeOutput(*outputPath),
		PreviewPath:    normalizePreviewPath(*previewPath),
		WorkspaceRoot:  absRoot,
		Seed:           *seed,
		Backend:        *backend,
		ResumePath:     *resumePath,
		PreserveResume: *preserveResume,
	}

	if err := engine.Run(opts); err != nil {
		fmt.Printf("Error: %v\n", err)
		os.Exit(1)
	}

	fmt.Println("FINISHED")
}

func normalizeOutput(path string) string {
	if path == "" {
		return ""
	}
	if filepath.IsAbs(path) {
		return path
	}
	abs, err := filepath.Abs(path)
	if err != nil {
		return path
	}
	return abs
}

func normalizePreviewPath(path string) string {
	abs := normalizeOutput(path)
	if abs == "" {
		return ""
	}
	if strings.HasSuffix(abs, string(os.PathSeparator)) {
		return filepath.Join(abs, "preview.png")
	}
	if info, err := os.Stat(abs); err == nil && info.IsDir() {
		return filepath.Join(abs, "preview.png")
	}
	return abs
}

func applyTrailingOptions(extra []string, settingsPath, profile, outputPath, previewPath *string, seed *int64, backend *string, resumePath *string) {
	for i := 0; i < len(extra); i++ {
		arg := extra[i]
		next := func() (string, bool) {
			if i+1 >= len(extra) {
				return "", false
			}
			i++
			return extra[i], true
		}

		switch arg {
		case "--settings", "-settings":
			if v, ok := next(); ok {
				*settingsPath = v
			}
		case "--profile", "-profile":
			if v, ok := next(); ok {
				*profile = v
			}
		case "--output", "-output":
			if v, ok := next(); ok {
				*outputPath = v
			}
		case "--preview", "-preview":
			if v, ok := next(); ok {
				*previewPath = v
			}
		case "--seed", "-seed":
			if v, ok := next(); ok {
				var parsed int64
				if _, err := fmt.Sscanf(v, "%d", &parsed); err == nil {
					*seed = parsed
				}
			}
		case "--backend", "-backend":
			if v, ok := next(); ok {
				*backend = v
			}
		case "--resume", "-resume":
			if v, ok := next(); ok {
				*resumePath = v
			}
		}
	}
}
