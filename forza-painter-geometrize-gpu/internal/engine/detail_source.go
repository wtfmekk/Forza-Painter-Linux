package engine

import "math/rand"

// The full preset draws over a billion random values per 1,000 layers.
// Take the first window from Go's seeded math/rand.Source and advance
// its Mitchell-Reeds sequence in a ring. Addition modulo 2^63 preserves
// the low 63 bits used by Rand. No access to private Go state is needed.
type detailSource struct {
	values [607]uint64
	pos    int
}

func (s *detailSource) Seed(seed int64) {
	r := rand.NewSource(seed)
	for i := range s.values {
		s.values[i] = uint64(r.Int63())
	}
	s.pos = 0
}

func (s *detailSource) Int63() int64 {
	// Before advancing, the ring holds outputs t through t+606.
	// Replace output t by output t+607 using the tap at t+607-273.
	const lag = 273
	i := s.pos
	j := i - lag
	if j < 0 {
		j += len(s.values)
	}
	v := s.values[i]
	s.values[i] = v + s.values[j]
	s.pos = i + 1
	if s.pos == len(s.values) {
		s.pos = 0
	}
	return int64(v & ((1 << 63) - 1))
}

// Float32 and Float64 retry if rounding would produce 1.0. Skipping
// that retry changes every subsequent candidate for the same seed.
func (s *detailSource) unit() float32 {
	for {
		f := float32(float64(s.Int63()) / (1 << 63))
		if f < 1 {
			return f
		}
	}
}

func (s *detailSource) uniform() float64 {
	for {
		f := float64(s.Int63()) / (1 << 63)
		if f < 1 {
			return f
		}
	}
}
