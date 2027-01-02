package queue

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"sync"
	"time"

	"github.com/nightgopher/easyfleet/internal/agent"
)

func pause(ctx context.Context, d time.Duration) bool {
	select {
	case <-ctx.Done():
		return false
	case <-time.After(d):
		return true
	}
}

// Retrying a claim with its original random lease recovers lost replies.
// Retrying event N with identical content is safe even after a terminal ACK.
func (c *Client) retry(ctx context.Context, path string, in, out any) error {
	delay := 250 * time.Millisecond
	for {
		err := c.Call(ctx, path, in, out)
		if err == nil || errors.Is(err, ErrRejected) {
			return err
		}
		if !pause(ctx, delay) {
			return ctx.Err()
		}
		if delay < 2*time.Second {
			delay *= 2
		}
	}
}

// RunWorker binds all executable paths, profile and model choices locally.
// A server can send only a prompt and session for this project and provider.
func (c *Client) RunWorker(ctx context.Context, r agent.Runner, slots int, once bool) error {
	if slots < 1 || slots > 4 || once && slots != 1 {
		return errors.New("use 1 to 4 worker slots, or one slot with -once")
	}
	if err := r.Check(); err != nil {
		return err
	}
	ctx, stop := context.WithCancel(ctx)
	defer stop()
	var wg sync.WaitGroup
	errch := make(chan error, slots)
	for i := 0; i < slots; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for ctx.Err() == nil {
				var entropy [24]byte
				rand.Read(entropy[:])
				q := Claim{Project: r.Project, Provider: r.Provider, Lease: hex.EncodeToString(entropy[:]), Model: r.Model}
				var t Task
				if err := c.retry(ctx, "claim", q, &t); err != nil {
					if ctx.Err() == nil {
						errch <- err
						stop()
					}
					return
				}
				if t.ID != "" {
					if t.Project != r.Project || t.Provider != r.Provider || t.Status != "running" {
						errch <- ErrRejected
						stop()
						return
					}
					if err := c.execute(ctx, r, t, q.Lease); err != nil {
						errch <- err
						stop()
						return
					}
				}
				if once {
					return
				}
				if t.ID == "" {
					pause(ctx, time.Second)
				}
			}
		}()
	}
	wg.Wait()
	close(errch)
	return <-errch
}

func (c *Client) execute(parent context.Context, r agent.Runner, t Task, lease string) error {
	run, cancel := context.WithCancel(parent)
	defer cancel()
	heart, stop := context.WithCancel(parent)
	defer stop()
	done := make(chan struct{})
	go func() {
		defer close(done)
		for pause(heart, time.Second) {
			var receipt Receipt
			ctx, end := context.WithTimeout(heart, 20*time.Second)
			err := c.retry(ctx, "report", Report{ID: t.ID, Lease: lease}, &receipt)
			end()
			if err != nil || receipt.Cancel {
				cancel()
				return
			}
		}
	}()
	var number int64
	var terminal bool
	var transportErr error
	send := func(ev agent.Event) error {
		number++
		// A cancelled turn can still produce a verified checkpoint. Keep its
		// reporting budget independent of the CLI deadline and stop signal.
		ctx, end := context.WithTimeout(context.Background(), 45*time.Second)
		defer end()
		var receipt Receipt
		transportErr = c.retry(ctx, "report", Report{t.ID, lease, number, &ev}, &receipt)
		if receipt.Cancel {
			cancel()
		}
		terminal = ev.Type == "failed" || ev.Type == "completed" || ev.Type == "cancelled"
		return transportErr
	}
	err := r.RunEvents(run, []agent.Job{t.Job}, send)
	stop()
	<-done
	if transportErr != nil {
		return transportErr
	}
	if !terminal {
		message := "worker ended before execution"
		if err != nil {
			message = err.Error()
		}
		return send(agent.Event{Session: t.Session, Provider: t.Provider, Type: "failed", Error: message})
	}
	return nil
}
