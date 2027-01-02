package main

import (
	"database/sql"
	"encoding/json"
	"errors"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/nightgopher/easyfleet/internal/agent"
	"github.com/nightgopher/easyfleet/internal/queue"
	_ "modernc.org/sqlite"
)

type routes map[string]queue.Device

var nameRE = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`)
var leaseRE = regexp.MustCompile(`^[A-Za-z0-9_-]{32,96}$`)
var invalid = errors.New("invalid request")
var denied = errors.New("no device grant")
var conflict = errors.New("request conflicts with stored state")
var missing = errors.New("task not found")

func (r routes) valid() bool {
	// An explicit empty table starts in standby with no worker access.
	if r == nil {
		return false
	}
	for id, d := range r {
		if !nameRE.MatchString(id) || len(id) > 36 || d.Slots < 1 || d.Slots > 4 || len(d.Projects) == 0 {
			return false
		}
		for p, tools := range d.Projects {
			if !nameRE.MatchString(p) || len(tools) == 0 {
				return false
			}
			for _, t := range tools {
				if t != "codex" && t != "pi" && t != "antigravity" {
					return false
				}
			}
		}
	}
	return true
}

func (r routes) allows(device, project, provider string) bool {
	return device != "" && slices.Contains(r[device].Projects[project], provider)
}

// An existing workbench chat pins the device selected by its private preset.
// Older CLI clients may omit the device only when the target is unambiguous.
func (s *store) bind(tx *sql.Tx, j *queue.Submission) error {
	if strings.HasPrefix(j.Session, "efc-") || strings.HasPrefix(j.ID, "eft-") {
		var c queue.Chat
		err := tx.QueryRow("SELECT project,device,provider,model FROM chat WHERE id=?", j.Session).Scan(&c.Project, &c.Device, &c.Provider, &c.Model)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if err != nil || !strings.HasPrefix(j.ID, "eft-") || c.Project != j.Project || c.Provider != j.Provider || !s.bound(c) || (j.Device != "" && j.Device != c.Device) {
			return denied
		}
		j.Device = c.Device
	} else if j.Device == "" {
		for id := range s.routes {
			if !s.routes.allows(id, j.Project, j.Provider) {
				continue
			}
			if j.Device != "" {
				return conflict
			}
			j.Device = id
		}
		// A grant change must not silently move a continuation to another host.
		var other bool
		if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM task WHERE project=? AND provider=? AND session=? AND device<>?)", j.Project, j.Provider, j.Session, j.Device).Scan(&other); err != nil {
			return err
		}
		if other {
			return conflict
		}
	}
	if !s.routes.allows(j.Device, j.Project, j.Provider) {
		return denied
	}
	return nil
}

type store struct {
	db     *sql.DB
	routes routes
	now    func() int64
}

const schema = `
PRAGMA journal_mode=WAL;
PRAGMA synchronous=FULL;
PRAGMA busy_timeout=5000;
CREATE TABLE IF NOT EXISTS chat (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, workspace TEXT NOT NULL,
 agent TEXT NOT NULL, project TEXT NOT NULL, device TEXT NOT NULL,
 provider TEXT NOT NULL, model TEXT NOT NULL, title TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_owner ON chat(owner);
CREATE TABLE IF NOT EXISTS task (
 n INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, project TEXT NOT NULL,
 provider TEXT NOT NULL, session TEXT NOT NULL, prompt TEXT NOT NULL,
 device TEXT NOT NULL, status TEXT NOT NULL, created INTEGER NOT NULL,
 updated INTEGER NOT NULL, branch TEXT DEFAULT '', checkpoint TEXT DEFAULT '',
 lease TEXT UNIQUE, last INTEGER DEFAULT 0, cancel INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS chat_turns ON task(session,n);
CREATE INDEX IF NOT EXISTS dispatch ON task(device,status,n);
CREATE INDEX IF NOT EXISTS history ON task(project,provider,session,n);
CREATE TABLE IF NOT EXISTS event (
 cursor INTEGER PRIMARY KEY, id TEXT NOT NULL, number INTEGER, data BLOB NOT NULL,
 UNIQUE(id,number)
);
CREATE INDEX IF NOT EXISTS replay ON event(id,cursor);
`

func openStore(path string, r routes) (*store, error) {
	if !r.valid() {
		return nil, errors.New("invalid device routes")
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	// A single writer serializes claim, capacity check, and append transactions.
	db.SetMaxOpenConns(1)
	if _, err = db.Exec(schema); err != nil {
		db.Close()
		return nil, err
	}
	return &store{db, r, func() int64 { return time.Now().Unix() }}, nil
}

func (s *store) update(fn func(*sql.Tx) error) error {
	tx, err := s.db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err = fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

const fields = "id,project,provider,session,prompt,device,status,created,updated,branch,checkpoint"

func scan(row interface{ Scan(...any) error }) (t queue.Task, err error) {
	err = row.Scan(&t.ID, &t.Project, &t.Provider, &t.Session, &t.Prompt, &t.Device, &t.Status, &t.Created, &t.Updated, &t.Branch, &t.Checkpoint)
	return
}

func appendEvent(tx *sql.Tx, id string, e agent.Event) error {
	data, err := json.Marshal(e)
	if err != nil {
		return err
	}
	_, err = tx.Exec("INSERT INTO event(id,data) VALUES(?,?)", id, data)
	return err
}

func (s *store) submit(j queue.Submission) (out queue.Task, err error) {
	if !nameRE.MatchString(j.ID) || !nameRE.MatchString(j.Session) || strings.TrimSpace(j.Prompt) == "" || len(j.Prompt) > 65536 {
		return out, invalid
	}
	err = s.update(func(tx *sql.Tx) error {
		if e := s.bind(tx, &j); e != nil {
			return e
		}
		t, e := scan(tx.QueryRow("SELECT "+fields+" FROM task WHERE id=?", j.ID))
		if e == nil {
			if t.Submission != j {
				return conflict
			}
			out = t
			return nil
		}
		if !errors.Is(e, sql.ErrNoRows) {
			return e
		}
		now := s.now()
		out = queue.Task{Submission: j, Status: "queued", Created: now, Updated: now}
		_, e = tx.Exec("INSERT INTO task(id,project,provider,session,prompt,device,status,created,updated) VALUES(?,?,?,?,?,?,'queued',?,?)", j.ID, j.Project, j.Provider, j.Session, j.Prompt, j.Device, now, now)
		if e != nil {
			return e
		}
		return appendEvent(tx, j.ID, agent.Event{Type: "queued"})
	})
	return
}

const active = "('running','cancelling','uncertain')"

// An expired heartbeat is not evidence that the CLI stopped. Keep the slot
// reserved until a late terminal report or an explicit operator resolution.
func (s *store) expire() error {
	return s.update(func(tx *sql.Tx) error {
		rows, e := tx.Query("SELECT id FROM task WHERE status IN ('running','cancelling') AND updated<?", s.now()-30)
		if e != nil {
			return e
		}
		ids := []string{}
		for rows.Next() {
			var id string
			if e = rows.Scan(&id); e != nil {
				rows.Close()
				return e
			}
			ids = append(ids, id)
		}
		if e = rows.Err(); e != nil {
			return e
		}
		rows.Close()
		for _, id := range ids {
			if _, e = tx.Exec("UPDATE task SET status='uncertain',updated=? WHERE id=?", s.now(), id); e != nil {
				return e
			}
			if e = appendEvent(tx, id, agent.Event{Type: "uncertain"}); e != nil {
				return e
			}
		}
		return nil
	})
}

func (s *store) claim(device string, q queue.Claim) (out queue.Task, err error) {
	if !s.routes.allows(device, q.Project, q.Provider) {
		return out, denied
	}
	if model, ok := s.routes[device].Models[q.Provider]; ok && model != q.Model {
		return out, denied
	}
	if !leaseRE.MatchString(q.Lease) {
		return out, invalid
	}
	err = s.update(func(tx *sql.Tx) error {
		prior, e := scan(tx.QueryRow("SELECT "+fields+" FROM task WHERE lease=?", q.Lease))
		if e == nil {
			if prior.Device != device || prior.Project != q.Project || prior.Provider != q.Provider || prior.Status != "running" {
				return conflict
			}
			out = prior
			return nil
		}
		if e != sql.ErrNoRows {
			return e
		}
		var used int
		if e = tx.QueryRow("SELECT count(*) FROM task WHERE device=? AND status IN "+active, device).Scan(&used); e != nil {
			return e
		}
		if used >= s.routes[device].Slots {
			return nil
		}
		model, configured := s.routes[device].Models[q.Provider]
		next, e := scan(tx.QueryRow("SELECT "+fields+` FROM task t WHERE device=? AND project=? AND provider=? AND status='queued'
        AND (substr(t.session,1,4)!='efc-' OR (? AND EXISTS (SELECT 1 FROM chat c WHERE c.id=t.session AND c.model=? AND c.device=t.device AND c.project=t.project AND c.provider=t.provider)))
        AND NOT EXISTS (SELECT 1 FROM task a WHERE a.device=t.device AND a.project=t.project AND a.provider=t.provider AND a.session=t.session
        AND a.n<t.n AND a.status IN ('queued','running','cancelling','uncertain')) ORDER BY n LIMIT 1`, device, q.Project, q.Provider, configured, model))
		if e == sql.ErrNoRows {
			return nil
		}
		if e != nil {
			return e
		}
		next.Status, next.Updated = "running", s.now()
		if _, e = tx.Exec("UPDATE task SET status=?,updated=?,lease=? WHERE id=?", next.Status, next.Updated, q.Lease, next.ID); e != nil {
			return e
		}
		out = next
		return appendEvent(tx, next.ID, agent.Event{Type: "running"})
	})
	return
}

func (s *store) report(device string, r queue.Report) (out queue.Receipt, err error) {
	if !leaseRE.MatchString(r.Lease) || !nameRE.MatchString(r.ID) {
		return out, invalid
	}
	err = s.update(func(tx *sql.Tx) error {
		var status, session, provider string
		var n int64
		e := tx.QueryRow("SELECT status,session,provider,last,cancel FROM task WHERE id=? AND device=? AND lease=?", r.ID, device, r.Lease).Scan(&status, &session, &provider, &n, &out.Cancel)
		if e == sql.ErrNoRows {
			return denied
		}
		if e != nil {
			return e
		}
		var data []byte
		if r.Event != nil {
			if r.Event.Provider != provider || r.Event.Session != session || r.Number < 1 || r.Number > n+1 {
				return conflict
			}
			data, e = json.Marshal(r.Event)
			if e != nil {
				return e
			}
			if r.Number <= n {
				var stored string
				if e = tx.QueryRow("SELECT data FROM event WHERE id=? AND number=?", r.ID, r.Number).Scan(&stored); e != nil {
					return e
				}
				if stored != string(data) {
					return conflict
				}
				return nil
			}
		}
		if status != "running" && status != "uncertain" && status != "cancelling" {
			return conflict
		}
		next := "running"
		if out.Cancel {
			next = "cancelling"
		}
		var branch, checkpoint string
		if r.Event != nil {
			ev := r.Event
			switch ev.Type {
			case "completed", "failed", "cancelled":
				next = ev.Type
				if next == "completed" && (ev.Checkpoint == "" || ev.Branch == "") {
					return invalid
				}
			case "preparing", "ready", "thread", "delta", "message", "item/started", "item/completed", "saving":
			default:
				return invalid
			}
			branch, checkpoint = ev.Branch, ev.Checkpoint
			if _, e = tx.Exec("INSERT INTO event(id,number,data) VALUES(?,?,?)", r.ID, r.Number, data); e != nil {
				return e
			}
			n++
		}
		_, e = tx.Exec(`UPDATE task SET status=?,updated=?,last=?,branch=coalesce(nullif(?,''),branch),
        checkpoint=coalesce(nullif(?,''),checkpoint) WHERE id=?`, next, s.now(), n, branch, checkpoint, r.ID)
		return e
	})
	return
}

func (s *store) stop(id string, resolve bool) (queue.Task, error) {
	return s.stopIf(id, resolve, false)
}
func (s *store) stopIf(id string, resolve, queuedOnly bool) (out queue.Task, err error) {
	err = s.update(func(tx *sql.Tx) error {
		t, e := scan(tx.QueryRow("SELECT "+fields+" FROM task WHERE id=?", id))
		if e == sql.ErrNoRows {
			return missing
		}
		if e != nil {
			return e
		}
		out = t
		if queuedOnly && t.Status != "queued" {
			return conflict
		}
		if resolve {
			if t.Status != "uncertain" {
				return conflict
			}
			out.Status = "abandoned"
		} else {
			switch t.Status {
			case "queued":
				out.Status = "cancelled"
			case "running":
				out.Status = "cancelling"
			case "uncertain":
				_, e = tx.Exec("UPDATE task SET cancel=1 WHERE id=?", id)
				return e
			default:
				return nil
			}
		}
		out.Updated = s.now()
		if _, e = tx.Exec("UPDATE task SET status=?,cancel=1,updated=? WHERE id=?", out.Status, out.Updated, id); e != nil {
			return e
		}
		return appendEvent(tx, id, agent.Event{Type: out.Status})
	})
	return
}

func (s *store) list(q queue.Query) ([]queue.Task, error) {
	rows, e := s.db.Query("SELECT "+fields+" FROM task WHERE (?='' OR id=?) ORDER BY n DESC LIMIT 100", q.ID, q.ID)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []queue.Task{}
	for rows.Next() {
		t, e := scan(rows)
		if e != nil {
			return nil, e
		}
		out = append(out, t)
	}
	return out, rows.Err()
}
func (s *store) events(q queue.Query) ([]queue.Entry, error) {
	rows, e := s.db.Query("SELECT cursor,data FROM event WHERE id=? AND cursor>? ORDER BY cursor LIMIT 200", q.ID, q.After)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []queue.Entry{}
	size := 0
	for rows.Next() {
		var a queue.Entry
		var b []byte
		if e = rows.Scan(&a.Cursor, &b); e != nil {
			return nil, e
		}
		if e = json.Unmarshal(b, &a.Event); e != nil {
			return nil, e
		}
		out = append(out, a)
		size += len(b)
		if size > 1<<20 {
			break
		}
	}
	return out, rows.Err()
}
