// easyfleet-server serves a single trusted owner's control socket and
// separate, project-scoped worker sockets. No Multica account is required.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode/utf8"

	"github.com/nightgopher/easyfleet/internal/agent"
	"github.com/nightgopher/easyfleet/internal/queue"
)

func decode(r io.Reader, v any) error {
	data, err := io.ReadAll(r)
	if err != nil || !utf8.Valid(data) {
		return invalid
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.DisallowUnknownFields()
	if d.Decode(v) != nil || d.Decode(new(any)) != io.EOF {
		return invalid
	}
	return nil
}

func (s *store) dispatch(device, action string, body io.Reader) (any, error) {
	if device != "" {
		switch action {
		case "claim":
			var req queue.Claim
			if decode(body, &req) != nil {
				return nil, invalid
			}
			return s.claim(device, req)
		case "report":
			var req queue.Report
			if decode(body, &req) != nil {
				return nil, invalid
			}
			return s.report(device, req)
		}
		return nil, denied
	}
	switch action {
	case "open-chat":
		var c queue.Chat
		if decode(body, &c) != nil {
			return nil, invalid
		}
		return s.openChat(c)
	case "chats", "turns":
		var q queue.ChatQuery
		if decode(body, &q) != nil || !nameRE.MatchString(q.Owner) || (q.Session != "" && !nameRE.MatchString(q.Session)) {
			return nil, invalid
		}
		if action == "chats" {
			return s.chats(q)
		}
		return s.turns(q)
	case "routes":
		return s.routes, nil
	case "submit":
		var req queue.Submission
		if decode(body, &req) != nil {
			return nil, invalid
		}
		return s.submit(req)
	case "tasks", "events", "cancel", "cancel-queued", "resolve":
		var q queue.Query
		if decode(body, &q) != nil || (q.ID != "" || action != "tasks") && !nameRE.MatchString(q.ID) || q.After < 0 {
			return nil, invalid
		}
		switch action {
		case "tasks":
			return s.list(q)
		case "events":
			return s.events(q)
		default:
			return s.stopIf(q.ID, action == "resolve", action == "cancel-queued")
		}
	}
	return nil, denied
}

func (s *store) api(device string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.Header.Get("Content-Type") != "application/json" {
			http.Error(w, "invalid request", 400)
			return
		}
		result, err := s.dispatch(device, strings.TrimPrefix(r.URL.Path, "/"), http.MaxBytesReader(w, r.Body, 20<<20))
		if err != nil {
			status := map[error]int{invalid: 400, denied: 403, conflict: 409, missing: 404}[err]
			if status == 0 {
				status = 500
			}
			http.Error(w, http.StatusText(status), status)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(result)
	})
}

func listen(dir, name string) (net.Listener, error) {
	path := filepath.Join(dir, name+".sock")
	if fi, err := os.Lstat(path); err == nil {
		if fi.Mode()&os.ModeSocket == 0 {
			return nil, errors.New("socket path already used")
		}
		// Only the holder of this state directory's process lock may rebind.
		if err = os.Remove(path); err != nil {
			return nil, err
		}
	}
	return net.Listen("unix", path)
}

func serve(ctx context.Context, dir, config string) error {
	b, err := os.ReadFile(config)
	if err != nil {
		return err
	}
	var grants routes
	if decode(bytes.NewReader(b), &grants) != nil || !grants.valid() {
		return errors.New("expected device IDs, slots and one owner per project")
	}
	return runServer(ctx, dir, grants, nil)
}

func runServer(ctx context.Context, dir string, grants routes, local []agent.Runner) error {
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	fi, err := os.Lstat(dir)
	if err != nil || !fi.IsDir() || fi.Mode().Perm()&0077 != 0 {
		return errors.New("state directory must be private (0700)")
	}
	lock, err := os.OpenFile(filepath.Join(dir, "server.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer lock.Close()
	if syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil {
		return errors.New("state directory already in use")
	}
	s, err := openStore(filepath.Join(dir, "queue.sqlite"), grants)
	if err != nil {
		return err
	}
	defer s.db.Close()
	if err = s.expire(); err != nil {
		return err
	}
	names := map[string]string{"control": ""}
	for id := range grants {
		names["device-"+id] = id
	}
	var servers []*http.Server
	var wg sync.WaitGroup
	errs := make(chan error, len(names)+len(local)+1)
	defer func() {
		stop, end := context.WithTimeout(context.Background(), 8*time.Second)
		defer end()
		for _, srv := range servers {
			if srv.Shutdown(stop) != nil {
				srv.Close()
			}
		}
		wg.Wait()
	}()
	for name, device := range names {
		ln, e := listen(dir, name)
		if e != nil {
			return e
		}
		srv := &http.Server{Handler: s.api(device), ReadTimeout: 10 * time.Second, WriteTimeout: 15 * time.Second, IdleTimeout: 30 * time.Second}
		servers = append(servers, srv)
		wg.Add(1)
		go func() { defer wg.Done(); errs <- srv.Serve(ln) }()
	}
	if len(local) > 0 {
		// Let workers finish cancellation and persist their final events
		// while the controller is still serving its sockets.
		clientCtx, cancel := context.WithCancel(ctx)
		var clients sync.WaitGroup
		defer func() { cancel(); clients.Wait() }()
		for _, r := range local {
			clients.Add(1)
			go func() {
				defer clients.Done()
				c := queue.NewClient(filepath.Join(dir, "device-local.sock"))
				errs <- c.RunWorker(clientCtx, r, grants["local"].Slots, false)
			}()
		}
		clients.Add(1)
		go func() {
			defer clients.Done()
			errs <- console(clientCtx, queue.NewClient(filepath.Join(dir, "control.sock")))
		}()
	}
	tick := time.NewTicker(3 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case err := <-errs:
			return err
		case <-tick.C:
			if err = s.expire(); err != nil {
				return err
			}
		}
	}
}

func run(ctx context.Context) error {
	dir := flag.String("dir", "", "absolute private state directory")
	config := flag.String("config", "", "device and project grants JSON (serve)")
	project := flag.String("project", "", "local project ID")
	slots := flag.Int("slots", 2, "total local concurrency (1-4)")
	homes := map[string]*string{}
	for _, provider := range []string{"pi", "codex", "antigravity"} {
		homes[provider] = flag.String(provider+"-home", "", "private "+provider+" profile for local mode")
	}
	after := flag.Int64("after", 0, "last event cursor received")
	flag.Usage = func() {
		fmt.Fprintln(os.Stderr, "easyfleet-server -dir DIR [-config FILE] local|serve|console|routes|submit|tasks [ID]|events ID|cancel ID|resolve ID")
		flag.PrintDefaults()
	}
	flag.Parse()
	if !filepath.IsAbs(*dir) || flag.NArg() < 1 {
		flag.Usage()
		return invalid
	}
	action := flag.Arg(0)
	c := queue.NewClient(filepath.Join(*dir, "control.sock"))
	var body any = queue.Query{ID: flag.Arg(1), After: *after}
	switch action {
	case "local":
		var runners []agent.Runner
		var providers []string
		for _, provider := range []string{"pi", "codex", "antigravity"} {
			home := *homes[provider]
			if home == "" {
				continue
			}
			r := agent.Runner{Provider: provider, Home: home, Project: *project, Timeout: 30 * time.Minute, Pi: "pi", Codex: "codex", Agy: "agy"}
			if err := r.Check(); err != nil {
				return err
			}
			providers = append(providers, provider)
			runners = append(runners, r)
		}
		grants := routes{"local": {Slots: *slots, Projects: map[string][]string{*project: providers}}}
		if !grants.valid() || *config != "" {
			return errors.New("local mode needs -project, 1 to 4 slots and at least one provider home, without -config")
		}
		return runServer(ctx, *dir, grants, runners)
	case "serve":
		return serve(ctx, *dir, *config)
	case "console":
		return console(ctx, c)
	case "submit":
		var j queue.Submission
		if decode(io.LimitReader(os.Stdin, 512<<10), &j) != nil {
			return invalid
		}
		body = j
	case "events", "cancel", "resolve":
		if flag.NArg() != 2 {
			return invalid
		}
	case "tasks", "routes":
	default:
		flag.Usage()
		return invalid
	}
	var result json.RawMessage
	if err := c.Call(ctx, action, body, &result); err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(result)
}

func main() {
	syscall.Umask(0077)
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
