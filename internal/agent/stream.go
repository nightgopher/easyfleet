package agent

import (
	"bufio"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
)

var streamID = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`)

// Use exact saved IDs. Never ask a CLI to resume its most recent conversation
// because another branch may have completed a turn in the meantime.
func (r Runner) streamCommand(dir, branch, prior, prompt string) (*exec.Cmd, error) {
	if prior != "" && !streamID.MatchString(prior) {
		return nil, errors.New("invalid saved session ID")
	}
	var cmd *exec.Cmd
	state := filepath.Join(r.Home, "sessions", branch)
	if r.Orca != nil {
		state = filepath.Join(r.Orca.State, "sessions", branch)
	}
	if err := os.MkdirAll(state, 0700); err != nil {
		return nil, err
	}
	real, err := filepath.EvalSymlinks(state)
	if err != nil || real != state {
		return nil, errors.New("invalid session state directory")
	}
	if r.Provider == "pi" {
		args := []string{"--mode", "json", "-p", "--offline", "--no-approve", "--no-extensions", "--no-skills", "--no-prompt-templates", "--no-themes", "--session-dir", state}
		if prior != "" {
			args = append(args, "--session", prior)
		}
		cmd = exec.Command(r.Pi, args...)
		cmd.Stdin = strings.NewReader(prompt)
	} else {
		args := []string{"--no-server", "--sandbox", "--mode", "accept-edits", "--disable-slash-commands", "--output-format", "stream-json", "--print-timeout", r.Timeout.String(), "-p", prompt}
		if prior != "" {
			args = append(args, "--conversation", prior)
		}
		cmd = exec.Command(r.Agy, args...)
	}
	if r.Model != "" {
		cmd.Args = append(cmd.Args, "--model", r.Model)
	}
	cmd.Dir = dir
	cmd.Env = r.environment()
	if err := fleetCheckWrites(cmd, dir, r.Provider, r.Home, state); err != nil {
		return nil, err
	}
	return cmd, nil
}

type stream struct {
	prior, id     string
	emit          func(Event)
	done, success bool
}

func (s *stream) start(id string) error {
	if !streamID.MatchString(id) || s.id != "" || s.prior != "" && s.prior != id {
		return errors.New("unexpected CLI session")
	}
	s.id = id
	s.emit(Event{Type: "thread", Resumed: s.prior != ""})
	return nil
}

func (s *stream) pi(line []byte, dir string) error {
	var e struct {
		Type, ID, Cwd, ToolName string
		AssistantMessageEvent   struct{ Type, Delta string }
		Message                 struct {
			Role, StopReason string
			Content          json.RawMessage
		}
		WillRetry bool
	}
	if json.Unmarshal(line, &e) != nil || e.Type == "" {
		return errors.New("invalid Pi event")
	}
	if e.Type == "session" {
		if e.Cwd != dir {
			return errors.New("unexpected Pi directory")
		}
		return s.start(e.ID)
	}
	if s.id == "" {
		return errors.New("missing Pi session")
	}
	switch e.Type {
	case "agent_start", "turn_start":
		s.done, s.success = false, false
	case "message_update":
		if a := e.AssistantMessageEvent; a.Type == "text_delta" {
			s.emit(Event{Type: "delta", Text: a.Delta})
		}
	case "message_end":
		if e.Message.Role != "assistant" {
			return nil
		}
		s.success = e.Message.StopReason == "stop"
		var parts []struct{ Type, Text string }
		if json.Unmarshal(e.Message.Content, &parts) != nil {
			return errors.New("invalid Pi assistant content")
		}
		var text strings.Builder
		for _, p := range parts {
			if p.Type == "text" {
				text.WriteString(p.Text)
			}
		}
		if text.Len() > 0 {
			s.emit(Event{Type: "message", Text: text.String()})
		}
	case "tool_execution_start", "tool_execution_end":
		item := "tool"
		switch e.ToolName {
		case "bash":
			item = "commandExecution"
		case "write", "edit":
			item = "fileChange"
		}
		typ := "item/started"
		if e.Type == "tool_execution_end" {
			typ = "item/completed"
		}
		s.emit(Event{Type: typ, Item: item})
	case "agent_end":
		s.done = !e.WillRetry
	}
	return nil
}

func (s *stream) antigravity(line []byte) error {
	var e struct {
		Event string
		ID    string `json:"conversation_id"`
		Step  struct {
			ID    string `json:"conversation_id"`
			Type  string `json:"step_type"`
			Text  string `json:"text_delta"`
			State string
		} `json:"step_update"`
		Result struct {
			ID                      string `json:"conversation_id"`
			Status, Response, Error string
		}
	}
	if json.Unmarshal(line, &e) != nil || e.Event == "" || s.done {
		return errors.New("invalid Antigravity event")
	}
	if e.Event == "init" {
		return s.start(e.ID)
	}
	if s.id == "" || e.ID != "" && e.ID != s.id {
		return errors.New("unexpected Antigravity conversation")
	}
	switch e.Event {
	case "step_update":
		step := e.Step
		if step.ID != s.id {
			return errors.New("unexpected Antigravity step")
		}
		if step.Type == "agent_response" && step.Text != "" {
			s.emit(Event{Type: "delta", Text: step.Text})
		}
		if step.Type == "tool" {
			switch step.State {
			case "ACTIVE":
				s.emit(Event{Type: "item/started", Item: "tool"})
			case "DONE":
				s.emit(Event{Type: "item/completed", Item: "tool"})
			}
		}
	case "result":
		if e.Result.ID != s.id {
			return errors.New("unexpected Antigravity result")
		}
		s.done = true
		s.success = e.Result.Status == "SUCCESS" && e.Result.Error == ""
		if s.success && e.Result.Response != "" {
			s.emit(Event{Type: "message", Text: e.Result.Response})
		}
	case "error":
		return errors.New("Antigravity reported an error")
	}
	return nil
}

func (r Runner) readStream(scanner *bufio.Scanner, dir, prior string, emit func(Event)) (string, error) {
	s := stream{prior: prior, emit: emit}
	for scanner.Scan() {
		var err error
		if r.Provider == "pi" {
			err = s.pi(scanner.Bytes(), dir)
		} else {
			err = s.antigravity(scanner.Bytes())
		}
		if err != nil {
			return "", err
		}
	}
	if scanner.Err() != nil || !s.done || !s.success {
		return "", errors.New(r.Provider + " turn failed or stream incomplete")
	}
	return s.id, nil
}
