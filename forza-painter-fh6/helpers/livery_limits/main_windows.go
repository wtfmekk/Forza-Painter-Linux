//go:build windows

package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

var kernel = syscall.NewLazyDLL("kernel32.dll")
var openProcess = kernel.NewProc("OpenProcess")
var closeHandle = kernel.NewProc("CloseHandle")
var queryMemory = kernel.NewProc("VirtualQueryEx")
var readProcess = kernel.NewProc("ReadProcessMemory")
var writeProcess = kernel.NewProc("WriteProcessMemory")
var timesProcess = kernel.NewProc("GetProcessTimes")
var snapshotProcess = kernel.NewProc("CreateToolhelp32Snapshot")
var processFirst = kernel.NewProc("Process32FirstW")
var processNext = kernel.NewProc("Process32NextW")

type processEntry struct {
	Size, Usage, PID        uint32
	Heap                    uintptr
	Module, Threads, Parent uint32
	Priority                int32
	Flags                   uint32
	Name                    [260]uint16
}
type memInfo struct {
	Base, Allocation        uintptr
	Protect                 uint32
	Alignment               uint32
	Size                    uintptr
	State, Protection, Type uint32
}
type winMemory struct{ handle uintptr }

func (m winMemory) Read(a uintptr, n int) ([]byte, error) {
	b := make([]byte, n)
	var count uintptr
	r, _, e := readProcess.Call(m.handle, a, uintptr(unsafe.Pointer(&b[0])), uintptr(n), uintptr(unsafe.Pointer(&count)))
	if r == 0 || count != uintptr(n) {
		return nil, fmt.Errorf("memory read: %v", e)
	}
	return b, nil
}
func (m winMemory) Write(a uintptr, b []byte) error {
	var count uintptr
	r, _, e := writeProcess.Call(m.handle, a, uintptr(unsafe.Pointer(&b[0])), uintptr(len(b)), uintptr(unsafe.Pointer(&count)))
	if r == 0 || count != uintptr(len(b)) {
		return fmt.Errorf("memory write: %v", e)
	}
	return nil
}
func findGame() (uint32, error) {
	h, _, e := snapshotProcess.Call(2, 0)
	if h == 0 || h == ^uintptr(0) {
		return 0, e
	}
	defer closeHandle.Call(h)
	var p processEntry
	p.Size = uint32(unsafe.Sizeof(p))
	r, _, _ := processFirst.Call(h, uintptr(unsafe.Pointer(&p)))
	var found uint32
	for r != 0 {
		n := strings.ToLower(syscall.UTF16ToString(p.Name[:]))
		if n == "forzahorizon6.exe" || n == "forzahorizon6-win64-shipping.exe" {
			if found != 0 {
				return 0, fmt.Errorf("multiple FH6 processes found")
			}
			found = p.PID
		}
		r, _, _ = processNext.Call(h, uintptr(unsafe.Pointer(&p)))
	}
	if found == 0 {
		return 0, fmt.Errorf("FH6 is not running in this Steam prefix")
	}
	return found, nil
}
func creation(h uintptr) (uint64, error) {
	var c, x, k, u syscall.Filetime
	r, _, e := timesProcess.Call(h, uintptr(unsafe.Pointer(&c)), uintptr(unsafe.Pointer(&x)), uintptr(unsafe.Pointer(&k)), uintptr(unsafe.Pointer(&u)))
	if r == 0 {
		return 0, e
	}
	return uint64(c.HighDateTime)<<32 | uint64(c.LowDateTime), nil
}
func eligible(info memInfo) bool {
	p := info.Protection & 0xff
	return info.State == 0x1000 && info.Type == 0x20000 && info.Protection&0x101 == 0 && (p == 4 || p == 8 || p == 0x40 || p == 0x80)
}
func checkTable(h, a uintptr) bool {
	var i memInfo
	r, _, _ := queryMemory.Call(h, a, uintptr(unsafe.Pointer(&i)), unsafe.Sizeof(i))
	return r != 0 && eligible(i) && a >= i.Base && i.Size >= 22 && a-i.Base <= i.Size-22
}

type scanTask struct {
	a uintptr
	n int
}

func scan(m winMemory, pid uint32, token uint64, selected int) (plan, error) {
	patterns := [][]byte{encode(stock)}
	unique := map[int]bool{}
	for _, n := range []int{10000, 30000, selected} {
		if !unique[n] {
			v, e := limitValues(n)
			if e != nil {
				return plan{}, e
			}
			patterns = append(patterns, encode(v))
			unique[n] = true
		}
	}
	tasks := make([]scanTask, 0)
	var a uintptr
	for {
		var info memInfo
		r, _, _ := queryMemory.Call(m.handle, a, uintptr(unsafe.Pointer(&info)), unsafe.Sizeof(info))
		if r == 0 {
			break
		}
		if info.Size == 0 {
			return plan{}, fmt.Errorf("incomplete memory map")
		}
		if eligible(info) {
			for off := uintptr(0); off < info.Size; off += 4 << 20 {
				n := min(uintptr(4<<20), info.Size-off)
				extra := min(uintptr(21), info.Size-off-n)
				tasks = append(tasks, scanTask{info.Base + off, int(n + extra)})
			}
		}
		next := info.Base + info.Size
		if next <= a {
			break
		}
		a = next
	}
	if len(tasks) == 0 {
		return plan{}, fmt.Errorf("no writable private game memory")
	}
	jobs := make(chan scanTask)
	var wg sync.WaitGroup
	var mu sync.Mutex
	hits := map[string]table{}
	failures := 0
	deadline := time.Now().Add(120 * time.Second)
	for w := 0; w < 4; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for t := range jobs {
				if time.Now().After(deadline) {
					mu.Lock()
					failures++
					mu.Unlock()
					continue
				}
				b, e := m.Read(t.a, t.n)
				if e != nil {
					mu.Lock()
					failures++
					mu.Unlock()
					continue
				}
				found := findHits(b, t.a, patterns)
				mu.Lock()
				for _, v := range found {
					if len(hits) <= 16 {
						hits[v.Address] = v
					}
				}
				mu.Unlock()
			}
		}()
	}
	for _, t := range tasks {
		jobs <- t
	}
	close(jobs)
	wg.Wait()
	if failures > 0 {
		return plan{}, fmt.Errorf("scan incomplete (%d unreadable/timed-out chunks); nothing changed; retry with the editor idle", failures)
	}
	if len(hits) == 0 || len(hits) > 16 {
		return plan{}, fmt.Errorf("found %d candidate tables; no unambiguous plan", len(hits))
	}
	out := plan{planFormat, pid, token, time.Now().Unix(), nil}
	for _, v := range hits {
		addr, _ := address(v.Address)
		if !checkTable(m.handle, addr) {
			return plan{}, fmt.Errorf("candidate memory changed during scan")
		}
		b, e := m.Read(addr, 22)
		if e != nil || string(b) != string(encode(v.Values)) {
			return plan{}, fmt.Errorf("candidate changed during scan")
		}
		out.Tables = append(out.Tables, v)
	}
	sort.Slice(out.Tables, func(i, j int) bool { return out.Tables[i].Address < out.Tables[j].Address })
	if e := validate(out); e != nil {
		return plan{}, e
	}
	return out, nil
}

type report struct {
	OK     bool   `json:"ok"`
	Action string `json:"action"`
	Error  string `json:"error,omitempty"`
	Plan   *plan  `json:"plan,omitempty"`
	Limit  int    `json:"limit"`
}

func execute(action string, n int, planPath string) (plan, error) {
	if _, e := limitValues(n); e != nil {
		return plan{}, e
	}
	if action != "scan" && action != "apply" && action != "restore" {
		return plan{}, fmt.Errorf("unknown operation")
	}
	pid, e := findGame()
	if e != nil {
		return plan{}, e
	}
	access := uintptr(0x410)
	if action != "scan" {
		access |= 0x28
	}
	h, _, err := openProcess.Call(access, 0, uintptr(pid))
	if h == 0 {
		return plan{}, fmt.Errorf("open FH6: %v", err)
	}
	defer closeHandle.Call(h)
	token, e := creation(h)
	if e != nil {
		return plan{}, e
	}
	m := winMemory{h}
	if action == "scan" {
		return scan(m, pid, token, n)
	}
	data, e := os.ReadFile(planPath)
	if e != nil {
		return plan{}, e
	}
	var p plan
	if e = json.Unmarshal(data, &p); e != nil {
		return plan{}, e
	}
	if e = validate(p); e != nil {
		return plan{}, e
	}
	if p.PID != pid || p.Creation != token {
		return plan{}, fmt.Errorf("FH6 restarted; scan again")
	}
	for _, t := range p.Tables {
		a, e := address(t.Address)
		if e != nil || !checkTable(h, a) {
			return plan{}, fmt.Errorf("table memory no longer valid; scan again")
		}
	}
	target := stock
	if action == "apply" {
		target, _ = limitValues(n)
	}
	return change(m, p, target)
}
func main() {
	action := flag.String("action", "", "scan, apply, restore")
	n := flag.Int("limit", 10000, "per-surface limit (3000–30000)")
	input := flag.String("plan", "", "previous scan plan")
	output := flag.String("report", "", "new JSON report")
	flag.Parse()
	if *output == "" {
		fmt.Fprintln(os.Stderr, "--report is required")
		os.Exit(2)
	}
	result := report{Action: *action, Limit: *n}
	p, e := execute(*action, *n, *input)
	if e != nil {
		result.Error = e.Error()
	} else {
		result.OK = true
		result.Plan = &p
	}
	b, _ := json.MarshalIndent(result, "", "  ")
	if e := os.WriteFile(*output, b, 0600); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(3)
	}
	fmt.Println(string(b))
	if !result.OK {
		os.Exit(1)
	}
}
