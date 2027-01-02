package layerfs

import (
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

func fleetLayerReserved(part string) bool {
	return strings.EqualFold(part, ".git") || strings.EqualFold(part, ".multica") || strings.EqualFold(part, ".agent_context")
}

// A separate process bounds a blocked network-volume permission prompt. Only
// touch a new file, and never set the daemon's cwd to the mounted volume.
func fleetLayerProbe(ctx context.Context, dir string) error {
	ctx, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/bin/sh", "-ec", `
 set -C
 umask 077
 printf 'ok\n' > "$1"
 trap 'rm -f "$1"' EXIT
 read -r value < "$1"
 test "$value" = ok
 trap - EXIT
 exec rm "$1"
 `, "probe", filepath.Join(dir, ".ef-probe."+rand.Text()))
	cmd.Env = []string{"PATH=/usr/bin:/bin"}
	return cmd.Run()
}

// Return true on failure only when it is safe to reuse the still-empty
// lease for an export. Never switch backends after handing a path to Codex.
func (m *fleetLayerWorkspace) mount(parent context.Context) (bool, error) {
	ctx, cancel := context.WithTimeout(parent, 25*time.Second)
	defer cancel()
	r, err := m.call(ctx, "workspace", "mount", m.project, m.branch, "--host", "--detail")
	if err != nil {
		switch r.Error {
		case "Unsupported", "PermissionDenied", "Unavailable", "Capacity":
			return true, err
		}
		return false, err
	}
	handle := "host:" + m.branch
	expected := filepath.Join(m.config.Root, "home", "sandbox", "host", "workspaces", m.branch)
	if r.Workspace != handle || r.Branch != m.branch || r.Commit == "" || r.Path != expected {
		return false, errors.New("unexpected workspace")
	}
	m.handle, m.head, m.path = handle, r.Commit, r.Path
	if fleetLayerProbe(ctx, r.Path) != nil {
		if !m.unmount() {
			return false, errors.New("probe cleanup failed")
		}
		m.handle, m.head, m.path = "", "", m.lease
		return true, fmt.Errorf("LayerFS 挂载读写失败，请检查网络卷权限，分支 %s", m.branch)
	}
	m.backend = "原生挂载"
	return false, nil
}

func (m *fleetLayerWorkspace) unmount() bool {
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	r, err := m.call(ctx, "workspace", "unmount", m.handle)
	return err == nil && (r.OK || (r.Outcome == "unmounted" && r.Detach == "detached"))
}

func (m *fleetLayerWorkspace) ready(status fleetLayerReply, expected string) bool {
	return status.State == "ready" && status.Activity == "idle" && !status.PendingMerge && !status.BranchMoved &&
		status.Drain == nil && status.Branch == m.branch && status.Commit == expected
}

// status flushes pending NFS writes but only shows the first 20 paths.
// Inspect all changed names without hashing or exporting the base tree.
func (m *fleetLayerWorkspace) checkOverlay(ctx context.Context) error {
	status, err := m.call(ctx, "workspace", "status", m.handle, "--detail")
	if err != nil || !m.ready(status, m.head) {
		return errors.New("挂载未同步或分支已前进")
	}
	args := []string{"workspace", "changes", m.handle, "--limit", "1000"}
	count := 0
	for {
		page, err := m.call(ctx, args...)
		if err != nil || page.Partial || page.Items == nil {
			return errors.New("无法确认全部变更")
		}
		for _, item := range page.Items {
			count++
			if count > 100000 || item.Path == "" {
				return errors.New("变更数量或路径异常")
			}
			for _, part := range strings.Split(item.Path, "/") {
				if fleetLayerReserved(part) {
					return errors.New("存在运行文件或 Git 元数据")
				}
			}
		}
		if page.Next == "" {
			m.changedPaths = count
			return nil
		}
		args = []string{"workspace", "changes", m.handle, "--cursor", page.Next}
	}
}

func (m *fleetLayerWorkspace) finishMount() (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	preserve := func(reason string) (string, error) {
		return "", fmt.Errorf("LayerFS %s，请检查 %s 和 run-%s", reason, m.handle, m.branch)
	}
	if err := m.checkOverlay(ctx); err != nil {
		return preserve(err.Error())
	}
	saved, err := m.call(ctx, "workspace", "commit", m.handle, "--expected", m.head, "-m", "EasyFleet "+m.branch)
	if err != nil || saved.Commit == "" {
		return preserve("挂载提交失败，请核对分支版本")
	}
	head, err := m.call(ctx, "branch", "get", m.project, m.branch)
	if err != nil || head.Commit != saved.Commit {
		return preserve("检查点与分支不一致")
	}
	// v2.0.2 unmount destroys the overlay even when dirty. Confirm the
	// committed state *after* shutdown and commit, while holding the lease.
	status, err := m.call(ctx, "workspace", "status", m.handle, "--detail")
	if err != nil || !m.ready(status, saved.Commit) || status.Partial || status.Changes == nil || len(status.Changes) != 0 {
		return preserve("检查点 " + saved.Commit + " 已保存，但无法确认挂载干净")
	}
	if !m.unmount() || os.Remove(m.lease) != nil {
		return preserve("检查点 " + saved.Commit + " 已保存，卸载或释放目录失败")
	}
	return saved.Commit, nil
}
