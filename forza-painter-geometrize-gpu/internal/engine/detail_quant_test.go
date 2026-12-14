package engine

import (
	"forza-painter-geometrize-go/internal/model"
	"math"
	"testing"
)

func TestDetailQuantization(t *testing.T) {
	check := func(d detailDraw, rx, ry float32) {
		c := model.Candidate{ShapeType: 1, X: d.x, Y: d.y, Theta: d.theta, A: d.a, RX: snapToValidRX(rx), RY: snapToValidRX(ry)}
		want := quantizeCandidate(c, 965, 721, false, false)
		if got := detailCandidate(d, rx, ry, 965, 721); got != want {
			t.Fatalf("%+v rx=%g ry=%g got %+v want %+v", d, rx, ry, got, want)
		}
	}
	var r detailSource
	r.Seed(3060)
	for range 200000 {
		check(detailDraw{x: r.unit() * 964, y: r.unit() * 720, theta: r.unit()*760 - 380, a: r.unit()}, r.unit()*1400, r.unit()*1400)
	}
	for i := 0; i < 2048; i++ {
		for _, dir := range []float32{-1, 0, 1} {
			near := func(x float32) float32 {
				if dir == 0 {
					return x
				}
				return math.Nextafter32(x, dir*math.MaxFloat32)
			}
			x := float32(i) + .5
			check(detailDraw{x: near(x), y: near(x), theta: near(x - 720), a: near((float32(i%255) + .5) / 255)}, near(x*.63), near(1<<20))
		}
	}
}
