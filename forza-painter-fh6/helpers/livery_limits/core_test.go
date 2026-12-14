package main

import (
	"bytes"
	"fmt"
	"testing"
	"time"
)

type fakeMemory struct {
	data         map[uintptr][]byte
	writes       int
	failAt       int
	failRollback bool
	corruptRead  bool
}

func (m *fakeMemory) Read(a uintptr, n int) ([]byte, error) {
	b := append([]byte(nil), m.data[a]...)
	if m.corruptRead && m.writes > 0 && m.writes < 3 {
		b[0] ^= 1
	}
	return b, nil
}
func (m *fakeMemory) Write(a uintptr, b []byte) error {
	m.writes++
	if m.writes == m.failAt {
		m.data[a] = append([]byte(nil), b...)
		m.data[a][0] = 0
		return fmt.Errorf("partial write")
	}
	if m.failRollback && m.writes > m.failAt {
		return fmt.Errorf("rollback denied")
	}
	m.data[a] = append([]byte(nil), b...)
	return nil
}
func fixture() (plan, *fakeMemory) {
	p := plan{planFormat, 34, 123, time.Now().Unix(), []table{{"0x10112", append([]uint16(nil), stock...)}, {"0x20112", append([]uint16(nil), stock...)}}}
	m := &fakeMemory{data: map[uintptr][]byte{0x10112: encode(stock), 0x20112: encode(stock)}}
	return p, m
}
func TestApplyAndRestore(t *testing.T) {
	p, m := fixture()
	v, _ := limitValues(12000)
	next, e := change(m, p, v)
	if e != nil {
		t.Fatal(e)
	}
	if !bytes.Equal(m.data[0x10112], encode(v)) || next.Tables[1].Values[0] != 12000 {
		t.Fatal("not applied")
	}
	_, e = change(m, next, stock)
	if e != nil || !bytes.Equal(m.data[0x10112], encode(stock)) {
		t.Fatal("not restored", e)
	}
}
func TestChangedTablePreventsAllWrites(t *testing.T) {
	p, m := fixture()
	m.data[0x20112][0] ^= 1
	v, _ := limitValues(30000)
	if _, e := change(m, p, v); e == nil || m.writes != 0 {
		t.Fatal("stale write")
	}
}
func TestPartialCurrentWriteRollsBackBothTables(t *testing.T) {
	p, m := fixture()
	m.failAt = 2
	v, _ := limitValues(10000)
	if _, e := change(m, p, v); e == nil {
		t.Fatal("accepted failure")
	}
	if m.writes != 4 {
		t.Fatal("partial target missing from rollback", m.writes)
	}
	for _, b := range m.data {
		if !bytes.Equal(b, encode(stock)) {
			t.Fatal("bad rollback")
		}
	}
}
func TestRollbackFailureIsExplicit(t *testing.T) {
	p, m := fixture()
	m.failAt = 2
	m.failRollback = true
	v, _ := limitValues(10000)
	_, e := change(m, p, v)
	if e == nil || !bytes.Contains([]byte(e.Error()), []byte("recovery is unverified")) {
		t.Fatal(e)
	}
}
func TestReadbackFailureRollsBack(t *testing.T) {
	p, m := fixture()
	m.corruptRead = true
	v, _ := limitValues(10000)
	_, e := change(m, p, v)
	if e == nil || !bytes.Contains([]byte(e.Error()), []byte("restored and verified")) {
		t.Fatal(e)
	}
}
func TestInvalidAndMixedPlans(t *testing.T) {
	for _, kind := range []string{"old", "future", "mixed", "duplicate", "unaligned", "invalid_count", "zero_creation"} {
		p, m := fixture()
		switch kind {
		case "old":
			p.ScannedAt -= 601
		case "future":
			p.ScannedAt += 1
		case "mixed":
			p.Tables[1].Values, _ = limitValues(10000)
		case "duplicate":
			p.Tables[1].Address = p.Tables[0].Address
		case "unaligned":
			p.Tables[0].Address = "0x10113"
		case "invalid_count":
			p.Tables = nil
		case "zero_creation":
			p.Creation = 0
		}
		if _, e := change(m, p, stock); e == nil || m.writes != 0 {
			t.Fatal(kind)
		}
	}
}
func TestLimitRange(t *testing.T) {
	for _, n := range []int{-1, 0, 2999, 30001, 65536} {
		if _, e := limitValues(n); e == nil {
			t.Fatal(n)
		}
	}
	for _, n := range []int{3000, 10000, 17500, 30000} {
		v, e := limitValues(n)
		if e != nil || len(v) != 11 || v[10] != uint16(n) {
			t.Fatal(n)
		}
	}
}
func TestPatternAlignmentAndChunkOverlap(t *testing.T) {
	b := make([]byte, 100)
	copy(b[18:], encode(stock))
	copy(b[55:], encode(stock))
	hits := findHits(b, 0x10000, [][]byte{encode(stock)})
	if len(hits) != 1 || hits[0].Address != "0x10012" {
		t.Fatal(hits)
	}
	first := findHits(b[:40], 0x10000, [][]byte{encode(stock)})
	if len(first) != 1 {
		t.Fatal("22-byte table crossing a chunk boundary lost")
	}
}
