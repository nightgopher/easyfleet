//go:build darwin || linux

package agent

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

// Pi's bash tool starts a new process group. Killing just the agent group
// would otherwise leave the shell alive to write after a cancelled receipt.
func TestOrcaStopNestedGroup(t *testing.T) {
	if os.Getenv("EF_TEST_NEST") == "1" {
		c := exec.Command("/bin/sh", "-c", "echo started > ready; sleep 1; echo late > late")
		c.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
		if err := c.Run(); err != nil {
			os.Exit(1)
		}
		os.Exit(0)
	}
	dir := t.TempDir()
	child := exec.Command(os.Args[0], "-test.run=^TestOrcaStopNestedGroup$")
	child.Env = append(os.Environ(), "EF_TEST_NEST=1")
	child.Dir = dir
	isolateProcess(child)
	if e := child.Start(); e != nil {
		t.Fatal(e)
	}
	deadline := time.Now().Add(5 * time.Second)
	for {
		if _, err := os.Stat(filepath.Join(dir, "ready")); err == nil {
			break
		}
		if time.Now().After(deadline) {
			child.Process.Kill()
			child.Wait()
			t.Fatal("child not ready")
		}
		time.Sleep(10 * time.Millisecond)
	}
	stopped := stopTree(child)
	child.Wait()
	if !stopped {
		t.Fatal("could not confirm stop")
	}
	time.Sleep(1100 * time.Millisecond)
	if _, e := os.Stat(filepath.Join(dir, "late")); !os.IsNotExist(e) {
		t.Fatal("late write")
	}
}

func TestOrcaSnapshotAndDrift(t *testing.T) {
	dir, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	repo, tree := filepath.Join(dir, "repo"), filepath.Join(dir, "work")
	run := func(d string, args ...string) string {
		cmd := exec.Command("git", args...)
		cmd.Dir = d
		data, e := cmd.CombinedOutput()
		if e != nil {
			t.Fatalf("%s: %v", data, e)
		}
		return string(data)
	}
	run(dir, "init", "-q", "-b", "main", repo)
	// Construct a fixture tree using a local bare object, without any author configuration.
	obj := exec.Command("git", "hash-object", "-t", "commit", "-w", "--stdin")
	obj.Dir = repo
	blob := run(repo, "write-tree")
	in, err := obj.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	go func() {
		defer in.Close()
		fmt.Fprintf(in, "tree %sauthor test <test@example.invalid> 1000000000 +0000\ncommitter test <test@example.invalid> 1000000000 +0000\n\ntest\n", blob)
	}()
	id, err := obj.Output()
	if err != nil {
		t.Fatal(err)
	}
	run(repo, "update-ref", "refs/heads/main", string(id[:len(id)-1]))
	run(repo, "worktree", "add", "-b", "ef-test", tree)
	if err = os.WriteFile(filepath.Join(tree, "new.txt"), []byte("test"), 0600); err != nil {
		t.Fatal(err)
	}
	b := binding{Repo: repo, Branch: "ef-test", Tree: orcaTree{ID: "wk", Path: tree}}
	cp, err := b.snapshot(dir)
	if err != nil {
		t.Fatal(err)
	}
	if got := run(repo, "show", cp[len("git-tree:"):]+":new.txt"); got != "test" {
		t.Fatal(got)
	}
	if got := run(tree, "diff", "--cached", "--name-only"); got != "" {
		t.Fatal("touched index", got)
	}
	run(tree, "switch", "-c", "changed")
	if b.verify(context.Background()) == nil {
		t.Fatal("accepted drift")
	}
}
