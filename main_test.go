package main

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestLive(t *testing.T) {
	now := time.Now().UTC()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer test" {
			t.Error("missing header")
		}
		fmt.Fprintf(w, "data: {\"generatedAt\":%q,\"devices\":[{\"self\":true,\"online\":true,\"metrics\":{\"at\":%q}},{\"online\":false,\"metrics\":{\"at\":%q}},{\"online\":true,\"metrics\":{\"at\":%q}}]}\n", now.Format(time.RFC3339), now.Format(time.RFC3339), now.Format(time.RFC3339), now.Add(-time.Hour).Format(time.RFC3339))
	}))
	defer server.Close()
	source = server.URL
	token = "test"
	s, e := snapshot()
	if e != nil || len(s.Devices) != 3 || s.Devices[0].Name != "Mini" || s.Devices[0].Metrics == nil || s.Devices[1].Metrics != nil || s.Devices[2].Metrics != nil {
		t.Fatal(s, e)
	}
}
func TestSummary(t *testing.T) {
	n := 12.3
	if !strings.Contains(summary([]Point{{V: nil}, {V: &n}}), "1个分钟采样") {
		t.Fatal("missing values counted")
	}
	if _, err := history("../"); err == nil {
		t.Fatal("invalid ID")
	}
}
func TestForm(t *testing.T) {
	w := httptest.NewRecorder()
	start(w, httptest.NewRequest("POST", "/api/jobs", strings.NewReader("{}")))
	if w.Code != 400 {
		t.Fatal(w.Code)
	}
}
