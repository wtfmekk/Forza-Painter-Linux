package engine

import (
	"forza-painter-geometrize-go/internal/imageutil"
	"forza-painter-geometrize-go/internal/model"
	"math"
	"testing"
)

func BenchmarkSharpPrepare(b *testing.B) {
	p := detailPipeline{image: &imageutil.PreparedImage{Width: 965, Height: 965}}
	blocks := make([]detailBlockData, 0, 40)
	var r detailSource
	r.Seed(3060)
	for n := 120000; n > 0; n -= detailBlock {
		size := min(n, detailBlock)
		block := detailBlockData{draws: make([]detailDraw, size), kept: make([]model.Candidate, 0, size)}
		for i := range block.draws {
			block.draws[i] = detailDraw{r.uniform(), r.unit() * 964, r.unit() * 964, 1, r.unit() * 360, r.unit(), r.unit()}
		}
		blocks = append(blocks, block)
	}
	b.ResetTimer()
	for range b.N {
		for i := range blocks {
			p.prepare(&blocks[i], 341.18)
		}
	}
}

func TestDetailRadiusMatchesPow(t *testing.T) {
	var r detailSource
	r.Seed(3060)
	for i := range 1024 {
		radius := float64(4 + r.unit()*4096)
		if i == 0 {
			radius = 4
		}
		logRadius := math.Log(radius)
		check := func(power float64) {
			got, want := detailRadius(radius, logRadius, power), float32(math.Pow(radius, power))
			if got != want {
				t.Fatalf("%g^%g: got %g want %g", radius, power, got, want)
			}
		}
		for _, power := range []float64{0, math.Nextafter(.5, 0), .5, math.Nextafter(.5, 1), math.Nextafter(1, 0)} {
			check(power)
		}
		for range 1024 {
			check(r.uniform())
		}
	}
}
