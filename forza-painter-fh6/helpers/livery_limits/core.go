package main

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"strconv"
	"time"
)

const planFormat = "fh6_livery_limits_plan_v1"

var stock = []uint16{1000, 1000, 3000, 3000, 3000, 1000, 1000, 1000, 1000, 1000, 1000}

type table struct {
	Address string   `json:"address"`
	Values  []uint16 `json:"values"`
}
type plan struct {
	Format    string  `json:"format"`
	PID       uint32  `json:"pid"`
	Creation  uint64  `json:"process_creation"`
	ScannedAt int64   `json:"scanned_at"`
	Tables    []table `json:"tables"`
}
type memory interface {
	Read(uintptr, int) ([]byte, error)
	Write(uintptr, []byte) error
}

func limitValues(n int) ([]uint16, error) {
	if n < 3000 || n > 30000 {
		return nil, fmt.Errorf("choose a limit from 3000 to 30000")
	}
	v := make([]uint16, 11)
	for i := range v {
		v[i] = uint16(n)
	}
	return v, nil
}
func encode(v []uint16) []byte {
	b := make([]byte, len(v)*2)
	for i, n := range v {
		binary.LittleEndian.PutUint16(b[2*i:], n)
	}
	return b
}
func decode(b []byte) []uint16 {
	v := make([]uint16, len(b)/2)
	for i := range v {
		v[i] = binary.LittleEndian.Uint16(b[2*i:])
	}
	return v
}
func allowed(v []uint16) bool {
	if len(v) != 11 {
		return false
	}
	if bytes.Equal(encode(v), encode(stock)) {
		return true
	}
	if v[0] < 3000 || v[0] > 30000 {
		return false
	}
	for _, n := range v {
		if n != v[0] {
			return false
		}
	}
	return true
}
func address(s string) (uintptr, error) {
	v, e := strconv.ParseUint(s, 0, 64)
	if e != nil || v < 0x10000 || (v-0x112)%16 != 0 {
		return 0, fmt.Errorf("invalid table address")
	}
	return uintptr(v), nil
}
func validate(p plan) error {
	if p.Format != planFormat || p.PID == 0 || p.Creation == 0 || len(p.Tables) == 0 || len(p.Tables) > 16 {
		return fmt.Errorf("invalid scan plan")
	}
	age := time.Now().Unix() - p.ScannedAt
	if age < 0 || age > 600 {
		return fmt.Errorf("scan is older than ten minutes; scan again")
	}
	seen := map[uintptr]bool{}
	var first []byte
	for _, t := range p.Tables {
		a, e := address(t.Address)
		if e != nil {
			return e
		}
		if seen[a] || !allowed(t.Values) {
			return fmt.Errorf("invalid or duplicate table")
		}
		seen[a] = true
		b := encode(t.Values)
		if first != nil && !bytes.Equal(first, b) {
			return fmt.Errorf("mixed table states; restart FH6 and scan again")
		}
		first = b
	}
	return nil
}

// Recheck all tables before writing. A failing/partial write is itself included
// in rollback, and rollback read-back is mandatory before claiming recovery.
func change(m memory, p plan, target []uint16) (plan, error) {
	if e := validate(p); e != nil {
		return plan{}, e
	}
	if !allowed(target) {
		return plan{}, fmt.Errorf("invalid target")
	}
	for _, t := range p.Tables {
		a, _ := address(t.Address)
		b, e := m.Read(a, 22)
		if e != nil || !bytes.Equal(b, encode(t.Values)) {
			return plan{}, fmt.Errorf("table changed since scan; no writes made; scan again")
		}
	}
	touched := []table{}
	rollback := func() bool {
		ok := true
		for _, t := range touched {
			a, _ := address(t.Address)
			if m.Write(a, encode(t.Values)) != nil {
				ok = false
			}
			b, e := m.Read(a, 22)
			if e != nil || !bytes.Equal(b, encode(t.Values)) {
				ok = false
			}
		}
		return ok
	}
	fail := func() (plan, error) {
		if rollback() {
			return plan{}, fmt.Errorf("write/read-back failed; original values restored and verified")
		}
		return plan{}, fmt.Errorf("write failed and recovery is unverified; restart FH6 before continuing")
	}
	for _, t := range p.Tables {
		a, _ := address(t.Address)
		touched = append(touched, t)
		if e := m.Write(a, encode(target)); e != nil {
			return fail()
		}
	}
	for _, t := range p.Tables {
		a, _ := address(t.Address)
		b, e := m.Read(a, 22)
		if e != nil || !bytes.Equal(b, encode(target)) {
			return fail()
		}
	}
	next := p
	next.Tables = make([]table, len(p.Tables))
	next.ScannedAt = time.Now().Unix()
	for i, t := range p.Tables {
		next.Tables[i] = table{t.Address, append([]uint16(nil), target...)}
	}
	return next, nil
}

// Return only aligned, exact known patterns. Callers still validate memory
// provenance and require a complete, unambiguous scan before enabling writes.
func findHits(buf []byte, base uintptr, patterns [][]byte) []table {
	out := []table{}
	for _, pat := range patterns {
		for off := 0; off+len(pat) <= len(buf); {
			i := bytes.Index(buf[off:], pat)
			if i < 0 {
				break
			}
			pos := off + i
			a := base + uintptr(pos)
			if a >= 0x10000 && (a-0x112)%16 == 0 {
				out = append(out, table{fmt.Sprintf("0x%x", a), decode(pat)})
			}
			off = pos + 1
		}
	}
	return out
}
