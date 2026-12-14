package engine

import (
	"math"
	"math/rand"
	"testing"

	"forza-painter-geometrize-go/internal/model"
)

func TestTransparencyScreenNeverDropsAValidEllipse(t *testing.T) {
	const width, height = 96, 64
	mask := make([]uint8, width*height)
	for y := 0; y < height; y++ {
		for x := 0; x < width; x++ {
			if x > 14 && x < 79 && (x*y)%37 != 0 {
				mask[y*width+x] = 1
			}
		}
	}
	filter := newTransparentFilter(width, height, mask)
	rng := rand.New(rand.NewSource(3060))
	rejected, valid := 0, 0
	for range 1000 {
		c := model.Candidate{ShapeType: 1, X: float32(rng.Intn(width)), Y: float32(rng.Intn(height)),
			RX: float32(rng.Intn(45) + 1), RY: float32(rng.Intn(45) + 1), Theta: float32(rng.Intn(361))}
		sin, cos := math.Sincos(float64(c.Theta) * math.Pi / 180)
		opaque, transparent := 0, 0
		for y := 0; y < height; y++ {
			for x := 0; x < width; x++ {
				dx, dy := float64(x)+.5-float64(c.X), float64(y)+.5-float64(c.Y)
				u := (dx*cos + dy*sin) / float64(c.RX)
				v := (-dx*sin + dy*cos) / float64(c.RY)
				if u*u+v*v <= 1 {
					if mask[y*width+x] == 0 {
						transparent++
					} else {
						opaque++
					}
				}
			}
		}
		accepted := opaque > 0 && transparent <= 64 && transparent*400 <= opaque
		if accepted {
			valid++
		}
		if filter.impossible(c) {
			rejected++
			if accepted {
				t.Fatalf("screen dropped valid ellipse %+v, opaque=%d, spill=%d", c, opaque, transparent)
			}
		}
	}
	if rejected == 0 || valid == 0 {
		t.Fatalf("expected a mix of outcomes: rejected=%d valid=%d", rejected, valid)
	}
}
