package layerfs

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"maps"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

// Only a device administrator can bind a project to an existing local Store.
// Neither prompts nor resource metadata supply executable names or Store IDs.
type fleetLayerConfig struct {
	Mode     string `json:"mode"`
	Binary   string `json:"binary"`
	Root     string `json:"root"`
	Projects map[string]struct {
		Path          string            `json:"path"`
		Project       string            `json:"project"`
		ParallelHomes map[string]string `json:"parallelHomes,omitempty"`
	} `json:"projects"`
}

func fleetLayerConfigFromEnv() (fleetLayerConfig, error) {
	var c fleetLayerConfig
	name := os.Getenv("FLEET_LAYERFS_CONFIG")
	invalid := errors.New("LayerFS 未启用或配置无效，请检查设备端 FLEET_LAYERFS_CONFIG")
	if !filepath.IsAbs(name) {
		return c, invalid
	}
	data, err := os.ReadFile(name)
	if err != nil || json.Unmarshal(data, &c) != nil || !filepath.IsAbs(c.Binary) || !filepath.IsAbs(c.Root) || len(c.Projects) == 0 {
		return c, invalid
	}
	switch c.Mode {
	case "":
		c.Mode = "auto"
	case "auto", "mount", "export":
	default:
		return c, invalid
	}
	info, err := os.Stat(c.Binary)
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0111 == 0 {
		return c, invalid
	}
	root, err := filepath.EvalSymlinks(c.Root)
	if err != nil || root != c.Root || root == "/" {
		return c, invalid
	}
	return c, nil
}

const fleetLayerTagLimit = 64

var fleetLayerProject = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,62}/[a-z0-9][a-z0-9_-]{0,62}$`)

type fleetLayerWorkspace struct {
	config                      fleetLayerConfig
	project, branch, path, head string
	lease, handle, backend      string
	before                      map[string]fleetLayerEntry
	changedPaths                int
}

func fleetLayerBind(c fleetLayerConfig, projectID, source string, identity []string) (*fleetLayerWorkspace, error) {
	binding, ok := c.Projects[projectID]
	if !ok || binding.Path != source || !fleetLayerProject.MatchString(binding.Project) || fleetLayerOverlaps(c.Root, source) {
		return nil, errors.New("LayerFS 项目或目录未匹配设备授权")
	}
	id := sha256.Sum256([]byte(strings.Join(identity, "\x00")))
	branch := fmt.Sprintf("ef-%x", id[:16])
	return &fleetLayerWorkspace{config: c, project: binding.Project, branch: branch, path: filepath.Join(c.Root, "run-"+branch)}, nil
}

func fleetLayerOverlaps(a, b string) bool {
	return strings.HasPrefix(a+"/", b+"/") || strings.HasPrefix(b+"/", a+"/") || b == "/"
}

type fleetLayerReply struct {
	Error, Commit, Workspace, Path, Branch string
	Outcome, Detach, Activity, State       string
	Changes                                []struct{ Path string }
	PendingMerge                           bool `json:"pending_merge"`
	OK                                     bool
	Items                                  []struct{ Path string }
	Next                                   string `json:"next_cursor"`
	Partial                                bool
	BranchMoved                            bool `json:"branch_moved"`
	Drain                                  any
}

func (m *fleetLayerWorkspace) call(ctx context.Context, args ...string) (fleetLayerReply, error) {
	return m.run(ctx, nil, args...)
}

// v2.0.2 CLI. Avoid passing daemon credentials to the Store or logging CLI
// diagnostics, which can contain project paths and file contents.
func (m *fleetLayerWorkspace) run(ctx context.Context, input []byte, args ...string) (fleetLayerReply, error) {
	var reply fleetLayerReply
	cmd := exec.CommandContext(ctx, m.config.Binary, append(args, "--json")...)
	cmd.Dir = m.config.Root
	cmd.Stdin = bytes.NewReader(input)
	cmd.Env = []string{"HOME=" + os.Getenv("HOME"), "PATH=/usr/bin:/bin:/usr/sbin:/sbin", "LAYERFS_ROOT=" + m.config.Root, "LAYERFS_CALLER=easyfleet"}
	cmd.WaitDelay = 2 * time.Second
	data, err := cmd.Output()
	if ctx.Err() != nil {
		return reply, ctx.Err()
	}
	// LayerFS emits structured refusals (including Exists) on stderr.
	if exit, ok := err.(*exec.ExitError); ok {
		data = exit.Stderr
	}
	if json.Unmarshal(data, &reply) != nil || err != nil || reply.Error != "" {
		return reply, fmt.Errorf("LayerFS %s %s 失败，请在设备上检查分支 %s", args[0], args[1], m.branch)
	}
	return reply, nil
}

func (m *fleetLayerWorkspace) open(ctx context.Context) error {
	r, err := m.call(ctx, "branch", "fork", m.project, m.branch, "main")
	if err != nil && r.Error != "Exists" {
		return err
	}
	// One lease per branch. An interrupted run blocks re-entry until recovered.
	if err := os.Mkdir(m.path, 0700); err != nil {
		return fmt.Errorf("LayerFS 无法创建独立目录，请检查 run-%s 是否有未恢复任务", m.branch)
	}
	m.lease = m.path
	if m.config.Mode != "export" {
		fallback, err := m.mount(ctx)
		if err == nil {
			return nil
		}
		if !fallback {
			return fmt.Errorf("LayerFS 挂载状态未确认，请检查 host:%s 和 run-%s，已暂停重试", m.branch, m.branch)
		}
		if m.config.Mode == "mount" || ctx.Err() != nil {
			if os.Remove(m.lease) != nil {
				return fmt.Errorf("LayerFS 请检查 run-%s", m.branch)
			}
			return err
		}
		m.backend = "目录导出（挂载不可用）"
	} else {
		m.backend = "目录导出"
	}
	r, err = m.call(ctx, "project", "export", m.project, m.path, "--branch", m.branch, "--detail")
	if err != nil || r.Commit == "" {
		os.RemoveAll(m.path) // No agent has run yet.
		return fmt.Errorf("LayerFS 导出失败，分支 %s", m.branch)
	}
	m.head = r.Commit
	m.before, err = fleetLayerScan(m.path)
	if err != nil {
		os.RemoveAll(m.path)
		return fmt.Errorf("LayerFS 基线无法读取或包含不支持的文件，分支 %s", m.branch)
	}
	return nil
}

type fleetLayerEntry struct {
	Mode fs.FileMode
	Sum  [32]byte
	Size int64
}

// A local export keeps the task off kernel mounts. Don't follow links or
// collect sockets, devices, git internals or Multica runtime data.
func fleetLayerScan(dir string) (map[string]fleetLayerEntry, error) {
	base, err := os.Lstat(dir)
	if err != nil || !base.IsDir() {
		return nil, errors.New("invalid workspace root")
	}
	root, err := os.OpenRoot(dir)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	tree := map[string]fleetLayerEntry{}
	err = fs.WalkDir(root.FS(), ".", func(name string, d fs.DirEntry, err error) error {
		if err != nil || name == "." {
			return err
		}
		if !utf8.ValidString(name) || fleetLayerReserved(d.Name()) || len(tree) >= 100000 {
			return errors.New("unsupported path")
		}
		info, err := d.Info()
		if err != nil {
			return err
		}
		entry := fleetLayerEntry{Mode: info.Mode()}
		if !info.IsDir() {
			if !info.Mode().IsRegular() {
				return errors.New("unsupported entry")
			}
			f, err := root.Open(name)
			if err != nil {
				return err
			}
			defer f.Close()
			h := sha256.New()
			entry.Size, err = io.Copy(h, f)
			if err != nil {
				return err
			}
			copy(entry.Sum[:], h.Sum(nil))
		}
		tree[name] = entry
		return nil
	})
	return tree, err
}

func (m *fleetLayerWorkspace) changes(after map[string]fleetLayerEntry) ([]map[string]any, error) {
	var ops []map[string]any
	// Delete children first, then create parents before their children.
	old := slices.Sorted(maps.Keys(m.before))
	slices.Reverse(old)
	for _, name := range old {
		if cur, ok := after[name]; !ok || cur.Mode.Type() != m.before[name].Mode.Type() {
			ops = append(ops, map[string]any{"op": "rm", "path": "/" + name})
		}
	}
	root, err := os.OpenRoot(m.path)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	budget := int64(32 << 20)
	for _, name := range slices.Sorted(maps.Keys(after)) {
		entry := after[name]
		prev, ok := m.before[name]
		if ok && entry == prev {
			continue
		}
		mode := fmt.Sprintf("%04o", entry.Mode.Perm())
		if entry.Mode.IsDir() {
			if !ok || !prev.Mode.IsDir() {
				ops = append(ops, map[string]any{"op": "mkdir", "path": "/" + name})
			}
			ops = append(ops, map[string]any{"op": "chmod", "path": "/" + name, "mode": mode})
			continue
		}
		budget -= entry.Size
		if budget < 0 {
			return nil, errors.New("changed files exceed 32 MiB")
		}
		data, err := fs.ReadFile(root.FS(), name)
		if err != nil || sha256.Sum256(data) != entry.Sum {
			return nil, errors.New("file changed while saving")
		}
		ops = append(ops, map[string]any{"op": "write", "path": "/" + name, "content": map[string]any{"base64": data}, "mode": mode})
	}
	return ops, nil
}

// Run after process shutdown and sidecar cleanup even on cancellation.
// Preserve the working copy unless the exact tree has round-tripped.
func (m *fleetLayerWorkspace) finish(clean bool) (string, error) {
	preserved := func(stage string) error {
		return fmt.Errorf("LayerFS %s，请检查 run-%s 和分支检查点", stage, m.branch)
	}
	if !clean {
		if m.handle != "" {
			return "", fmt.Errorf("LayerFS 未确认进程和运行文件清理，请检查 %s 和 run-%s", m.handle, m.branch)
		}
		return "", preserved("未确认进程和运行文件清理")
	}
	if m.handle != "" {
		return m.finishMount()
	}
	after, err := fleetLayerScan(m.path)
	if err != nil {
		return "", preserved("目录包含不支持的文件或无法读取")
	}
	ops, err := m.changes(after)
	if err != nil {
		return "", preserved("生成变更失败，请检查文件大小及并发写入")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	id := m.head
	if len(ops) > 0 {
		names := make(map[string]struct{}, len(ops))
		for _, op := range ops {
			names[op["path"].(string)] = struct{}{}
		}
		m.changedPaths = len(names)
		data, err := json.Marshal(ops)
		if err != nil {
			return "", preserved("无法编码变更")
		}
		r, err := m.run(ctx, data, "file", "apply", m.project, m.branch, "--expected", m.head, "-m", "EasyFleet "+m.branch)
		if err != nil || r.Commit == "" {
			return "", preserved("写入失败，请核对分支版本")
		}
		id = r.Commit
		check, err := os.MkdirTemp(m.config.Root, "verify-")
		if err != nil {
			return "", preserved("无法创建校验目录")
		}
		defer os.RemoveAll(check)
		if _, err = m.call(ctx, "project", "export", m.project, check, "--branch", m.branch, "--at", id); err != nil {
			return "", preserved("无法导出检查点")
		}
		actual, err := fleetLayerScan(check)
		if err != nil || !maps.Equal(after, actual) {
			return "", preserved("检查点与工作目录不一致")
		}
	}
	current, err := fleetLayerScan(m.path)
	if err != nil || !maps.Equal(after, current) || os.RemoveAll(m.path) != nil {
		return "", preserved("工作目录已变化或清理失败")
	}
	return id, nil
}
