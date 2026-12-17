// Package telemetry stores aggregate samples from the bound Mac and enrolled Linux peers.
package telemetry

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sync"
	"time"
)

type Bytes struct{ Used, Total int64 }
type Sample struct {
	At           time.Time
	CPU          float64
	Memory, Disk Bytes
	Load         []float64
	Uptime       int64
}

func (b Bytes) valid() bool { return b.Total > 0 && b.Used >= 0 && b.Used <= b.Total }
func (s Sample) valid() bool {
	if !s.Memory.valid() || !s.Disk.valid() || s.CPU < 0 || s.CPU > 100 || s.Uptime < 0 || len(s.Load) != 3 {
		return false
	}
	for _, v := range s.Load {
		if v < 0 || v > 1e6 {
			return false
		}
	}
	return true
}

var mu sync.Mutex

func Read(id string) []Sample {
	if id != "" && id == os.Getenv("FLEET_SAMPLE_ID") {
		return read(os.Getenv("FLEET_SAMPLE_FILE"))
	}
	return read(peerFile(id))
}
func read(path string) []Sample {
	if path == "" {
		return nil
	}
	b, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	var rows []Sample
	if json.Unmarshal(b, &rows) != nil {
		return nil
	}
	now := time.Now()
	out := rows[:0]
	for _, r := range rows {
		if age := now.Sub(r.At); age >= 0 && age < time.Hour && r.valid() {
			out = append(out, r)
		}
	}
	return out
}
func Receive(w http.ResponseWriter, r *http.Request) {
	path, id := os.Getenv("FLEET_SAMPLE_FILE"), os.Getenv("FLEET_SAMPLE_ID")
	if path == "" || id == "" {
		http.NotFound(w, r)
		return
	}
	receive(w, r, path)
}
func receive(w http.ResponseWriter, r *http.Request, path string) {
	var s Sample
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 2048))
	d.DisallowUnknownFields()
	if d.Decode(&s) != nil || d.Decode(new(any)) != io.EOF || !s.valid() {
		http.Error(w, "invalid sample", 400)
		return
	}
	mu.Lock()
	defer mu.Unlock()
	rows := read(path)
	s.At = time.Now().UTC()
	if len(rows) > 0 && s.At.Sub(rows[len(rows)-1].At) < 10*time.Second {
		w.WriteHeader(429)
		return
	}
	if err := save(path, append(rows, s)); err != nil {
		http.Error(w, "sample unavailable", 500)
		return
	}
	w.WriteHeader(204)
}
func save(path string, rows []Sample) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".samples-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	err = json.NewEncoder(f).Encode(rows)
	if e := f.Close(); e != nil {
		return e
	}
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}

// ReceiveEnrolled stores only aggregate metrics for the verified node from the entry gateway.
func ReceiveEnrolled(w http.ResponseWriter, r *http.Request, id string) {
	path := peerFile(id)
	if path == "" || id == os.Getenv("FLEET_SAMPLE_ID") {
		w.WriteHeader(403)
		return
	}
	receive(w, r, path)
}
