package agent

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

func validThread(id string) bool {
	return len(id) > 0 && len(id) <= 256 && !strings.ContainsAny(id, " \t\r\n\x00")
}

type object = map[string]any
type rpcMessage struct {
	ID     json.RawMessage
	Method string
	Error  json.RawMessage
	Result json.RawMessage
	Params json.RawMessage
}

type server struct {
	input        *json.Encoder
	output       *bufio.Scanner
	thread, turn string
	emit         func(Event)
}

func (s *server) next() (rpcMessage, error) {
	var msg rpcMessage
	if !s.output.Scan() || json.Unmarshal(s.output.Bytes(), &msg) != nil {
		return msg, errors.New("Codex App Server closed or returned invalid output")
	}
	// Never answer approval requests or execute tools on behalf of the server.
	if msg.Method != "" && len(msg.ID) > 0 {
		return msg, errors.New("unexpected Codex server request, no approval granted")
	}
	return msg, nil
}

func (s *server) call(id int, method string, params object, result any) error {
	if err := s.input.Encode(object{"id": id, "method": method, "params": params}); err != nil {
		return err
	}
	for {
		msg, err := s.next()
		if err != nil {
			return fmt.Errorf("%s: %w", method, err)
		}
		if msg.Method != "" {
			continue
		}
		if string(msg.ID) != fmt.Sprint(id) || len(msg.Error) > 0 || json.Unmarshal(msg.Result, result) != nil {
			return fmt.Errorf("Codex %s failed, check device configuration and thread availability", method)
		}
		return nil
	}
}

func (s *server) run(dir, prior, prompt, model string) error {
	var init object
	if err := s.call(1, "initialize", object{"clientInfo": object{"name": "easyfleet_agent", "version": "0.1.0"}}, &init); err != nil {
		return err
	}
	if err := s.input.Encode(object{"method": "initialized", "params": object{}}); err != nil {
		return err
	}
	method := "thread/start"
	opts := object{"cwd": dir, "approvalPolicy": "never", "sandbox": "workspace-write"}
	if model != "" {
		opts["model"] = model
	}
	if prior != "" {
		method = "thread/resume"
		opts["threadId"] = prior
		opts["excludeTurns"] = true
	}
	var session struct {
		Thread              struct{ ID string }
		Cwd, ApprovalPolicy string
		Sandbox             struct {
			Type          string
			NetworkAccess *bool
			WritableRoots []string
		}
	}
	if err := s.call(2, method, opts, &session); err != nil {
		return err
	}
	s.thread = session.Thread.ID
	if !validThread(s.thread) || (prior != "" && prior != s.thread) || session.Cwd != dir || session.ApprovalPolicy != "never" ||
		session.Sandbox.Type != "workspaceWrite" || session.Sandbox.NetworkAccess == nil || *session.Sandbox.NetworkAccess {
		return errors.New("Codex returned unexpected thread, directory or permissions")
	}
	for _, path := range session.Sandbox.WritableRoots {
		if filepath.Clean(path) != dir {
			return errors.New("Codex granted another writable root")
		}
	}
	s.emit(Event{Type: "thread", Resumed: prior != ""})
	policy := object{"type": "workspaceWrite", "writableRoots": []string{dir}, "networkAccess": false, "excludeSlashTmp": true, "excludeTmpdirEnvVar": true}
	var started struct{ Turn struct{ ID string } }
	if err := s.call(3, "turn/start", object{"threadId": s.thread, "cwd": dir, "approvalPolicy": "never", "sandboxPolicy": policy,
		"input": []object{{"type": "text", "text": prompt}}}, &started); err != nil {
		return err
	}
	s.turn = started.Turn.ID
	if s.turn == "" {
		return errors.New("missing Codex turn ID")
	}
	for {
		msg, err := s.next()
		if err != nil {
			return err
		}
		var p struct {
			ThreadID, TurnID, Delta string
			Turn                    struct{ ID, Status string }
			Item                    struct{ Type, Text string }
		}
		if json.Unmarshal(msg.Params, &p) != nil || p.ThreadID != s.thread {
			continue
		}
		if msg.Method == "turn/completed" && p.Turn.ID == s.turn {
			if p.Turn.Status == "interrupted" {
				return context.Canceled
			}
			if p.Turn.Status != "completed" {
				return errors.New("Codex turn did not complete")
			}
			return nil
		}
		if p.TurnID != s.turn {
			continue
		}
		switch msg.Method {
		case "item/agentMessage/delta":
			s.emit(Event{Type: "delta", Text: p.Delta})
		case "item/started", "item/completed":
			if p.Item.Type == "agentMessage" && msg.Method == "item/completed" {
				s.emit(Event{Type: "message", Text: p.Item.Text})
			} else if p.Item.Type == "commandExecution" || p.Item.Type == "fileChange" {
				s.emit(Event{Type: msg.Method, Item: p.Item.Type})
			}
		}
	}
}

// Use a fresh process per turn. Do not forward the controller's tokens,
// proxy credentials, shell hooks or runtime configuration to the child.
func (r Runner) execute(ctx context.Context, dir, prior, prompt string, emit func(Event)) (thread string, stopped bool, err error) {
	if ctx.Err() != nil {
		return "", true, ctx.Err()
	}
	cmd := exec.Command(r.Codex, "app-server", "--stdio")
	cmd.Dir = dir
	cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "CODEX_HOME=" + r.Home, "HOME=" + r.Home, "LANG=en_US.UTF-8", "NO_PROXY=127.0.0.1,localhost,::1"}
	isolateProcess(cmd)
	in, err := cmd.StdinPipe()
	if err != nil {
		return "", true, err
	}
	defer in.Close()
	out, err := cmd.StdoutPipe()
	if err != nil {
		return "", true, err
	}
	defer out.Close()
	if err = cmd.Start(); err != nil {
		return "", true, errors.New("failed to start Codex App Server")
	}
	scanner := bufio.NewScanner(out)
	scanner.Buffer(make([]byte, 64<<10), 16<<20)
	s := server{input: json.NewEncoder(in), output: scanner, emit: emit}
	// Closing both pipes also unblocks a stalled handshake or a full write.
	stop := context.AfterFunc(ctx, func() { in.Close(); out.Close() })
	err = s.run(dir, prior, prompt, r.Model)
	stop()
	if ctx.Err() != nil {
		err = ctx.Err()
	}
	in.Close()
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	select {
	case waitErr := <-done:
		if waitErr != nil && err == nil {
			err = errors.New("Codex exited abnormally")
		}
	case <-time.After(3 * time.Second):
		killGroup(cmd)
		<-done
		if err == nil {
			err = errors.New("Codex shutdown timed out")
		}
	}
	if !groupGone(cmd) {
		killGroup(cmd)
		for i := 0; i < 40 && !groupGone(cmd); i++ {
			time.Sleep(50 * time.Millisecond)
		}
	}
	return s.thread, groupGone(cmd), err
}
