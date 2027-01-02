package main

import (
	"path/filepath"
	"strings"
	"testing"

	"github.com/nightgopher/easyfleet/internal/agent"
	"github.com/nightgopher/easyfleet/internal/queue"
)

func TestChatBindingReplayAndRecovery(t *testing.T) {
	path := filepath.Join(t.TempDir(), "q.sqlite")
	start := func() *store {
		s := testStore(t, path)
		d := s.routes["mac"]
		d.Models = map[string]string{"pi": "sample"}
		s.routes["mac"] = d
		return s
	}
	s := start()
	c := queue.Chat{ID: "efc-one", Owner: "u", Workspace: "w", Project: "p", Agent: "a", Device: "mac", Provider: "pi"}
	if _, err := s.openChat(c); err != denied {
		t.Fatal("accepted unbound model", err)
	}
	c.Model = "sample"
	if _, err := s.openChat(c); err != nil {
		t.Fatal(err)
	}
	if _, err := s.dispatch("mac", "chats", strings.NewReader(`{"owner":"u"}`)); err != denied {
		t.Fatal("worker could read chats")
	}
	bad := job("eft-other", c.ID)
	bad.Provider = "codex"
	if _, err := s.submit(bad); err != denied {
		t.Fatal("wrong provider", err)
	}
	j := job("eft-one", c.ID)
	for range 2 {
		if _, err := s.submit(j); err != nil {
			t.Fatal(err)
		}
	}
	q := claim(1)
	if _, err := s.claim("mac", q); err != denied {
		t.Fatal("worker model not pinned", err)
	}
	q.Model = c.Model
	if task, err := s.claim("mac", q); err != nil || task.ID != j.ID {
		t.Fatal(task, err)
	}
	if _, err := s.stopIf(j.ID, false, true); err != conflict {
		t.Fatal("cancelled active turn", err)
	}
	for i, e := range []agent.Event{{Type: "delta", Text: "visible"}, {Type: "message", Text: "visible"}, {Type: "item/completed", Item: "tool"}, {Type: "message", Text: "done"}, {Type: "completed", Branch: "b", Checkpoint: "v"}} {
		e.Provider, e.Session = c.Provider, c.ID
		if _, err := s.report("mac", queue.Report{Lease: q.Lease, ID: j.ID, Number: int64(i + 1), Event: &e}); err != nil {
			t.Fatal(err)
		}
	}
	if err := s.db.Close(); err != nil {
		t.Fatal(err)
	}
	s = start()
	if chats, err := s.chats(queue.ChatQuery{Owner: "u"}); err != nil || len(chats) != 1 || chats[0].ID != c.ID {
		t.Fatal(chats, err)
	}
	for _, tc := range []struct {
		owner   string
		pending bool
		count   int
	}{{"other", false, 0}, {"u", true, 0}, {"u", false, 1}} {
		turns, err := s.turns(queue.ChatQuery{Owner: tc.owner, Session: c.ID, Pending: tc.pending})
		if err != nil || len(turns) != tc.count {
			t.Fatal(turns, err)
		}
		if tc.count == 1 && turns[0].Reply != "visible\n\ndone" {
			t.Fatal(turns)
		}
	}
}
