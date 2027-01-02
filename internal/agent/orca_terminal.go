package agent

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type turnRequest struct {
	Runner       Runner
	Binding      binding
	Prompt, Path string
}
type turnFrame struct {
	Event           *Event
	Thread, Failure string
	Stopped         bool
}

// Only the socket name crosses the terminal. No user text or model output
// is interpreted by the interactive shell or recorded in its history.
func quoteShell(s string) string { return "'" + strings.ReplaceAll(s, "'", "'\\''") + "'" }

func (r Runner) terminal(ctx context.Context, b binding, prompt string, emit func(Event) error) (string, bool, error) {
	tmp, e := os.MkdirTemp("/tmp", "ef-orca-")
	if e != nil {
		return "", true, e
	}
	defer os.RemoveAll(tmp)
	addr := filepath.Join(tmp, "turn.sock")
	listener, e := net.ListenUnix("unix", &net.UnixAddr{Name: addr, Net: "unix"})
	if e != nil {
		return "", true, e
	}
	defer listener.Close()
	self, e := os.Executable()
	if e != nil {
		return "", true, e
	}
	command := "exec " + quoteShell(self) + " -orca-turn " + quoteShell(addr)
	var receipt struct{ Terminal struct{ Handle string } }
	if e = r.Orca.call(ctx, &receipt, "terminal", "create", "--worktree", "id:"+b.Tree.ID, "--title", b.Branch, "--command", command); e != nil {
		return "", true, e
	}
	if receipt.Terminal.Handle == "" {
		return "", true, errors.New("missing Orca terminal handle")
	}
	defer func() {
		clean, cancel := context.WithTimeout(context.Background(), 8*time.Second)
		defer cancel()
		r.Orca.call(clean, nil, "terminal", "close", "--terminal", receipt.Terminal.Handle)
	}()
	listener.SetDeadline(time.Now().Add(25 * time.Second))
	stop := context.AfterFunc(ctx, func() { listener.Close() })
	conn, e := listener.AcceptUnix()
	stop()
	if e != nil {
		if ctx.Err() != nil {
			return "", true, ctx.Err()
		}
		return "", true, errors.New("Orca terminal did not connect")
	}
	defer conn.Close()
	if ctx.Err() != nil {
		return "", true, ctx.Err()
	}
	conn.SetWriteDeadline(time.Now().Add(5 * time.Second))
	if e = json.NewEncoder(conn).Encode(turnRequest{r, b, prompt, os.Getenv("PATH")}); e != nil {
		return "", false, e
	}
	// Half close requests stop. Keep reading until the child has reaped the
	// process group. An EOF by itself is never a cancellation acknowledgement.
	done := context.AfterFunc(ctx, func() {
		conn.CloseWrite()
		conn.SetReadDeadline(time.Now().Add(12 * time.Second))
	})
	defer done()
	d := json.NewDecoder(conn)
	for {
		var f turnFrame
		if e = d.Decode(&f); e != nil {
			return "", false, e
		}
		if f.Event == nil {
			if f.Failure != "" {
				if ctx.Err() != nil {
					return "", f.Stopped, ctx.Err()
				}
				return "", f.Stopped, errors.New(f.Failure)
			}
			return f.Thread, f.Stopped, nil
		}
		if e = emit(*f.Event); e != nil {
			return "", false, e
		}
	}
}

// OrcaTurn runs only in an Orca terminal. The controller disappearing has
// exactly the same effect as cancelling the current turn.
func OrcaTurn(addr string) error {
	conn, e := net.DialTimeout("unix", addr, 5*time.Second)
	if e != nil {
		return e
	}
	defer conn.Close()
	var req turnRequest
	if e = json.NewDecoder(io.LimitReader(conn, 1<<20)).Decode(&req); e != nil {
		return e
	}
	ctx, cancel := context.WithTimeout(context.Background(), req.Runner.Timeout)
	defer cancel()
	go func() { var v [1]byte; conn.Read(v[:]); cancel() }()
	enc := json.NewEncoder(conn)
	b := req.Binding
	cwd, e := os.Getwd()
	if e != nil || cwd != b.Tree.Path || req.Runner.Orca == nil || os.Setenv("PATH", req.Path) != nil || b.verify(ctx) != nil {
		return enc.Encode(turnFrame{Failure: "Orca terminal workspace mismatch", Stopped: true})
	}
	emit := func(ev Event) {
		if enc.Encode(turnFrame{Event: &ev}) != nil {
			cancel()
		}
	}
	id, gone, err := req.Runner.execute(ctx, cwd, b.Branch, b.Thread, req.Prompt, emit)
	f := turnFrame{Thread: id, Stopped: gone}
	if err != nil {
		f.Failure = err.Error()
	}
	return enc.Encode(f)
}
