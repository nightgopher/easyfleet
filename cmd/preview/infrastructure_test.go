package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestInventory(t *testing.T) {
	file := filepath.Join(t.TempDir(), "facts.json")
	hosts := map[string]routeHost{"a": {OS: "linux"}, "b": {OS: "linux", Bound: true}}
	good := `{"daemon":"a","name":"Main","services":["Magpie","Multica"],"models":"http://100.64.0.1:13425/v1/models","scheduler":"http://127.0.0.1:17880"}`
	for _, row := range [][2]string{{"", ""}, {"Main", "Main\u005cnprompt"}, {`"a"`, `"b"`}, {`"a"`, `"x"`}, {"Magpie", "unknown"}, {"100.64.0.1", "8.8.8.8"}, {"127.0.0.1", "user@127.0.0.1"}, {"17880", "17880?key=1"}} {
		if err := os.WriteFile(file, []byte(strings.Replace(good, row[0], row[1], 1)), 0600); err != nil {
			t.Fatal(err)
		}
		if (readInfrastructure(file, hosts) != nil) != (row[0] == "") {
			t.Fatal(row)
		}
	}
}

func TestGatewayScope(t *testing.T) {
	file := filepath.Join(t.TempDir(), "facts.json")
	hosts := map[string]routeHost{"a": {OS: "linux"}}
	const raw = `{"daemon":"a","name":"Mini","services":["Magpie"],"models":"http://127.0.0.1:13425/v1/models","scheduler":"http://127.0.0.1:17880","gateway":"https://magpie.hwj123hwj.asia/v1","boundGateway":"https://magpie.hwj123hwj.asia:17443/v1"}`
	for _, ok := range []bool{true, false} {
		input := raw
		if !ok {
			input = strings.ReplaceAll(raw, "magpie.", "other.")
		}
		if err := os.WriteFile(file, []byte(input), 0600); err != nil {
			t.Fatal(err)
		}
		i := readInfrastructure(file, hosts)
		if i == nil || (i.Gateway != "") != ok || (i.BoundGateway != "") != ok {
			t.Fatal(i)
		}
	}
}
