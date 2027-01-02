package agent

import (
	"bufio"
	"strings"
	"testing"
)

func TestRejectIncompleteAndMismatchedStreams(t *testing.T) {
	pi := `{"type":"session","id":"id","cwd":"/work"}
{"type":"message_end","message":{"role":"assistant","content":[],"stopReason":"stop"}}
`
	agy := `{"event":"init","conversation_id":"id"}
`
	for _, tc := range []struct{ provider, events string }{
		{"pi", pi},
		{"pi", pi + `{"type":"agent_end","willRetry":true}`},
		{"pi", strings.Replace(pi, "stop\"", "error\"", 1) + `{"type":"agent_end"}`},
		{"pi", strings.Replace(pi, "/work", "/other", 1) + `{"type":"agent_end"}`},
		{"antigravity", agy},
		{"antigravity", agy + `{"event":"result","result":{"status":"SUCCESS","conversation_id":"other"}}`},
		{"antigravity", agy + `{"event":"result","result":{"status":"ERROR","conversation_id":"id"}}`},
	} {
		scanner := bufio.NewScanner(strings.NewReader(tc.events))
		if _, err := (Runner{Provider: tc.provider}).readStream(scanner, "/work", "id", func(Event) {}); err == nil {
			t.Fatal(tc)
		}
	}
}

func TestProviderSessionIsolation(t *testing.T) {
	for _, id := range []string{"../outside", "--flag", "other", ""} {
		s := stream{prior: "expected", emit: func(Event) { t.Fatal("unexpected event") }}
		if s.start(id) == nil {
			t.Fatal(id)
		}
	}
}
