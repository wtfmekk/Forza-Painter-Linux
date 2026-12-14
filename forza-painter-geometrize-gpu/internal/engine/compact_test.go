package engine

import (
	"math"
	"testing"

	"forza-painter-geometrize-go/internal/imageutil"
	"forza-painter-geometrize-go/internal/model"
)

func TestDeletionCostMatchesBruteForceAfterAnotherLayerIsRemoved(t *testing.T) {
	image := &imageutil.PreparedImage{Width: 7, Height: 7, Target: make([]float32, 7*7*4)}
	for i := 0; i < len(image.Target); i += 4 {
		image.Target[i] = 0.3
		image.Target[i+3] = 1
	}
	shapes := []model.Shape{
		{Type: 1, Data: []float64{0, 0, 7, 7}, Color: []int{0, 0, 0, 255}},
		{Type: 16, Data: []float64{3, 3, 3, 1, 70}, Color: []int{255, 0, 0, 255}},
		{Type: 16, Data: []float64{3, 3, 2, 2, 0}, Color: []int{128, 0, 0, 100}},
		{Type: 16, Data: []float64{4, 3, 2, 2, 0}, Color: []int{0, 0, 0, 200}},
	}
	fit, err := newLayerFit(image, shapes)
	if err != nil {
		t.Fatal(err)
	}
	loss := func() float64 {
		var sum float64
		for i, value := range fit.canvas() {
			diff := float64(value - image.Target[i])
			sum += float64(fit.weights[i/4]) * diff * diff
		}
		return sum
	}
	check := func() {
		base := loss()
		for i := 1; i < len(shapes); i++ {
			if fit.layers[i].removed {
				continue
			}
			fit.layers[i].removed = true
			expected := loss() - base
			fit.layers[i].removed = false
			if math.Abs(fit.costs[i]-expected) > 1e-5 {
				t.Errorf("layer %d: deletion cost = %v; brute force = %v", i, fit.costs[i], expected)
			}
		}
	}
	check()
	compact, err := fit.compact(2)
	if err != nil {
		t.Fatal(err)
	}
	if len(compact) != 3 || compact[0].Type != 1 {
		t.Fatalf("expected background plus two ellipse layers: %v", compact)
	}
	check()
}
