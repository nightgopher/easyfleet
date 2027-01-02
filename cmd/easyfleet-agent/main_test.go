package main

import (
	"strings"
	"testing"
)

func TestReadJobs(t *testing.T) {
	const tasks = `[{"session":"a","prompt":"继续"}]`
	got, err := readJobs(strings.NewReader(tasks))
	if err != nil || len(got) != 1 || got[0].Session != "a" || got[0].Prompt != "继续" {
		t.Fatal(got, err)
	}
	for _, data := range []string{tasks + tasks, tasks + "!", `[{"cwd":"/tmp"}]`, strings.Repeat(" ", 1<<20) + tasks, "[\"\xff\"]"} {
		if _, err := readJobs(strings.NewReader(data)); err == nil {
			t.Error("accepted malformed or oversized input")
		}
	}
}
