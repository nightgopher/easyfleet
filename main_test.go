package main

import (
	"fmt"
	"net/http"
	"net/http/httptest"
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
func TestInvalidHistoryID(t *testing.T) {
	if _, err := history("../"); err == nil {
		t.Fatal("invalid ID")
	}
}
