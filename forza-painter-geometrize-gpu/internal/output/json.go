package output

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"

	"forza-painter-geometrize-go/internal/model"
)

func SaveGeometry(path string, shapes []model.Shape) error {
	payload := model.Geometry{Shapes: shapes}
	data, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	// Keep the previous checkpoint readable while the desktop app polls for output.
	file, err := os.CreateTemp(dir, ".geometry-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	_, writeErr := file.Write(data)
	closeErr := file.Close()
	if writeErr != nil {
		return writeErr
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(file.Name(), path)
}

func BuildOutputPath(basePath string, shapeCount int) string {
	ext := filepath.Ext(basePath)
	name := basePath[:len(basePath)-len(ext)]
	return fmt.Sprintf("%s.%d.json", name, shapeCount)
}

func BuildFinalOutputPath(basePath string) string {
	ext := filepath.Ext(basePath)
	name := basePath[:len(basePath)-len(ext)]
	return name + ".json"
}
