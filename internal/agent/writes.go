package agent

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
)

// Pi and agy perform file edits inside the CLI process. Restrict the whole
// process tree to the branch and explicitly granted CLI state. The provider
// needs its model connection; this only restricts filesystem writes.
func fleetLimitWrites(cmd *exec.Cmd, state ...string) error {
	var bin string
	var args []string
	roots := append([]string{cmd.Dir}, state...)
	for i, path := range roots {
		real, err := filepath.EvalSymlinks(path)
		if err != nil || !filepath.IsAbs(real) || real == "/" {
			return errors.New("invalid writable path")
		}
		roots[i] = real
	}
	switch runtime.GOOS {
	case "darwin":
		bin = "/usr/bin/sandbox-exec"
		profile := `(version 1)(allow default)(deny file-write*)(allow file-write* (literal "/dev/null")`
		for i, root := range roots {
			name := fmt.Sprintf("EF_PATH_%d", i)
			args = append(args, "-D", name+"="+root)
			profile += ` (subpath (param "` + name + `"))`
		}
		args = append(args, "-p", profile+")")
	case "linux":
		bin = "/usr/bin/bwrap"
		args = []string{"--die-with-parent", "--unshare-pid", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"}
		for _, root := range roots {
			args = append(args, "--bind", root, root)
		}
		args = append(args, "--chdir", cmd.Dir, "--")
	default:
		return errors.New("unsupported workspace sandbox")
	}
	if info, err := os.Stat(bin); err != nil || !info.Mode().IsRegular() || info.Mode()&0111 == 0 {
		return errors.New("workspace write sandbox unavailable")
	}
	cmd.Args = append(append(append([]string{bin}, args...), cmd.Path), cmd.Args[1:]...)
	cmd.Path = bin
	return nil
}

// The CLIs need a writable profile for provider state and locks. Use only
// private, explicitly provisioned directories outside the branch and Store.
func fleetCheckWrites(cmd *exec.Cmd, expected, provider, home string, other ...string) error {
	if cmd.Dir != expected {
		return errors.New("agent directory differs from prepared workspace")
	}
	if home == "" || !filepath.IsAbs(home) || home == "/" || cmd.Dir == "" {
		return errors.New("missing dedicated provider home or branch")
	}
	profile := filepath.Join(home, ".pi", "agent")
	if provider == "antigravity" {
		profile = filepath.Join(home, ".gemini", "antigravity-cli")
	}
	if err := os.MkdirAll(profile, 0700); err != nil {
		return err
	}
	if real, err := filepath.EvalSymlinks(profile); err != nil || real != profile {
		return errors.New("invalid provider profile")
	}
	cmd.Env = append(cmd.Env, "HOME="+home, "TMPDIR="+profile)
	if provider == "pi" {
		cmd.Env = append(cmd.Env, "PI_CODING_AGENT_DIR="+profile)
	}
	return fleetLimitWrites(cmd, append(other, profile)...)
}
