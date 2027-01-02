package main

import (
	"context"
	"crypto/rand"
	"embed"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"strings"
	"time"

	"github.com/nightgopher/easyfleet/internal/queue"
)

//go:embed ui/*
var assets embed.FS

// Console is a short-lived owner client. Neither the worker protocol nor
// manual recovery of uncertain jobs is exposed to the browser.
func consoleHandler(c *queue.Client, host, key string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")
		if r.Host != host {
			http.Error(w, "forbidden", 403)
			return
		}
		if r.Method == "GET" {
			file := r.URL.Path
			if file == "/" {
				file = "/index.html"
			}
			if file != "/index.html" && file != "/app.js" && file != "/app.css" {
				http.NotFound(w, r)
				return
			}
			http.ServeFileFS(w, r, assets, "ui"+file)
			return
		}
		action := strings.TrimPrefix(r.URL.Path, "/")
		if r.Method != "POST" || r.Header.Get("Origin") != "http://"+host || r.Header.Get("Authorization") != "Bearer "+key {
			http.Error(w, "forbidden", 403)
			return
		}
		switch action {
		case "tasks", "events", "submit", "routes", "cancel":
		default:
			http.NotFound(w, r)
			return
		}
		var body, result json.RawMessage
		if decode(http.MaxBytesReader(w, r.Body, 512<<10), &body) != nil {
			http.Error(w, "bad request", 400)
			return
		}
		if err := c.Call(r.Context(), action, body, &result); err != nil {
			http.Error(w, err.Error(), 502)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write(result)
	})
}

func console(ctx context.Context, c *queue.Client) error {
	var grants routes
	if err := c.Call(ctx, "routes", struct{}{}, &grants); err != nil {
		return err
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	host, key := listener.Addr().String(), rand.Text()
	srv := &http.Server{Handler: consoleHandler(c, host, key), ReadTimeout: 10 * time.Second, WriteTimeout: 15 * time.Second, IdleTimeout: 30 * time.Second}
	done := make(chan error, 1)
	go func() { done <- srv.Serve(listener) }()
	fmt.Printf("http://%s/#%s\n", host, key)
	select {
	case <-ctx.Done():
		srv.Close()
		<-done
		return nil
	case err := <-done:
		return err
	}
}
