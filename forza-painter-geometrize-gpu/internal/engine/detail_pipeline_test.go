package engine

import (
	"errors"
	"math"
	"math/rand"
	"runtime"
	"slices"
	"testing"

	"forza-painter-geometrize-go/internal/gpu"
	"forza-painter-geometrize-go/internal/imageutil"
	"forza-painter-geometrize-go/internal/model"
)

func TestDetailSourceMatchesGo(t *testing.T) {
	var src detailSource
	for _, seed := range []int64{0, 3060, -43, math.MaxInt64} {
		src.Seed(seed)
		ref := rand.New(rand.NewSource(seed))
		// Interleave the draw methods used for search and mutations.
		mutations := rand.New(&src)
		for i := range 100000 {
			if src.Int63() != ref.Int63() || src.uniform() != ref.Float64() || src.unit() != ref.Float32() || mutations.Float32() != ref.Float32() {
				t.Fatalf("seed %d diverged at group %d", seed, i)
			}
		}
	}
	src = detailSource{values: [607]uint64{math.MaxInt64, 1 << 62, math.MaxInt64, 1 << 61}}
	if src.unit() != .5 || src.uniform() != .25 || src.pos != 4 {
		t.Fatal("rounded draw was not retried")
	}
}

// Record ordered batches and give candidates with equal span the same score.
type recordingBackend struct {
	gpu.Backend
	all   []model.Candidate
	count int
	fail  bool
}

func (b *recordingBackend) SubmitEval(c []model.Candidate) (gpu.EvalTicket, error) {
	if b.fail {
		return gpu.EvalTicket{}, errors.New("test submission failure")
	}
	b.all = append(b.all, c...)
	b.count = len(c)
	return gpu.EvalTicket{}, nil
}
func (b *recordingBackend) WaitEval(gpu.EvalTicket) ([]gpu.EvalResult, error) {
	out := make([]gpu.EvalResult, b.count)
	for i, c := range b.all[len(b.all)-b.count:] {
		out[i] = gpu.EvalResult{Score: -max(c.RX, c.RY), R: c.A}
	}
	return out, nil
}

func TestDetailPipelineMatchesSerial(t *testing.T) {
	prev := runtime.GOMAXPROCS(4)
	defer runtime.GOMAXPROCS(prev)
	const w, h = 359, 189
	im := &imageutil.PreparedImage{Width: w, Height: h, Target: make([]float32, w*h*4), OpaqueMask: make([]uint8, w*h)}
	for i := range im.OpaqueMask {
		if (i%w)/9%3 != 0 {
			im.OpaqueMask[i] = 3
			im.Target[4*i+3] = 1
		}
	}
	cfg := model.Settings{DetailSearch: true, RandomSamples: detailBlock*blocksPerEval*2 + 29}
	for _, masked := range []bool{true, false} {
		var filter *transparentFilter
		if masked {
			filter = newTransparentFilter(w, h, im.OpaqueMask)
		}
		p := newDetailPipeline(cfg, im, filter)
		var src detailSource
		src.Seed(303)
		serial := rand.New(rand.NewSource(303))
		grid := make([]float32, 37*23)
		for k := range 4 {
			if k == 1 {
				grid[513] = 1
			}
			if k == 2 {
				for i := range grid {
					grid[i] = float32(i % 13)
				}
			}
			s := newErrorSampler(grid, 37, 23, w, h)
			cfg.ForceOpaqueShapes = k%2 != 0
			progress := float32(k) / 3
			ref := randomCandidates(serial, im, cfg.RandomSamples, cfg.ForceOpaqueShapes, false, s, progress, true)
			quantizeBatch(ref, im, cfg)
			if masked {
				ref = filter.keepPossible(ref)
			}
			want, wantScore, err := submitAndPickBest(&recordingBackend{}, ref, k*10)
			if err != nil {
				t.Fatal(err)
			}
			b := &recordingBackend{}
			got, score, n, err := p.search(b, &src, s, cfg.ForceOpaqueShapes, progress, k*10)
			if err != nil || got != want || score != wantScore || n != len(ref) || !slices.Equal(ref, b.all) || src.Int63() != serial.Int63() {
				t.Fatalf("pass %d mask=%v: got %d candidates, %v (%f), want %d, %v (%f), error %v", k, masked, n, got, score, len(ref), want, wantScore, err)
			}
		}
		s := newErrorSampler(grid, 37, 23, w, h)
		if _, _, _, err := p.search(&recordingBackend{fail: true}, &src, s, false, 0, 0); err == nil {
			t.Fatal("GPU failure was ignored")
		}
	}
}

func TestSmallEllipseSpill(t *testing.T) {
	mask := make([]uint8, 64*64)
	for i := range mask {
		mask[i] = 1
	}
	mask[0] = 0
	f := newTransparentFilter(64, 64, mask)
	for _, x := range []float32{0, 1, 2, 63} {
		c := model.Candidate{ShapeType: 1, X: x, Y: x, RX: .63, RY: 1.26, Theta: 47}
		if f.impossible(c) != (x <= 1) {
			t.Fatalf("incorrect spill check at %v", x)
		}
	}
	mask[32*64+32] = 0
	f = newTransparentFilter(64, 64, mask)
	// A large circle can tolerate one transparent pixel.
	if f.impossible(model.Candidate{ShapeType: 1, X: 32, Y: 32, RX: 20, RY: 20}) {
		t.Fatal("rejected valid large circle")
	}
}
