package agent

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

const handshake = `{"id":1,"result":{}}
{"id":2,"result":{"thread":{"id":"tid"},"approvalPolicy":"never","cwd":"/work","sandbox":{"type":"workspaceWrite","networkAccess":false,"writableRoots":[]}}}
`

func transcript(data string, prior string) (string, []Event, error) {
	var input bytes.Buffer
	var events []Event
	s := server{input: json.NewEncoder(&input), output: bufio.NewScanner(strings.NewReader(data)), emit: func(e Event) { events = append(events, e) }}
	err := s.run("/work", prior, "hello", "")
	return input.String(), events, err
}

func TestResumeAndFilterNotifications(t *testing.T) {
	sent, events, err := transcript(handshake+`{"id":3,"result":{"turn":{"id":"turn"}}}
{"method":"item/agentMessage/delta","params":{"threadId":"other","turnId":"turn","delta":"ignored"}}
{"method":"item/agentMessage/delta","params":{"threadId":"tid","turnId":"wrong","delta":"ignored"}}
{"method":"item/agentMessage/delta","params":{"threadId":"tid","turnId":"turn","delta":"answer"}}
{"method":"turn/completed","params":{"threadId":"tid","turn":{"id":"turn","status":"completed"}}}
`, "tid")
	if err != nil || len(events) != 2 || !events[0].Resumed || events[1].Text != "answer" {
		t.Fatal(err, events)
	}
	for _, field := range []string{`"method":"thread/resume"`, `"threadId":"tid"`, `"excludeSlashTmp":true`, `"excludeTmpdirEnvVar":true`, `"networkAccess":false`, `"approvalPolicy":"never"`, `"writableRoots":["/work"]`} {
		if !strings.Contains(sent, field) {
			t.Error("missing", field)
		}
	}
}

func TestRejectUnexpectedSessionOrPermissions(t *testing.T) {
	for _, pair := range [][2]string{{"never", "on-request"}, {"false", "true"}, {"false", "null"}, {"[]", `["/outside"]`}, {"/work", "/outside"}, {"workspaceWrite", "dangerFullAccess"}, {"tid", "other"}} {
		sent, _, err := transcript(strings.Replace(handshake, pair[0], pair[1], 1), "tid")
		if err == nil || strings.Contains(sent, "turn/start") {
			t.Fatal(pair, err, sent)
		}
	}
	sent, _, err := transcript(handshake+`{"id":42,"method":"item/commandExecution/requestApproval"}`, "")
	if err == nil || !strings.Contains(err.Error(), "no approval") || strings.Contains(sent, "42") {
		t.Fatal(sent, err)
	}
}

func TestTimeoutDuringHandshake(t *testing.T) {
	if runtime.GOOS != "darwin" && runtime.GOOS != "linux" {
		t.Skip()
	}
	dir := t.TempDir()
	path := filepath.Join(dir, "silent")
	if err := os.WriteFile(path, []byte("#!/bin/sh\nexec /bin/cat >/dev/null\n"), 0700); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Millisecond)
	defer cancel()
	_, stopped, err := (Runner{Home: dir, Codex: path}).execute(ctx, dir, "branch", "", "prompt", func(Event) {})
	if !errors.Is(err, context.DeadlineExceeded) || !stopped {
		t.Fatal(stopped, err)
	}
}
