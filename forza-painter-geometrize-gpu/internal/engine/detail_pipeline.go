package engine

import (
	"math"
	"runtime"
	"sync"

	"forza-painter-geometrize-go/internal/gpu"
	"forza-painter-geometrize-go/internal/imageutil"
	"forza-painter-geometrize-go/internal/model"
)

// Keep the serial random stream (including conditional edge draws) intact.
// As soon as a block has its random numbers, workers can independently
// build, snap and screen it. GPU batches are consumed in original order.
const (
	detailBlock   = 3 * 1024
	blocksPerEval = 5
	sampleBins    = 8192
	noTangent     = -1000
)

type sampleCell struct{ x, y, w, h float32 }
type detailDraw struct {
	power                float64
	x, y, a, theta, u, v float32
}
type detailBlockData struct {
	draws []detailDraw
	kept  []model.Candidate
	done  chan struct{}
}
type detailPipeline struct {
	image   *imageutil.PreparedImage
	filter  *transparentFilter
	workers int
	tangent []float32
	cells   []sampleCell
	bins    [sampleBins]int
	blocks  []detailBlockData
	batch   []model.Candidate
}

func newDetailPipeline(cfg model.Settings, im *imageutil.PreparedImage, filter *transparentFilter) *detailPipeline {
	threads := runtime.GOMAXPROCS(0)
	if cfg.MaxThreads > 0 {
		threads = min(threads, cfg.MaxThreads)
	}
	if !cfg.DetailSearch || cfg.EnableMultiPrimitiveShapes || cfg.RandomSamples < 2*detailBlock || threads < 3 {
		return nil
	}
	// Reserve one producer and the caller that drives the GPU.
	p := &detailPipeline{
		image: im, filter: filter, workers: min(4, threads-2),
		blocks: make([]detailBlockData, 1+(cfg.RandomSamples-1)/detailBlock),
		batch:  make([]model.Candidate, 0, min(cfg.RandomSamples, detailBlock*blocksPerEval)),
	}
	for i := range p.blocks {
		n := min(detailBlock, cfg.RandomSamples-i*detailBlock)
		p.blocks[i] = detailBlockData{draws: make([]detailDraw, n), kept: make([]model.Candidate, 0, n), done: make(chan struct{}, 1)}
	}
	// Edge orientation depends only on the unchanging target, including
	// transparent pixels beside a stroke. -1000 is outside [-90,270].
	p.tangent = make([]float32, im.Width*im.Height)
	for i := range p.tangent {
		angle, ok := edgeTangent(im, i%im.Width, i/im.Width)
		if !ok {
			angle = noTangent
		}
		p.tangent[i] = angle
	}
	return p
}

// A coarse inverse CDF replaces the binary search per candidate. Correct in
// both directions against the exact CDF, including zero bins and endpoints.
func (p *detailPipeline) indexGrid(s *errorSampler) {
	if len(p.cells) != len(s.cdf) {
		p.cells = make([]sampleCell, len(s.cdf))
		for i := range p.cells {
			gx, gy := i%s.gridW, i/s.gridW
			x, y := gx*s.imgW/s.gridW, gy*s.imgH/s.gridH
			w, h := (gx+1)*s.imgW/s.gridW-x, (gy+1)*s.imgH/s.gridH-y
			p.cells[i] = sampleCell{float32(x), float32(y), float32(max(1, w)), float32(max(1, h))}
		}
	}
	j := 0
	for i := range p.bins {
		u := float64(i) * s.total / sampleBins
		for j+1 < len(s.cdf) && s.cdf[j] < u {
			j++
		}
		p.bins[i] = j
	}
}

func (p *detailPipeline) center(rng *detailSource, s *errorSampler) (float32, float32) {
	if s.total <= 0 {
		return rng.unit() * float32(s.imgW), rng.unit() * float32(s.imgH)
	}
	f := rng.uniform()
	u := f * s.total
	i := p.bins[int(f*sampleBins)]
	for i > 0 && s.cdf[i-1] >= u {
		i--
	}
	for i+1 < len(s.cdf) && s.cdf[i] < u {
		i++
	}
	c := p.cells[i]
	return c.x + rng.unit()*c.w, c.y + rng.unit()*c.h
}

func interpolateDraw(low, high, u float32) float32 { return low + (high-low)*u }

// Draws must match randomCandidates and addDetailGeometry exactly. This
// includes unused broad radii for a narrow proposal and the angle offset
// drawn only on an edge. TestDetailPipelineMatchesSerial checks both.
// Blocks start at a multiple of three, so the broad, fine and thin
// proposals keep their original order even for a partial last block.
func (p *detailPipeline) draw(rng *detailSource, s *errorSampler, opaque bool, draws []detailDraw) {
	w, h := p.image.Width, p.image.Height
	for i := range draws {
		x, y := p.center(rng, s)
		if x > float32(w-1) {
			x = float32(w - 1)
		}
		if y > float32(h-1) {
			y = float32(h - 1)
		}
		a := float32(1)
		if !opaque {
			a = interpolateDraw(.3, 1, rng.unit())
		}
		u, v, theta := rng.unit(), rng.unit(), rng.unit()*360
		var power float64
		if i%3 != 0 {
			power = rng.uniform()
			v = interpolateDraw(.55, 1, rng.unit())
			if i%3 == 2 {
				v = interpolateDraw(.12, .42, rng.unit())
				if angle := p.tangent[int(y)*w+int(x)]; angle != noTangent {
					theta = angle + interpolateDraw(-20, 20, rng.unit())
				}
			}
			if !opaque && rng.unit() < .4 {
				a = 1
			}
		}
		draws[i] = detailDraw{power, x, y, a, theta, u, v}
	}
}

// Match Go 1.24 amd64 math.Pow for finite radii >= 4 and powers in [0,1).
// Above 1/2 Pow subtracts one before Exp and restores one factor of
// radius. Its split mantissa and binary scaling give the same rounding
// as direct multiplication here because every result is normal.
func detailRadius(radius, logRadius, power float64) float32 {
	if power == .5 {
		return float32(math.Sqrt(radius))
	}
	if power > .5 {
		return float32(math.Exp((power-1)*logRadius) * radius)
	}
	return float32(math.Exp(power * logRadius))
}

// The serial path snaps twice. Below 2^20 the float32 step and product
// errors together are well under half a 0.63 grid cell, so the second
// snap returns the same index. Keep the original path for large radii.
func detailSnap(v float32) float32 {
	if v >= 1<<20 {
		return snapToValidRX(snapToValidRX(v))
	}
	k := max(1, int(float64(v)*(100.0/63.0)+0.5))
	return float32(k) * (63.0 / 100.0)
}

// Draws have nonnegative coordinates, unit alpha, zero RGB and ellipse
// type. Widen before adding half so float32 neighbors of ties stay distinct.
func detailCandidate(d detailDraw, rx, ry float32, w, h int) model.Candidate {
	angle := int(float64(d.theta)+math.Copysign(.5, float64(d.theta))) % 360
	if angle < 0 {
		angle += 360
	}
	if angle == 0 && d.theta > 359.5 {
		angle = 360
	}
	return model.Candidate{ShapeType: 1,
		X:  float32(min(int(float64(d.x)+.5), w-1)),
		Y:  float32(min(int(float64(d.y)+.5), h-1)),
		RX: detailSnap(rx), RY: detailSnap(ry), Theta: float32(angle),
		A: float32(int(float64(d.a*255)+.5)) / 255}
}

func (p *detailPipeline) prepare(b *detailBlockData, radius float32) {
	logRadius := math.Log(float64(radius))
	out := b.kept[:0]
	for i, d := range b.draws {
		rx, ry := 2+(radius-2)*d.u, 2+(radius-2)*d.v
		if i%3 != 0 {
			rx = detailRadius(float64(radius), logRadius, d.power)
			ry = max(1, rx*d.v)
		}
		c := detailCandidate(d, rx, ry, p.image.Width, p.image.Height)
		if p.filter == nil || !p.filter.impossible(c) {
			out = append(out, c)
		}
	}
	b.kept = out
}

func (p *detailPipeline) search(e gpu.Backend, rng *detailSource, s *errorSampler, opaque bool, progress float32, accepted int) (best model.Candidate, score float32, evaluated int, err error) {
	p.indexGrid(s)
	radius := randomMaxRadius(p.image, progress)
	jobs := make(chan *detailBlockData, p.workers)
	var wg sync.WaitGroup
	wg.Add(p.workers + 1)
	for range p.workers {
		go func() {
			defer wg.Done()
			for b := range jobs {
				p.prepare(b, radius)
				b.done <- struct{}{}
			}
		}()
	}
	go func() {
		defer wg.Done()
		defer close(jobs)
		for i := range p.blocks {
			b := &p.blocks[i]
			p.draw(rng, s, opaque, b.draws)
			jobs <- b
		}
	}()
	// One buffered completion signal per block means an early GPU
	// error can safely wait for all workers, even with results unread.
	defer wg.Wait()
	batch := p.batch[:0]
	var adjusted float32
	for i := range p.blocks {
		b := &p.blocks[i]
		<-b.done
		batch = append(batch, b.kept...)
		if (i+1)%blocksPerEval != 0 && i+1 != len(p.blocks) {
			continue
		}
		if len(batch) == 0 {
			continue
		}
		cand, raw, evalErr := submitAndPickBest(e, batch, accepted)
		if evalErr != nil {
			err = evalErr
			return
		}
		// Keep the first minimum on ties, using the same compactness
		// adjustment as the per-batch reduction. Return the raw delta.
		value := raw + scaleCompatibilityPenalty(cand, accepted)
		if evaluated == 0 || value < adjusted {
			best, score, adjusted = cand, raw, value
		}
		evaluated += len(batch)
		batch = batch[:0]
	}
	if evaluated == 0 {
		score = math.MaxFloat32
	}
	return
}
