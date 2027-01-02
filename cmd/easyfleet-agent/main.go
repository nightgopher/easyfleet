// easyfleet-agent accepts a JSON array of local tasks and emits JSON Lines.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
	"time"
	"unicode/utf8"

	"github.com/nightgopher/easyfleet/internal/agent"
	"github.com/nightgopher/easyfleet/internal/queue"
	"path/filepath"
)

func readJobs(input io.Reader) ([]agent.Job, error) {
	const limit = 1 << 20
	data, err := io.ReadAll(io.LimitReader(input, limit+1))
	if err != nil || len(data) > limit || !utf8.Valid(data) {
		return nil, errors.New("expected up to 1 MiB of UTF-8 JSON")
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	var jobs []agent.Job
	if dec.Decode(&jobs) != nil || dec.Decode(new(any)) != io.EOF {
		return nil, errors.New("expected one JSON array of session and prompt pairs")
	}
	return jobs, nil
}

func run() error {
	var r agent.Runner
	var oc agent.OrcaConfig
	flag.StringVar(&oc.CLI, "orca", "", "Orca CLI path (use Orca worktrees and terminals)")
	flag.StringVar(&oc.Repo, "orca-repo", "", "approved local repository path")
	flag.StringVar(&oc.Base, "orca-base", "main", "local base ref for new worktrees")
	child := flag.String("orca-turn", "", "internal one-shot terminal socket")
	socket := flag.String("queue", "", "dedicated EasyFleet device socket")
	slots := flag.Int("slots", 1, "queue worker concurrency (1-4)")
	once := flag.Bool("once", false, "claim at most one task, then exit")
	flag.StringVar(&r.Project, "project", "", "project ID in FLEET_LAYERFS_CONFIG")
	flag.StringVar(&r.Provider, "provider", "codex", "codex, pi or antigravity")
	flag.StringVar(&r.Home, "home", "", "dedicated private provider directory")
	var legacy string
	flag.StringVar(&legacy, "codex-home", "", "legacy Codex alias for -home")
	flag.StringVar(&r.Pi, "pi", "pi", "Pi executable")
	flag.StringVar(&r.Agy, "agy", "agy", "Antigravity executable")
	flag.StringVar(&r.Codex, "codex", "codex", "Codex executable")
	flag.StringVar(&r.Model, "model", "", "override configured model")
	flag.DurationVar(&r.Timeout, "timeout", 30*time.Minute, "time limit per task, excluding checkpoint cleanup")
	flag.Usage = func() {
		fmt.Fprintln(os.Stderr, `Usage: easyfleet-agent -project ID -home DIR [-provider NAME] < jobs.json
       easyfleet-agent -project ID -home DIR -provider NAME -queue SOCKET [-slots N]
stdin: [{"session":"ui","prompt":"..."}] (1-4 independent sessions)
stdout: one JSON event per line`)
		flag.PrintDefaults()
	}
	flag.Parse()
	if *child != "" {
		return agent.OrcaTurn(*child)
	}
	if oc.CLI != "" {
		oc.State = r.Home
		r.Home = os.Getenv("HOME")
		if *socket == "" {
			return errors.New("Orca requires a device queue")
		}
		r.Orca = &oc
	} else if oc.Repo != "" {
		return errors.New("missing Orca CLI")
	}
	if legacy != "" {
		if r.Provider != "codex" || r.Home != "" {
			return errors.New("use -home with a dedicated directory for the selected provider")
		}
		r.Home = legacy
	}
	if flag.NArg() != 0 || r.Project == "" || r.Home == "" {
		flag.Usage()
		return errors.New("invalid arguments")
	}
	var jobs []agent.Job
	if *socket == "" {
		if *once || *slots != 1 {
			return errors.New("-once and -slots require -queue")
		}
		var err error
		jobs, err = readJobs(os.Stdin)
		if err != nil {
			return err
		}
	} else if !filepath.IsAbs(*socket) || r.Timeout <= 0 {
		return errors.New("use an absolute queue socket and positive timeout")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if *socket != "" {
		return queue.NewClient(*socket).RunWorker(ctx, r, *slots, *once)
	}
	return r.Run(ctx, jobs, os.Stdout)
}

func main() {
	// A closed event consumer must allow checkpoint cleanup to finish.
	signal.Ignore(syscall.SIGPIPE)
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
