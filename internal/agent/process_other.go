//go:build !darwin && !linux

package agent

import "os/exec"

// Runner rejects these platforms before opening a workspace.
func isolateProcess(cmd *exec.Cmd) {}
func killGroup(cmd *exec.Cmd)      { _ = cmd.Process.Kill() }
func groupGone(cmd *exec.Cmd) bool { return false }
func stopTree(cmd *exec.Cmd) bool  { killGroup(cmd); return false }
