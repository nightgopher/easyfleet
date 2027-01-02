package agent

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

// Orca owns git worktrees and launches one terminal per turn. The device
// selects these paths, never the queue, the browser or model output.
type OrcaConfig struct{ CLI, Repo, Base, State string }
type orcaTree struct{ ID, Path string }
type binding struct {
	Tree                                  orcaTree
	Branch, Repo, Provider, Model, Thread string
}

func (r Runner) checkOrca() error {
	o := r.Orca
	if r.Timeout <= 0 || !streamID.MatchString(r.Project) || !filepath.IsAbs(o.CLI) || !filepath.IsAbs(o.Repo) || !filepath.IsAbs(r.Home) || o.Base == "" || strings.HasPrefix(o.Base, "-") {
		return errors.New("invalid Orca binding")
	}
	for _, bin := range []string{o.CLI, map[string]string{"pi": r.Pi, "codex": r.Codex, "antigravity": r.Agy}[r.Provider]} {
		if _, err := exec.LookPath(bin); err != nil {
			return errors.New("Orca or provider unavailable")
		}
	}
	for _, dir := range []string{o.Repo, r.Home} {
		if p, e := filepath.EvalSymlinks(dir); e != nil || p != dir || p == "/" {
			return errors.New("require canonical local paths")
		}
	}
	if !filepath.IsAbs(o.State) || o.State == r.Home || o.State == o.Repo || strings.HasPrefix(o.State, o.Repo+"/") {
		return errors.New("use a separate absolute Orca state path")
	}
	if err := os.MkdirAll(o.State, 0700); err != nil {
		return err
	}
	if p, e := filepath.EvalSymlinks(o.State); e != nil || p != o.State {
		return errors.New("invalid Orca state path")
	}
	if st, e := os.Stat(o.State); e != nil || !st.IsDir() || st.Mode().Perm()&0077 != 0 {
		return errors.New("Orca state must be private")
	}
	return nil
}

func (o OrcaConfig) call(ctx context.Context, dst any, args ...string) error {
	ctx, stop := context.WithTimeout(ctx, 60*time.Second)
	defer stop()
	cmd := exec.CommandContext(ctx, o.CLI, append(args, "--json")...)
	cmd.Dir = o.State
	cmd.WaitDelay = 2 * time.Second
	data, err := cmd.Output()
	var resp struct {
		OK     bool
		Result json.RawMessage
		Error  struct{ Code string }
	}
	if json.Unmarshal(data, &resp) != nil || err != nil || !resp.OK {
		return fmt.Errorf("Orca %s %s failed (%s)", args[0], args[1], resp.Error.Code)
	}
	if dst != nil {
		return json.Unmarshal(resp.Result, dst)
	}
	return nil
}

func gitIn(ctx context.Context, dir, index string, args ...string) (string, error) {
	cmd := exec.CommandContext(ctx, "git", append([]string{"-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"}, args...)...)
	cmd.Dir = dir
	cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + os.Getenv("HOME"), "GIT_TERMINAL_PROMPT=0"}
	if index != "" {
		cmd.Env = append(cmd.Env, "GIT_INDEX_FILE="+index)
	}
	data, err := cmd.Output()
	if err != nil {
		return "", fmt.Errorf("git %s failed", args[0])
	}
	return strings.TrimSpace(string(data)), nil
}

func (b binding) verify(ctx context.Context) error {
	dir := b.Tree.Path
	if p, e := filepath.EvalSymlinks(dir); e != nil || p != dir || !filepath.IsAbs(dir) || dir == b.Repo || b.Tree.ID == "" {
		return errors.New("invalid Orca workspace")
	}
	repo, e := gitIn(ctx, b.Repo, "", "rev-parse", "--show-toplevel")
	if e != nil || repo != b.Repo {
		return errors.New("expected repository root")
	}
	a, e := gitIn(ctx, b.Repo, "", "rev-parse", "--path-format=absolute", "--git-common-dir")
	if e != nil {
		return e
	}
	d, e := gitIn(ctx, dir, "", "rev-parse", "--path-format=absolute", "--git-common-dir")
	if e != nil || d != a {
		return errors.New("wrong Orca repository")
	}
	name, e := gitIn(ctx, dir, "", "branch", "--show-current")
	if e != nil || name != b.Branch {
		return errors.New("Orca branch changed")
	}
	return nil
}

func (b binding) save(file string) error {
	data, e := json.Marshal(b)
	if e != nil {
		return e
	}
	return saveThread(file, string(data))
}

func (b *binding) open(ctx context.Context, o OrcaConfig, file string) error {
	data, err := os.ReadFile(file)
	if err == nil {
		var saved binding
		if json.Unmarshal(data, &saved) != nil || saved.Branch != b.Branch || saved.Repo != b.Repo || saved.Provider != b.Provider || saved.Model != b.Model || (saved.Thread != "" && !validThread(saved.Thread)) {
			return errors.New("Orca binding changed")
		}
		*b = saved
		return b.verify(ctx)
	}
	if !os.IsNotExist(err) {
		return err
	}
	var result struct{ Worktree orcaTree }
	if e := o.call(ctx, &result, "worktree", "create", "--repo", "path:"+o.Repo, "--name", b.Branch, "--branch", b.Branch, "--base-branch", o.Base, "--setup", "skip"); e != nil {
		return e
	}
	b.Tree = result.Worktree
	if err = b.verify(ctx); err != nil {
		return err
	}
	return b.save(file)
}

// Keep private, per-turn tree refs. The user's index, HEAD and working files
// stay untouched. Ignored files are outside this checkpoint.
func (b binding) snapshot(state string) (string, error) {
	ctx, stop := context.WithTimeout(context.Background(), 45*time.Second)
	defer stop()
	if err := b.verify(ctx); err != nil {
		return "", err
	}
	tmp, err := os.MkdirTemp(state, "idx-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(tmp)
	git := func(args ...string) (string, error) {
		return gitIn(ctx, b.Tree.Path, filepath.Join(tmp, "index"), args...)
	}
	if _, err = git("read-tree", "HEAD"); err != nil {
		return "", err
	}
	if _, err = git("add", "-A", "--", "."); err != nil {
		return "", err
	}
	tree, err := git("write-tree")
	if err != nil {
		return "", err
	}
	if _, err = git("update-ref", "refs/easyfleet/"+b.Branch+"/"+tree, tree); err != nil {
		return "", err
	}
	return "git-tree:" + tree, nil
}

func (r Runner) runOrca(ctx context.Context, jobs []Job, send func(Event) error) (err error) {
	if len(jobs) != 1 || !streamID.MatchString(jobs[0].Session) || strings.TrimSpace(jobs[0].Prompt) == "" || len(jobs[0].Prompt) > 65536 {
		return errors.New("invalid Orca turn")
	}
	j, o := jobs[0], *r.Orca
	branch := fmt.Sprintf("ef-%x", sha256.Sum256([]byte(r.Project+"\x00"+r.Provider+"\x00"+j.Session)))[:27]
	b := binding{Repo: o.Repo, Branch: branch, Provider: r.Provider, Model: r.Model}
	file := filepath.Join(o.State, branch+".json")
	// A crashed worker leaves a fence. No automatic replay into an uncertain tree.
	lock := file + ".busy"
	if e := os.Mkdir(lock, 0700); e != nil {
		return errors.New("Orca session locked, check active turn before recovery")
	}
	release := true
	defer func() {
		if release {
			os.Remove(lock)
		}
	}()
	ctx, cancel := context.WithTimeout(ctx, r.Timeout)
	defer cancel()
	emit := func(e Event) error {
		e.Provider = r.Provider
		e.Session = j.Session
		e.Backend = "orca"
		e.Branch = branch
		return send(e)
	}
	if err = emit(Event{Type: "preparing"}); err != nil {
		return err
	}
	if err = b.open(ctx, o, file); err != nil {
		return err
	}
	if err = emit(Event{Type: "ready"}); err != nil {
		return err
	}
	answered := false
	thread, stopped, err := r.terminal(ctx, b, j.Prompt, func(e Event) error {
		if e.Type == "message" && strings.TrimSpace(e.Text) != "" {
			answered = true
		}
		return emit(e)
	})
	if err == nil && !answered {
		err = errors.New("agent finished without a reply")
	}
	release = stopped
	if !stopped {
		return errors.New("Orca termination unconfirmed, workspace fenced")
	}
	if err == nil {
		if !validThread(thread) || b.Thread != "" && b.Thread != thread {
			err = errors.New("unexpected Orca thread")
			release = false
		} else if b.Thread == "" {
			b.Thread = thread
			err = b.save(file)
			release = err == nil
		}
	}
	if e := emit(Event{Type: "saving"}); e != nil {
		return e
	}
	checkpoint, e := b.snapshot(o.State)
	if e != nil {
		release = false
		return e
	}
	end := Event{Type: "completed", Checkpoint: checkpoint}
	if err != nil {
		end.Type = "failed"
		if errors.Is(err, context.Canceled) {
			end.Type = "cancelled"
		}
		end.Error = err.Error()
	}
	return emit(end)
}
