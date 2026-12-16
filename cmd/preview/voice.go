package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const pcmRate = 16000 * 2

var voiceSlots = make(chan struct{}, 2)

// Only accept raw mono signed 16-bit samples. The browser cannot select a
// model, pass an arbitrary file or supply flags to the gateway client.
func voice(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	w.Header().Set("Cache-Control", "no-store")
	if requireOwner(w, r, mc) == "" {
		return
	}
	select {
	case voiceSlots <- struct{}{}:
		defer func() { <-voiceSlots }()
	default:
		w.WriteHeader(429)
		return
	}
	var in struct{ PCM []byte }
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 2600000))
	if err != nil {
		w.WriteHeader(413)
		return
	}
	if json.Unmarshal(data, &in) != nil || len(in.PCM) < pcmRate/3 || len(in.PCM) > 60*pcmRate || len(in.PCM)%2 != 0 {
		w.WriteHeader(400)
		return
	}
	home, err := os.UserHomeDir()
	if err != nil {
		w.WriteHeader(503)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 38*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, filepath.Join(home, ".local/bin/fleet-magpie"), "audio/transcriptions")
	cmd.Env = []string{"HOME=" + home, "MAGPIE_ASR=ea-free/FunAudioLLM/SenseVoiceSmall"}
	cmd.Stdin = io.MultiReader(bytes.NewReader(wavHeader(len(in.PCM))), bytes.NewReader(in.PCM))
	out, err := cmd.Output()
	var result struct {
		Text string `json:"text"`
	}
	if err != nil || json.Unmarshal(out, &result) != nil {
		w.WriteHeader(502)
		return
	}
	result.Text = strings.TrimSpace(result.Text)
	if result.Text == "" {
		w.WriteHeader(422)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(result)
}

func wavHeader(size int) []byte {
	b := make([]byte, 44)
	copy(b, "RIFF")
	copy(b[8:], "WAVEfmt ")
	copy(b[36:], "data")
	for offset, value := range map[int]int{4: 36 + size, 16: 16, 20: 1 | 1<<16, 24: 16000, 28: pcmRate, 32: 2 | 16<<16, 40: size} {
		binary.LittleEndian.PutUint32(b[offset:], uint32(value))
	}
	return b
}
