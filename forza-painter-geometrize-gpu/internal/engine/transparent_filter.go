package engine

import (
	"math"

	"forza-painter-geometrize-go/internal/model"
)

// A summed-area table lets us prove some candidates would fail the GPU's
// existing spill rule before uploading them. It never ranks candidates.
type transparentFilter struct {
	width, height int
	sum           []uint32
	sin, cos      [361]float64
}

func newTransparentFilter(width, height int, mask []uint8) *transparentFilter {
	f := &transparentFilter{
		width: width, height: height,
		sum: make([]uint32, (width+1)*(height+1)),
	}
	stride := width + 1
	for y := 0; y < height; y++ {
		var row uint32
		for x := 0; x < width; x++ {
			if mask[y*width+x] == 0 {
				row++
			}
			i := y*stride + x + 1
			f.sum[i+stride] = f.sum[i] + row
		}
	}
	for angle := range f.sin {
		f.sin[angle], f.cos[angle] = math.Sincos(float64(angle) * math.Pi / 180)
	}
	return f
}

func (f *transparentFilter) transparent(x0, y0, x1, y1 int) int {
	stride := f.width + 1
	return int(f.sum[y1*stride+x1] + f.sum[y0*stride+x0] -
		f.sum[y0*stride+x1] - f.sum[y1*stride+x0])
}

func (f *transparentFilter) impossible(c model.Candidate) bool {
	if c.ShapeType != 1 {
		return false
	}
	rx, ry := float64(max(1, c.RX)), float64(max(1, c.RY))
	// On the export grid all four adjacent pixel centers are within
	// sqrt(.5) of the center, inside even a unit-radius ellipse. For an
	// upper bound on pixel count, surround each covered center with a
	// disjoint unit square. In ellipse coordinates their union fits in
	// a rectangle of sides 2*(rx+1), 2*(ry+1), including rounding margin.
	// With at most 400 pixels, even one transparent pixel forces rejection.
	if (rx+1)*(ry+1) <= 100 {
		x, y := int(c.X), int(c.Y)
		return f.transparent(max(0, x-1), max(0, y-1), x+1, y+1) > 0
	}
	if rx*ry < 64 {
		return false
	}
	angle := int(c.Theta) // Detail search has already quantized the angle.
	sin, cos := f.sin[angle], f.cos[angle]
	x, y := float64(c.X), float64(c.Y)
	sc, ss := cos*cos, sin*sin
	ex := math.Sqrt(rx*rx*sc + ry*ry*ss)
	ey := math.Sqrt(rx*rx*ss + ry*ry*sc)

	// Use an expanded bound for the opaque-pixel upper limit. The extra
	// margin keeps CPU/GPU trig rounding from changing the rejection rule.
	x0 := max(0, int(math.Floor(x-ex-2)))
	y0 := max(0, int(math.Floor(y-ey-2)))
	x1 := min(f.width, int(math.Ceil(x+ex+2))+1)
	y1 := min(f.height, int(math.Ceil(y+ey+2))+1)
	opaqueUpper := (x1-x0)*(y1-y0) - f.transparent(x0, y0, x1, y1)
	if opaqueUpper == 0 {
		return true
	}

	// The four corners have ellipse-space distance at most .98, by the
	// triangle inequality. Every counted pixel center is strictly inside.
	hx := .49 / math.Sqrt(sc/(rx*rx)+ss/(ry*ry))
	hy := .49 / math.Sqrt(ss/(rx*rx)+sc/(ry*ry))
	x0 = max(0, int(math.Ceil(x-hx-.5)))
	y0 = max(0, int(math.Ceil(y-hy-.5)))
	x1 = min(f.width, int(math.Floor(x+hx-.5))+1)
	y1 = min(f.height, int(math.Floor(y+hy-.5))+1)
	if x0 >= x1 || y0 >= y1 {
		return false
	}
	spillLower := f.transparent(x0, y0, x1, y1)
	return spillLower > 64 || spillLower*400 > opaqueUpper
}

func (f *transparentFilter) keepPossible(candidates []model.Candidate) []model.Candidate {
	kept := candidates[:0]
	for _, candidate := range candidates {
		if !f.impossible(candidate) {
			kept = append(kept, candidate)
		}
	}
	// Leave one candidate to get the usual rejection sentinel on the GPU.
	if len(kept) == 0 && len(candidates) != 0 {
		return candidates[:1]
	}
	return kept
}
