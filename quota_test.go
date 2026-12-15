package main

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestQuotaPrivacy(t *testing.T) {
	cards, e := summarizeQuota([]byte(`[{"provider":"codex","name":"private","windows":[{"name":"5 hours","remaining":0},{"name":"private","remaining":56},{"remaining":-1},{}]},{"provider":"private","error":"private"}]`))
	data, _ := json.Marshal(cards)
	if e != nil || strings.Contains(string(data), "private") || len(cards) != 2 || len(cards[0].Windows) != 2 || cards[0].Windows[0].Remaining != 0 || len(cards[1].Windows) != 0 {
		t.Fatal(string(data), e)
	}
}
