package engine

import (
	"encoding/json"
	"fmt"
	"math"
	"os"

	"forza-painter-geometrize-go/internal/imageutil"
	"forza-painter-geometrize-go/internal/model"
	"forza-painter-geometrize-go/internal/output"
	"forza-painter-geometrize-go/internal/render"
)

// CompactFile selects the most useful layers of a generated ellipse design.
// It evaluates the exported artwork with real alpha blending over the entire
// canvas, including any areas where a shape spills outside the source.
func CompactFile(imagePath, geometryPath, outputPath, previewPath string, limit int) error {
	outputs := []string{outputPath}
	if previewPath != "" {
		if previewPath == outputPath {
			return fmt.Errorf("preview and JSON must have different filenames")
		}
		outputs = append(outputs, previewPath)
	}
	for _, path := range outputs {
		if _, err := os.Lstat(path); err == nil {
			return fmt.Errorf("output already exists: %s", path)
		} else if !os.IsNotExist(err) {
			return err
		}
	}
	raw, err := os.ReadFile(geometryPath)
	if err != nil {
		return err
	}
	var geometry model.Geometry
	if err := json.Unmarshal(raw, &geometry); err != nil {
		return err
	}
	if len(geometry.Shapes) < 2 || !looksLikeBackground(geometry.Shapes[0]) {
		return fmt.Errorf("compaction requires a generated ellipse design with its original canvas")
	}
	dims := geometry.Shapes[0].Data
	if dims[2] < 1 || dims[2] > 4096 || dims[3] < 1 || dims[3] > 4096 {
		return fmt.Errorf("invalid geometry canvas; expected dimensions between 1 and 4096")
	}
	if limit < 1 || limit >= len(geometry.Shapes) {
		return fmt.Errorf("target must be between 1 and %d drawable layers", len(geometry.Shapes)-1)
	}
	image, err := imageutil.LoadAndPrepare(imagePath, int(max(dims[2], dims[3])))
	if err != nil {
		return err
	}
	if float64(image.Width) != dims[2] || float64(image.Height) != dims[3] {
		return fmt.Errorf("source image and geometry canvas dimensions differ")
	}
	fit, err := newLayerFit(image, geometry.Shapes)
	if err != nil {
		return err
	}
	shapes, err := fit.compact(limit)
	if err != nil {
		return err
	}
	if err := output.SaveGeometry(outputPath, shapes); err != nil {
		return err
	}
	if previewPath != "" {
		return render.SavePNG(previewPath, fit.canvas(), image.Width, image.Height)
	}
	return nil
}

const maxLayerCoverage = 8_000_000

type fitLayer struct {
	ink     [4]float64 // premultiplied RGBA
	pixels  []uint32
	removed bool
}

type layerFit struct {
	image    *imageutil.PreparedImage
	shapes   []model.Shape
	layers   []fitLayer
	costs    []float64
	offsets  []uint32
	covering []uint16
	weights  []uint8
	prefix   [][4]float64
	live     []uint16
}

func newLayerFit(image *imageutil.PreparedImage, shapes []model.Shape) (*layerFit, error) {
	if len(shapes) < 2 || len(shapes) > 10001 || image.Width > 4096 || image.Height > 4096 {
		return nil, fmt.Errorf("ellipse compaction supports up to 10,000 layers and a 4,096 pixel canvas")
	}
	n := image.Width * image.Height
	f := &layerFit{
		image: image, shapes: shapes, layers: make([]fitLayer, len(shapes)),
		costs: make([]float64, len(shapes)), offsets: make([]uint32, n+1),
		weights: make([]uint8, n), prefix: make([][4]float64, 0, len(shapes)),
		live: make([]uint16, 0, len(shapes)),
	}
	total := 0
	for i, shape := range shapes {
		if len(shape.Color) != 4 {
			return nil, fmt.Errorf("invalid RGBA color at layer %d", i)
		}
		for _, v := range shape.Color {
			if v < 0 || v > 255 {
				return nil, fmt.Errorf("invalid RGBA color at layer %d", i)
			}
		}
		a := float64(shape.Color[3]) / 255
		for c := 0; c < 3; c++ {
			f.layers[i].ink[c] = float64(shape.Color[c]) / 255 * a
		}
		f.layers[i].ink[3] = a
		if i == 0 {
			continue
		}
		if shape.Type != 16 || len(shape.Data) != 5 {
			return nil, fmt.Errorf("layer %d is not a generated ellipse", i)
		}
		for _, v := range shape.Data {
			if math.IsNaN(v) || math.IsInf(v, 0) || math.Abs(v) > 1e6 {
				return nil, fmt.Errorf("invalid geometry at layer %d", i)
			}
		}
		f.layers[i].pixels = ellipsePixels(shape.Data, image.Width, image.Height, maxLayerCoverage-total)
		if f.layers[i].pixels == nil {
			return nil, fmt.Errorf("ellipse compaction exceeded its pixel coverage budget")
		}
		total += len(f.layers[i].pixels)
		for _, pixel := range f.layers[i].pixels {
			f.offsets[pixel+1]++
		}
	}
	for p := range n {
		f.offsets[p+1] += f.offsets[p]
		_, _, strength := targetGradient(image, p%image.Width, p/image.Width)
		f.weights[p] = 1
		if strength >= 0.0225 {
			f.weights[p] = 3
		} else if strength >= 0.0036 {
			f.weights[p] = 2
		}
	}
	f.covering = make([]uint16, total)
	next := append([]uint32(nil), f.offsets[:n]...)
	for i := 1; i < len(f.layers); i++ {
		for _, pixel := range f.layers[i].pixels {
			f.covering[next[pixel]] = uint16(i)
			next[pixel]++
		}
	}
	for p := range n {
		if f.offsets[p] != f.offsets[p+1] {
			f.scorePixel(uint32(p), 1)
		}
	}
	return f, nil
}

// The rotated bounding box must cover the full ellipse, including its tips.
func ellipsePixels(data []float64, width, height, remaining int) []uint32 {
	x, y, rx, ry := data[0], data[1], max(1, data[2]), max(1, data[3])
	sin, cos := math.Sincos(data[4] * math.Pi / 180)
	ex, ey := math.Hypot(rx*cos, ry*sin), math.Hypot(rx*sin, ry*cos)
	x0, x1 := max(0, int(math.Floor(x-ex))), min(width-1, int(math.Ceil(x+ex)))
	y0, y1 := max(0, int(math.Floor(y-ey))), min(height-1, int(math.Ceil(y+ey)))
	result := make([]uint32, 0)
	for py := y0; py <= y1; py++ {
		dy := float64(py) + 0.5 - y
		for px := x0; px <= x1; px++ {
			dx := float64(px) + 0.5 - x
			u, v := (dx*cos+dy*sin)/rx, (-dx*sin+dy*cos)/ry
			if u*u+v*v <= 1 {
				if len(result) == remaining {
					return nil
				}
				result = append(result, uint32(py*width+px))
			}
		}
	}
	return result
}

func blendPixel(below, ink [4]float64) [4]float64 {
	t := 1 - ink[3]
	for c := range ink {
		ink[c] += below[c] * t
	}
	return ink
}

func (f *layerFit) scorePixel(p uint32, sign float64) {
	f.prefix = f.prefix[:0]
	f.live = f.live[:0]
	current := f.layers[0].ink
	for _, index := range f.covering[f.offsets[p]:f.offsets[p+1]] {
		layer := &f.layers[index]
		if layer.removed {
			continue
		}
		f.live = append(f.live, index)
		f.prefix = append(f.prefix, current)
		current = blendPixel(current, layer.ink)
	}
	var errorBefore [4]float64
	for c := range errorBefore {
		errorBefore[c] = current[c] - float64(f.image.Target[int(p)*4+c])
	}
	transmission := 1.0
	for i := len(f.live) - 1; i >= 0 && transmission > 0; i-- {
		index := f.live[i]
		before, ink := f.prefix[i], f.layers[index].ink
		var cost float64
		for c := range current {
			// Removing a layer replaces its contribution with the value
			// underneath. Layers above attenuate that difference.
			delta := (before[c]*ink[3] - ink[c]) * transmission
			cost += delta * (2*errorBefore[c] + delta)
		}
		f.costs[index] += sign * float64(f.weights[p]) * cost
		transmission *= 1 - ink[3]
	}
}

func (f *layerFit) compact(limit int) ([]model.Shape, error) {
	if limit < 1 || limit > len(f.layers)-1 {
		return nil, fmt.Errorf("cannot compact %d layers to %d", len(f.layers)-1, limit)
	}
	for count := len(f.layers) - 1; count > limit; count-- {
		weakest := 0
		for i := 1; i < len(f.layers); i++ {
			if !f.layers[i].removed && (weakest == 0 || f.costs[i] < f.costs[weakest]) {
				weakest = i
			}
		}
		layer := &f.layers[weakest]
		for _, p := range layer.pixels {
			f.scorePixel(p, -1)
		}
		layer.removed = true
		for _, p := range layer.pixels {
			f.scorePixel(p, 1)
		}
	}
	shapes := make([]model.Shape, 0, limit+1)
	for i, layer := range f.layers {
		if !layer.removed {
			shape := f.shapes[i]
			shape.Score = 0 // Historical prefix scores no longer describe this order.
			shapes = append(shapes, shape)
		}
	}
	return shapes, nil
}

func (f *layerFit) canvas() []float32 {
	canvas := make([]float32, len(f.image.Target))
	for p := range f.weights {
		current := f.layers[0].ink
		for _, i := range f.covering[f.offsets[p]:f.offsets[p+1]] {
			if !f.layers[i].removed {
				current = blendPixel(current, f.layers[i].ink)
			}
		}
		for c, v := range current {
			canvas[p*4+c] = float32(v)
		}
	}
	return canvas
}
