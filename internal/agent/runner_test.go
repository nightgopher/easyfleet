package agent

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

func TestBatchValidatedBeforeFirstFork(t *testing.T) {
	if runtime.GOOS != "darwin" && runtime.GOOS != "linux" {
		t.Skip()
	}
	base, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	home, store, seed := filepath.Join(base, "private"), filepath.Join(base, "store"), filepath.Join(base, "seed")
	for _, path := range []string{home, store, seed} {
		if err := os.Mkdir(path, 0700); err != nil {
			t.Fatal(err)
		}
	}
	config := filepath.Join(base, "device.json")
	data := fmt.Sprintf(`{"mode":"export","binary":"/usr/bin/false","root":%q,"projects":{"p":{"path":%q,"project":"fleet/demo"}}}`, store, seed)
	if err := os.WriteFile(config, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("FLEET_LAYERFS_CONFIG", config)
	r := Runner{Project: "p", Codex: "/usr/bin/false", Home: home, Timeout: time.Second}
	a := Job{"a", "hello"}
	for _, jobs := range [][]Job{nil, {a, a}, {a, {"../unsafe", "test"}}, {a, {"b", " "}}, {a, {"b", "p"}, {"c", "p"}, {"d", "p"}, {"e", "p"}}} {
		var out bytes.Buffer
		if err := r.Run(context.Background(), jobs, &out); err == nil || out.Len() != 0 {
			t.Fatal(jobs, err, out.String())
		}
	}
	var out bytes.Buffer
	if err := r.Run(context.Background(), []Job{a}, &out); err == nil || !bytes.Contains(out.Bytes(), []byte(`"type":"failed"`)) {
		t.Fatal(err, out.String())
	}
}
