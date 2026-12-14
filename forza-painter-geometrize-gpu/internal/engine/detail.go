package engine

import (
	"math"
	"math/rand"

	"forza-painter-geometrize-go/internal/imageutil"
	"forza-painter-geometrize-go/internal/model"
)

// Sample across size ranges instead of drawing both radii uniformly. Thin
// candidates can follow strokes and borders while the original wide samples
// remain available for backgrounds and other large fills.
func addDetailGeometry(rng *rand.Rand, image *imageutil.PreparedImage, candidate *model.Candidate, maxRadius float32, thin, forceOpaque bool) {
	long := float32(math.Pow(float64(maxRadius), rng.Float64()))
	short := long * randRange(rng, 0.55, 1)
	if thin {
		short = long * randRange(rng, 0.12, 0.42)
		if angle, ok := edgeTangent(image, int(candidate.X), int(candidate.Y)); ok {
			candidate.Theta = angle + randRange(rng, -20, 20)
		}
	}
	candidate.RX = snapToValidRX(max(1, long))
	candidate.RY = snapToValidRX(max(1, short))
	if !forceOpaque && rng.Float32() < 0.4 {
		candidate.A = 1
	}
}

// Use the strongest RGBA channel so a chromatic edge or a cutout is also
// visible to the search. The shape's long axis follows the edge tangent.
func edgeTangent(image *imageutil.PreparedImage, x, y int) (float32, bool) {
	dx, dy, strength := targetGradient(image, x, y)
	if strength < 0.0025 {
		return 0, false
	}
	return float32(math.Atan2(float64(dy), float64(dx))*180/math.Pi) + 90, true
}

func targetGradient(image *imageutil.PreparedImage, x, y int) (dx, dy, strength float32) {
	left := (y*image.Width + max(0, x-1)) * 4
	right := (y*image.Width + min(image.Width-1, x+1)) * 4
	top := (max(0, y-1)*image.Width + x) * 4
	bottom := (min(image.Height-1, y+1)*image.Width + x) * 4
	for channel := 0; channel < 4; channel++ {
		gx := image.Target[right+channel] - image.Target[left+channel]
		gy := image.Target[bottom+channel] - image.Target[top+channel]
		if magnitude := gx*gx + gy*gy; magnitude > strength {
			dx, dy, strength = gx, gy, magnitude
		}
	}
	return dx, dy, strength
}

// Zero still means outside the target. Positive weights favor contrast
// boundaries in both the sampling grid and the analytical color fit.
func weightTargetEdges(image *imageutil.PreparedImage) {
	for i, weight := range image.OpaqueMask {
		if weight == 0 {
			continue
		}
		_, _, strength := targetGradient(image, i%image.Width, i/image.Width)
		switch {
		case strength >= 0.0225:
			image.OpaqueMask[i] = 3
		case strength >= 0.0036:
			image.OpaqueMask[i] = 2
		}
	}
}

func detailMutationSteps(candidate model.Candidate, move, radius float32, round int) (float32, float32) {
	// A fixed full-image step is too large for a narrow stroke. Keep at
	// least a pixel of movement so rounded candidates can still change.
	short := min(candidate.RX, candidate.RY)
	long := max(candidate.RX, candidate.RY)
	shrink := 1 + float32(round)*0.3
	return max(1, min(move, short*0.6)/shrink), max(1.26, min(radius, long*0.45)/shrink)
}

func quantizeBatch(candidates []model.Candidate, image *imageutil.PreparedImage, cfg model.Settings) {
	for i, candidate := range candidates {
		candidates[i] = quantizeCandidate(candidate, image.Width, image.Height, cfg.ForceOpaqueShapes, cfg.EnableMultiPrimitiveShapes)
	}
}
