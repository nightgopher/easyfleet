package main

import (
	"database/sql"
	"encoding/json"
	"strings"

	"github.com/nightgopher/easyfleet/internal/agent"
	"github.com/nightgopher/easyfleet/internal/queue"
)

func (s *store) bound(c queue.Chat) bool {
	model, ok := s.routes[c.Device].Models[c.Provider]
	return ok && model == c.Model && c.Device != "" && s.routes.owner(c.Project, c.Provider) == c.Device
}

func (s *store) openChat(c queue.Chat) (queue.Chat, error) {
	if !strings.HasPrefix(c.ID, "efc-") || !nameRE.MatchString(c.ID) || !nameRE.MatchString(c.Agent) || !nameRE.MatchString(c.Owner) || !nameRE.MatchString(c.Workspace) || len(c.Title) > 512 {
		return c, invalid
	}
	if !s.bound(c) {
		return c, denied
	}
	c.Created = s.now()
	c.Updated = c.Created
	err := s.update(func(tx *sql.Tx) error {
		var n int
		if e := tx.QueryRow("SELECT count(*) FROM task WHERE session=?", c.ID).Scan(&n); e != nil {
			return e
		}
		if n > 0 {
			return conflict
		}
		_, e := tx.Exec("INSERT INTO chat(id,owner,workspace,agent,project,device,provider,model,title,created) VALUES(?,?,?,?,?,?,?,?,?,?)", c.ID, c.Owner, c.Workspace, c.Agent, c.Project, c.Device, c.Provider, c.Model, c.Title, c.Created)
		return e
	})
	return c, err
}

func (s *store) chats(q queue.ChatQuery) ([]queue.Chat, error) {
	rows, e := s.db.Query(`SELECT c.id,c.owner,c.workspace,c.agent,c.project,c.device,c.provider,c.model,c.title,c.created,
 coalesce((SELECT max(updated) FROM task WHERE session=c.id),c.created) AS updated
 FROM chat c WHERE owner=? AND (?='' OR c.id=?) ORDER BY updated DESC,c.rowid DESC`, q.Owner, q.Session, q.Session)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []queue.Chat{}
	for rows.Next() {
		var c queue.Chat
		if e = rows.Scan(&c.ID, &c.Owner, &c.Workspace, &c.Agent, &c.Project, &c.Device, &c.Provider, &c.Model, &c.Title, &c.Created, &c.Updated); e != nil {
			return nil, e
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

// Read committed assistant messages only. Deltas are already represented by
// the final message. Never expose leases, tool arguments or raw CLI errors.
func (s *store) turns(q queue.ChatQuery) ([]queue.Turn, error) {
	if !q.Pending && q.Session == "" {
		return nil, invalid
	}
	query := "SELECT " + fields + ` FROM task t WHERE session IN (SELECT id FROM chat WHERE owner=? AND (?='' OR id=?))`
	if q.Pending {
		query += " AND status IN ('queued','running','cancelling','uncertain')"
	}
	rows, e := s.db.Query(query+" ORDER BY n", q.Owner, q.Session, q.Session)
	if e != nil {
		return nil, e
	}
	out := []queue.Turn{}
	for rows.Next() {
		t, err := scan(rows)
		if err != nil {
			rows.Close()
			return nil, err
		}
		out = append(out, queue.Turn{Task: t})
	}
	rows.Close()
	if e = rows.Err(); e != nil || q.Pending || len(out) == 0 {
		return out, e
	}
	byID := map[string]*queue.Turn{}
	for i := range out {
		byID[out[i].ID] = &out[i]
	}
	events, e := s.db.Query(`SELECT id,data FROM event WHERE id IN (SELECT id FROM task WHERE session=?) AND json_extract(CAST(data AS TEXT),'$.type')='message' ORDER BY cursor`, q.Session)
	if e != nil {
		return nil, e
	}
	defer events.Close()
	for events.Next() {
		var id string
		var raw []byte
		var ev agent.Event
		if e = events.Scan(&id, &raw); e != nil {
			return nil, e
		}
		if e = json.Unmarshal(raw, &ev); e != nil {
			return nil, e
		}
		if t := byID[id]; t != nil && ev.Text != "" {
			if t.Reply != "" {
				t.Reply += "\n\n"
			}
			t.Reply += ev.Text
		}
	}
	return out, events.Err()
}
