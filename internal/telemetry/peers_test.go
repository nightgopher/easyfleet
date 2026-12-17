package telemetry

import (
	"context"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestTaggedPeer(t *testing.T) {
	t.Setenv("FLEET_PEER_SAMPLES", t.TempDir())
	id := ""
	h := peerHandler(func(context.Context, string) string { return id })
	const body = `{"CPU":7,"Memory":{"Used":20,"Total":100},"Disk":{"Used":1,"Total":2},"Load":[1,2,3],"Uptime":1}`
	post := func(addr, b string) int {
		r := httptest.NewRequest("POST", "/metrics", strings.NewReader(b))
		r.RemoteAddr = addr + ":123"
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Forwarded-For", "100.64.0.6")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w.Code
	}
	const ip = "100.64.0.10"
	if post(ip, body) != 403 {
		t.Fatal("untagged")
	}
	id = "10"
	if post("192.0.2.9", body) != 403 || post(ip, body+body) != 400 || post(ip, body) != 204 || post(ip, body) != 429 {
		t.Fatal("admission")
	}
	if len(Read("10")) != 1 || len(Read("6")) != 0 || peerFile("../x") != "" {
		t.Fatal("identity")
	}
}

func TestAccessReceipt(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("FLEET_PEER_SAMPLES", dir)
	if PeerAccess("10") != nil {
		t.Fatal("unmanaged device")
	}
	if err := os.WriteFile(peerFile("10"), []byte("[]"), 0600); err != nil {
		t.Fatal(err)
	}
	if a := PeerAccess("10"); a == nil || a.Unknown || len(a.Sources) > 0 {
		t.Fatal(a)
	}
	for i, s := range []string{`{"id":"10","ip":"100.64.0.8","sources":["2"],"services":["magpie"]}`, `{"id":"11","ip":"100.64.0.8","sources":[],"services":[]}`, `{"id":"10","ip":"100.64.0.8","sources":["bad"],"services":[]}`} {
		if err := os.WriteFile(dir+"/10.access", []byte(s), 0600); err != nil {
			t.Fatal(err)
		}
		if a := PeerAccess("10"); a == nil || a.Unknown != (i > 0) {
			t.Fatal(a)
		}
	}
}
