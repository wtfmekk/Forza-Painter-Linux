package engine

import (
	"math"
	"slices"
	"testing"

	"forza-painter-geometrize-go/internal/imageutil"
)

func TestDetailWeightsTrackContrastWithoutExpandingMask(t *testing.T) {
	target := []float32{
		0, 0, 0, 0,
		1, 1, 1, 1,
		1, 1, 1, 1,
		1, 1, 1, 1,
	}
	image := &imageutil.PreparedImage{
		Width: 4, Height: 1, Target: target, OpaqueMask: []uint8{0, 1, 1, 1},
	}
	weightTargetEdges(image)
	if expected := []uint8{0, 3, 1, 1}; !slices.Equal(image.OpaqueMask, expected) {
		t.Fatalf("weights = %v; want %v", image.OpaqueMask, expected)
	}
	angle, found := edgeTangent(image, 1, 0)
	if !found || math.Abs(float64(angle-90)) > 0.01 {
		t.Fatalf("vertical edge tangent = %v, found = %t", angle, found)
	}
	errorSum, totalWeight := computeTotalError(target, make([]float32, len(target)), image.OpaqueMask)
	if errorSum != 20 || totalWeight != 5 {
		t.Fatalf("weighted error = %v, total weight = %v; want 20, 5", errorSum, totalWeight)
	}
}
