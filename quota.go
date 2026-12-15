package main

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"time"
)

type quotaWindow struct {
	Label     string
	Remaining float64
	Reset     *time.Time
}
type quotaCard struct {
	Provider string
	ReadAt   *time.Time
	Windows  []quotaWindow
}

// Never forward raw provider names, account identifiers, or upstream errors.
func summarizeQuota(data []byte) ([]quotaCard, error) {
	var rows []struct {
		Provider string
		ReadAt   *time.Time
		Windows  []struct {
			Name      string
			Remaining *float64
			ResetsAt  *time.Time
		}
	}
	if err := json.Unmarshal(data, &rows); err != nil {
		return nil, err
	}
	names := map[string]string{"codex": "Codex", "chatgpt": "Codex", "zai": "智谱 Z.ai", "ea-free": "EA Free", "claude": "Claude", "gemini": "Gemini", "copilot": "Copilot", "antigravity": "Antigravity"}
	labels := map[string]string{"5 hours": "5 小时", "5h": "5 小时", "MCP · Month": "MCP 月度", "Week": "每周", "7 days": "7 天", "Month": "每月", "Day": "每天", "Weekly": "每周", "Monthly": "每月"}
	cards := []quotaCard{}
	for _, row := range rows {
		n := names[row.Provider]
		if n == "" {
			n = "其他供应商"
		}
		card := quotaCard{n, row.ReadAt, []quotaWindow{}}
		for _, w := range row.Windows {
			if w.Remaining == nil || *w.Remaining < 0 || *w.Remaining > 100 {
				continue
			}
			label := labels[w.Name]
			if label == "" {
				label = "用量周期"
			}
			card.Windows = append(card.Windows, quotaWindow{label, *w.Remaining, w.ResetsAt})
		}
		cards = append(cards, card)
	}
	return cards, nil
}

var quotaCache struct {
	sync.Mutex
	next  time.Time
	cards []quotaCard
	stale bool
}

func quota(w http.ResponseWriter, r *http.Request) {
	home := os.Getenv("FLEET_MAGPIE_HOME")
	if !filepath.IsAbs(home) {
		http.NotFound(w, r)
		return
	}
	c := &quotaCache
	c.Lock()
	defer c.Unlock()
	if time.Now().After(c.next) {
		ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, filepath.Join(home, "bin/magpie"), "quota", "--json")
		cmd.Dir = home
		cmd.Env = []string{"HOME=" + home, "PATH=/usr/local/bin:/usr/bin:/bin"}
		raw, err := cmd.Output()
		cards, parseErr := summarizeQuota(raw)
		c.stale = err != nil || parseErr != nil
		if !c.stale {
			c.cards = cards
		}
		c.next = time.Now().Add(time.Minute)
	}
	if c.cards == nil {
		http.Error(w, "quota unavailable", 503)
		return
	}
	respond(w, map[string]any{"cards": c.cards, "stale": c.stale})
}
