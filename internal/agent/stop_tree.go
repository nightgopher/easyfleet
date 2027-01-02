//go:build darwin || linux

package agent

import (
	"context"
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"time"
)

// Some tools launch a new session (and therefore a different process group)
// for every shell. Freeze parents before walking children. The root has not
// yet been Wait'ed, so its PID cannot have been recycled.
func stopTree(cmd *exec.Cmd) bool {
	root := cmd.Process.Pid
	frozen := map[int]bool{root: true}
	defer func() {
		for pid := range frozen {
			_ = syscall.Kill(pid, syscall.SIGKILL)
		}
	}()
	if err := syscall.Kill(root, syscall.SIGSTOP); err != nil {
		return false
	}
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer cancel()
	for ctx.Err() == nil {
		raw, err := exec.CommandContext(ctx, "/bin/ps", "-A", "-o", "pid=,ppid=,stat=").Output()
		if err != nil {
			return false
		}
		settled := true
		for _, line := range strings.Split(string(raw), "\n") {
			f := strings.Fields(line)
			if len(f) != 3 {
				continue
			}
			pid, e := strconv.Atoi(f[0])
			if e != nil || pid <= 1 || f[2][0] == 'Z' {
				continue
			}
			if frozen[pid] {
				if f[2][0] != 'T' && f[2][0] != 't' {
					settled = false
				}
				continue
			}
			ppid, e := strconv.Atoi(f[1])
			if e != nil || !frozen[ppid] {
				continue
			}
			settled = false
			if err = syscall.Kill(pid, syscall.SIGSTOP); err == nil {
				frozen[pid] = true
			} else if err != syscall.ESRCH {
				return false
			}
		}
		if settled {
			for pid := range frozen {
				if e := syscall.Kill(pid, syscall.SIGKILL); e != nil && e != syscall.ESRCH {
					return false
				}
				delete(frozen, pid)
			}
			return true
		}
		time.Sleep(15 * time.Millisecond)
	}
	return false
}
