package telemetry

import (
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestBoundSample(t *testing.T) {
	path := t.TempDir() + "/cache"
	t.Setenv("FLEET_SAMPLE_FILE", path)
	t.Setenv("FLEET_SAMPLE_ID", "bound")
	post := func(body string) int {
		w := httptest.NewRecorder()
		Receive(w, httptest.NewRequest("POST", "/", strings.NewReader(body)))
		return w.Code
	}
	const body = `{"CPU":30,"Memory":{"Used":20,"Total":100},"Disk":{"Used":1,"Total":2},"Load":[1,2,3],"Uptime":1}`
	for _, bad := range []string{"{}", strings.Replace(body, "30", "130", 1), strings.Replace(body, "20", "101", 1), strings.Replace(body, "{", `{"ID":"other",`, 1)} {
		if post(bad) != 400 {
			t.Fatal("accepted invalid sample")
		}
	}
	if post(body) != 204 || post(body) != 429 {
		t.Fatal("rate limit")
	}
	if len(Read("other")) != 0 {
		t.Fatal("wrong device")
	}
	rows := Read("bound")
	if len(rows) != 1 || rows[0].CPU != 30 {
		t.Fatal("missing sample")
	}
	rows[0].At = time.Now().Add(-61 * time.Minute)
	if save(path, rows) != nil || len(Read("bound")) != 0 {
		t.Fatal("expired sample")
	}
}
