// Package queue connects a device to its dedicated EasyFleet queue socket.
package queue

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"time"

	"github.com/nightgopher/easyfleet/internal/agent"
)

type Submission struct {
	ID       string `json:"id"`
	Project  string `json:"project"`
	Provider string `json:"provider"`
	agent.Job
}

type Task struct {
	Submission
	Device     string `json:"device"`
	Status     string `json:"status"`
	Created    int64  `json:"created"`
	Updated    int64  `json:"updated"`
	Branch     string `json:"branch,omitempty"`
	Checkpoint string `json:"checkpoint,omitempty"`
}

type Entry struct {
	Cursor int64 `json:"cursor"`
	agent.Event
}

type Device struct {
	Slots    int                 `json:"slots"`
	Projects map[string][]string `json:"projects"`
}

type Claim struct {
	Project  string `json:"project"`
	Provider string `json:"provider"`
	Lease    string `json:"lease"`
}

type Report struct {
	ID     string       `json:"id"`
	Lease  string       `json:"lease"`
	Number int64        `json:"number"`
	Event  *agent.Event `json:"event,omitempty"`
}

type Receipt struct {
	Cancel bool `json:"cancel"`
}

type Query struct {
	ID    string `json:"id"`
	After int64  `json:"after,omitempty"`
}

type Client struct{ http *http.Client }

func NewClient(socket string) *Client {
	tr := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}}
	return &Client{&http.Client{Transport: tr, Timeout: 5 * time.Second}}
}

var ErrRejected = errors.New("queue rejected request")

func (c *Client) Call(ctx context.Context, path string, body, result any) error {
	b, err := json.Marshal(body)
	if err != nil {
		return err
	}
	req, err := http.NewRequestWithContext(ctx, "POST", "http://easyfleet/"+path, bytes.NewReader(b))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		if resp.StatusCode < 500 {
			return fmt.Errorf("%w (%d)", ErrRejected, resp.StatusCode)
		}
		return fmt.Errorf("queue unavailable (%d)", resp.StatusCode)
	}
	return json.NewDecoder(resp.Body).Decode(result)
}
