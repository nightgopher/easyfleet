// Package agent runs local, bounded agent batches without a scheduler.
package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/nightgopher/easyfleet/internal/layerfs"
)

type Job struct {
	Session string `json:"session"`
	Prompt  string `json:"prompt"`
}

type Event struct {
	Provider   string `json:"provider"`
	Session    string `json:"session"`
	Type       string `json:"type"`
	Branch     string `json:"branch,omitempty"`
	Backend    string `json:"backend,omitempty"`
	Checkpoint string `json:"checkpoint,omitempty"`
	Changes    *int   `json:"changes,omitempty"`
	Resumed    bool   `json:"resumed,omitempty"`
	Item       string `json:"item,omitempty"`
	Text       string `json:"text,omitempty"`
	Error      string `json:"error,omitempty"`
}

type Runner struct {
	Orca                                           *OrcaConfig
	Project, Home, Provider, Codex, Pi, Agy, Model string
	Timeout                                        time.Duration
}

func (r Runner) Run(ctx context.Context, jobs []Job, output io.Writer) error {
	enc := json.NewEncoder(output)
	return r.RunEvents(ctx, jobs, func(e Event) error { return enc.Encode(e) })
}

// Check validates a worker binding before accepting tasks, without opening a branch.
func (r Runner) Check() error {
	if r.Orca != nil {
		return r.checkOrca()
	}
	_, err := r.plan([]Job{{Session: "check", Prompt: "check"}})
	return err
}

func (r *Runner) plan(jobs []Job) ([]*layerfs.Workspace, error) {
	if len(jobs) < 1 || len(jobs) > 4 {
		return nil, errors.New("expected 1 to 4 tasks")
	}
	if runtime.GOOS != "darwin" && runtime.GOOS != "linux" {
		return nil, errors.New("requires macOS or Linux")
	}
	if r.Timeout <= 0 {
		return nil, errors.New("expected a positive timeout")
	}
	if r.Provider == "" {
		r.Provider = "codex"
	}
	commands := map[string]*string{"codex": &r.Codex, "pi": &r.Pi, "antigravity": &r.Agy}
	command, ok := commands[r.Provider]
	if !ok {
		return nil, errors.New("unsupported provider")
	}
	binary, err := exec.LookPath(*command)
	if err != nil || !filepath.IsAbs(binary) {
		return nil, errors.New(r.Provider + " executable unavailable")
	}
	*command = binary
	if !filepath.IsAbs(r.Home) {
		return nil, errors.New("specify an absolute -home")
	}
	r.Home, err = filepath.EvalSymlinks(r.Home)
	if err != nil {
		return nil, errors.New("agent home unavailable")
	}
	if fi, e := os.Stat(r.Home); e != nil || !fi.IsDir() || fi.Mode().Perm()&0077 != 0 {
		return nil, errors.New("use a dedicated private agent directory (0700)")
	}
	device, err := layerfs.Load()
	if err != nil {
		return nil, err
	}
	plans := make([]*layerfs.Workspace, len(jobs))
	sessions := map[string]bool{}
	for i, j := range jobs {
		if sessions[j.Session] || strings.TrimSpace(j.Prompt) == "" || len(j.Prompt) > 65536 {
			return nil, errors.New("duplicate session, empty prompt or prompt exceeds 64 KiB")
		}
		sessions[j.Session] = true
		plans[i], err = device.Plan(r.Project, j.Session, r.Home, r.Provider)
		if err != nil {
			return nil, err
		}
	}
	return plans, nil
}

// RunEvents validates the complete batch before forking anything. Only the device
// owner chooses the executable, model, project, timeout and private agent home.
func (r Runner) RunEvents(ctx context.Context, jobs []Job, send func(Event) error) error {
	if r.Orca != nil {
		return r.runOrca(ctx, jobs, send)
	}
	plans, err := r.plan(jobs)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	var mu sync.Mutex
	var writeErr error
	var wg sync.WaitGroup
	failures := make([]error, len(jobs))
	for i, j := range jobs {
		wg.Add(1)
		go func() {
			defer wg.Done()
			emit := func(e Event) {
				e.Session = j.Session
				e.Provider = r.Provider
				mu.Lock()
				defer mu.Unlock()
				if writeErr == nil {
					writeErr = send(e)
					if writeErr != nil {
						cancel()
					}
				}
			}
			runCtx, stop := context.WithTimeout(ctx, r.Timeout)
			defer stop()
			failures[i] = r.runOne(runCtx, plans[i], j, emit)
		}()
	}
	wg.Wait()
	return errors.Join(append(failures, writeErr)...)
}

func (r Runner) runOne(ctx context.Context, w *layerfs.Workspace, j Job, emit func(Event)) (err error) {
	end := Event{Type: "completed", Branch: w.Branch()}
	defer func() {
		if err != nil {
			end.Type = "failed"
			if errors.Is(err, context.Canceled) {
				end.Type = "cancelled"
			}
			end.Error = err.Error()
			err = fmt.Errorf("%s: %w", j.Session, err)
		}
		emit(end)
	}()
	emit(Event{Type: "preparing", Branch: w.Branch()})
	if ctx.Err() != nil {
		return ctx.Err()
	}
	dir, err := w.Open(ctx)
	if err != nil {
		return err
	}
	end.Backend = w.Backend()
	emit(Event{Type: "ready", Branch: w.Branch(), Backend: w.Backend()})
	// Read and replace the thread pointer only while owning this branch.
	state := filepath.Join(r.Home, "easyfleet-"+w.Branch()+".thread")
	stopped := true
	var prior string
	data, readErr := os.ReadFile(state)
	if readErr == nil {
		prior = string(data)
		if !validThread(prior) {
			err = errors.New("invalid saved agent thread")
		}
	} else if !os.IsNotExist(readErr) {
		err = errors.New("cannot load agent thread")
	}
	if err == nil {
		var thread string
		thread, stopped, err = r.execute(ctx, dir, w.Branch(), prior, j.Prompt, emit)
		if err == nil && stopped && prior == "" {
			err = saveThread(state, thread)
		}
	}
	// A failed turn can have valuable edits. Finish has independent deadlines
	// and retains the lease if process shutdown or verification is uncertain.
	emit(Event{Type: "saving", Branch: w.Branch()})
	checkpoint, saveErr := w.Finish(stopped)
	if saveErr == nil {
		end.Checkpoint = checkpoint
		count := w.ChangedPaths()
		end.Changes = &count
	}
	return errors.Join(err, saveErr)
}

func saveThread(path, id string) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".thread-*")
	if err != nil {
		return errors.New("cannot create thread state")
	}
	defer os.Remove(f.Name())
	_, err = f.WriteString(id)
	if err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err != nil || closeErr != nil || os.Rename(f.Name(), path) != nil {
		return errors.New("cannot persist thread state")
	}
	return nil
}
