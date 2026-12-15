package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestDirectoryAndRoutingScopes(t *testing.T) {
	old := *directoryDaemon
	*directoryDaemon = "company"
	t.Cleanup(func() { *directoryDaemon = old; delete(locations, "personal") })
	locations["personal"] = []string{"Projects"}
	t.Setenv("FLEET_HOSTS", "personal=mac,company=mac")
	t.Setenv("FLEET_FOLDER_PEERS", "fleet-folders-mac=personal")
	w := httptest.NewRecorder()
	routing(w, httptest.NewRequest("GET", "/dispatch/routing", nil), http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.Write([]byte(`{"id":"me"}`)) }))
	var v struct{ Hosts map[string]routeHost }
	if json.Unmarshal(w.Body.Bytes(), &v) != nil || !v.Hosts["personal"].Folders || v.Hosts["personal"].Bound || !v.Hosts["company"].Bound {
		t.Fatal("folder access changed routing eligibility")
	}
}

func TestInspectDirectory(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	root := filepath.Join(home, "Projects", "demo")
	if err := os.MkdirAll(root, 0700); err != nil {
		t.Fatal(err)
	}
	run := func(args ...string) {
		c := exec.Command("git", args...)
		c.Dir = root
		if out, err := c.CombinedOutput(); err != nil {
			t.Fatal(string(out), err)
		}
	}
	inspect := func(name string) (listing, error) {
		cmd := directoryCommand(context.Background(), "local", "Projects")
		cmd.Stdin = strings.NewReader(`{"parts":["Projects","` + name + `"],"inspect":true}`)
		b, e := cmd.Output()
		var result listing
		if e != nil {
			return result, e
		}
		if strings.Contains(string(b), "example.org") || strings.Contains(string(b), "sample.txt") {
			t.Fatal("returned repository details")
		}
		return result, json.Unmarshal(b, &result)
	}
	d, err := inspect("demo")
	if err != nil || d.Git == nil || d.Git.Kind != "folder" {
		t.Fatal(err, d)
	}
	run("init", "-q")
	run("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-qm", "test")
	run("remote", "add", "origin", "git@example.org:team/demo.git")
	first, err := inspect("demo")
	if err != nil || first.Git == nil || first.Git.Repo == "" || first.Git.Dirty == nil || *first.Git.Dirty {
		t.Fatal(err, first.Git)
	}
	run("remote", "set-url", "origin", "https://example.org/team/demo")
	if err := os.WriteFile(filepath.Join(root, "sample.txt"), []byte("test"), 0600); err != nil {
		t.Fatal(err)
	}
	second, err := inspect("demo")
	if err != nil || second.Git.Repo != first.Git.Repo || second.Git.Head != first.Git.Head || !*second.Git.Dirty {
		t.Fatal(err, second.Git)
	}
	if err := os.Symlink(root, filepath.Join(home, "Projects", "link")); err != nil {
		t.Fatal(err)
	}
	if _, err := inspect("link"); err == nil {
		t.Fatal("followed symlink")
	}
}
