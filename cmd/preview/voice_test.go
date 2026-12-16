package main

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestVoice(t *testing.T) {
	old := *directoryDaemon
	*directoryDaemon = "mini"
	defer func() { *directoryDaemon = old }()
	home := t.TempDir()
	t.Setenv("HOME", home)
	bin := filepath.Join(home, ".local/bin")
	if err := os.MkdirAll(bin, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(bin, "fleet-magpie"), []byte(`#!/bin/sh
test "$1" = audio/transcriptions || exit 1
test "$MAGPIE_ASR" = ea-free/FunAudioLLM/SenseVoiceSmall || exit 1
cat >"$HOME/test.wav"
echo '{"text":" 你好 ","extra":true}'
`), 0700); err != nil {
		t.Fatal(err)
	}
	owner := "u"
	h := production(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/dispatch/me" {
			w.Write([]byte(`{"id":"u"}`))
			return
		}
		w.Write([]byte(`[{"owner_id":"` + owner + `","daemon_id":"mini"}]`))
	}))
	for _, tc := range []struct {
		owner, token string
		size, status int
	}{
		{"other", "test", 32000, 403}, {"u", "", 32000, 404}, {"u", "test", 2000, 400}, {"u", "test", 32001, 400}, {"u", "test", 1920002, 400}, {"u", "test", 1920000, 200}, {"u", "test", 32000, 200}} {
		owner = tc.owner
		body, _ := json.Marshal(map[string][]byte{"pcm": make([]byte, tc.size)})
		r := httptest.NewRequest("POST", "http://fleet-integration/_fleet/dispatch/voice", bytes.NewReader(body))
		r.Header.Set("X-Fleet", "1")
		r.Header.Set("Origin", *apiOrigin)
		r.Header.Set("X-CSRF-Token", tc.token)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tc.status {
			t.Fatalf("%+v got %d", tc, w.Code)
		}
		if w.Code == 200 && w.Body.String() != "{\"text\":\"你好\"}\n" {
			t.Fatal(w.Body.String())
		}
	}
	b, err := os.ReadFile(filepath.Join(home, "test.wav"))
	if err != nil || len(b) != 32044 || string(b[:4]) != "RIFF" || binary.LittleEndian.Uint32(b[24:]) != 16000 || binary.LittleEndian.Uint32(b[40:]) != 32000 {
		t.Fatal("wrong WAV", err)
	}
}
