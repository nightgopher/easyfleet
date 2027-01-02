// Package layerfs owns local workspace leases and verified checkpoints.
package layerfs

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"regexp"
)

// Device is a snapshot of the administrator's project allowlist.
type Device struct{ config fleetLayerConfig }

func Load() (*Device, error) {
	c, err := fleetLayerConfigFromEnv()
	if err != nil {
		return nil, err
	}
	return &Device{c}, nil
}

var identifier = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$`)

// Plan does not touch the Store. A local session cannot choose a branch,
// attach to a Multica session, or supply an executable or working directory.
func (d *Device) Plan(project, session, home, provider string) (*Workspace, error) {
	b, ok := d.config.Projects[project]
	if !ok || !identifier.MatchString(project) || !identifier.MatchString(session) {
		return nil, errors.New("unknown project or invalid session")
	}
	path, err := filepath.EvalSymlinks(b.Path)
	if err != nil || !filepath.IsAbs(path) || path != b.Path {
		return nil, errors.New("invalid project binding")
	}
	info, err := os.Stat(path)
	if err != nil || !info.IsDir() || !filepath.IsAbs(home) || fleetLayerOverlaps(path, home) || fleetLayerOverlaps(d.config.Root, home) {
		return nil, errors.New("project, Store and agent home must be separate directories")
	}
	identity := []string{"easyfleet-agent-v1", d.config.Root, b.Project, project, path, home, session}
	// Preserve the original Codex branch names across upgrades.
	if provider != "codex" {
		identity = append(identity, provider)
	}
	m, err := fleetLayerBind(d.config, project, path, identity)
	if err != nil {
		return nil, err
	}
	return &Workspace{m: m}, nil
}

// Workspace is single-use. Only Finish can release a successfully opened lease.
type Workspace struct {
	m            *fleetLayerWorkspace
	used, active bool
}

func (w *Workspace) Branch() string    { return w.m.branch }
func (w *Workspace) Backend() string   { return w.m.backend }
func (w *Workspace) ChangedPaths() int { return w.m.changedPaths }
func (w *Workspace) Open(ctx context.Context) (string, error) {
	if w.used {
		return "", errors.New("workspace already used")
	}
	w.used = true
	if err := w.m.open(ctx); err != nil {
		return "", err
	}
	w.active = true
	return w.m.path, nil
}
func (w *Workspace) Finish(stopped bool) (string, error) {
	if !w.active {
		return "", errors.New("no active workspace")
	}
	w.active = false
	return w.m.finish(stopped)
}
