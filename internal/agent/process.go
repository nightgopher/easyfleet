package agent

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"os/exec"
	"time"
)

func (r Runner) environment() []string {
	return []string{"PATH=" + os.Getenv("PATH"), "HOME=" + r.Home, "LANG=en_US.UTF-8", "NO_PROXY=127.0.0.1,localhost,::1"}
}

// Use a fresh process per turn. Do not forward the controller's tokens,
// proxy credentials, shell hooks or runtime configuration to the child.
func (r Runner) execute(ctx context.Context, dir, branch, prior, prompt string, emit func(Event)) (thread string, stopped bool, err error) {
	if ctx.Err() != nil {
		return "", true, ctx.Err()
	}
	var cmd *exec.Cmd
	var in io.WriteCloser
	if r.Provider == "pi" || r.Provider == "antigravity" {
		cmd, err = r.streamCommand(dir, branch, prior, prompt)
		if err != nil {
			return "", true, err
		}
	} else {
		cmd = exec.Command(r.Codex, "app-server", "--stdio")
		cmd.Dir = dir
		cmd.Env = append(r.environment(), "CODEX_HOME="+r.Home)
		if r.Orca != nil {
			cmd.Env = append(cmd.Env, "CODEX_HOME="+r.Home+"/.codex")
		}
		in, err = cmd.StdinPipe()
		if err != nil {
			return "", true, err
		}
		defer in.Close()
	}
	isolateProcess(cmd)
	out, err := cmd.StdoutPipe()
	if err != nil {
		return "", true, err
	}
	defer out.Close()
	if err = cmd.Start(); err != nil {
		return "", true, errors.New("failed to start agent")
	}
	scanner := bufio.NewScanner(out)
	scanner.Buffer(make([]byte, 64<<10), 16<<20)
	confirmed := true
	stopping := make(chan struct{})
	stop := context.AfterFunc(ctx, func() {
		defer close(stopping)
		if r.Orca != nil {
			confirmed = stopTree(cmd)
		}
		out.Close()
		if in != nil {
			in.Close()
		}
	})
	if in == nil {
		thread, err = r.readStream(scanner, dir, prior, emit)
	} else {
		s := server{input: json.NewEncoder(in), output: scanner, emit: emit}
		err = s.run(dir, prior, prompt, r.Model)
		thread = s.thread
		in.Close()
	}
	if !stop() {
		<-stopping
	}
	if ctx.Err() != nil {
		err = ctx.Err()
	}
	out.Close()
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	select {
	case waitErr := <-done:
		if waitErr != nil && err == nil {
			err = errors.New("agent exited abnormally")
		}
	case <-time.After(3 * time.Second):
		killGroup(cmd)
		<-done
		if err == nil {
			err = errors.New("agent shutdown timed out")
		}
	}
	if !groupGone(cmd) {
		killGroup(cmd)
		for i := 0; i < 40 && !groupGone(cmd); i++ {
			time.Sleep(50 * time.Millisecond)
		}
	}
	return thread, confirmed && groupGone(cmd), err
}
