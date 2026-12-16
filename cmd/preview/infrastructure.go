package main

import (
	"encoding/json"
	"net/netip"
	"net/url"
	"os"
	"regexp"
)

// Only the published subset of Quiet is installed, outside web/.
type infrastructure struct {
	Gateway      string   `json:"gateway,omitempty"`
	BoundGateway string   `json:"boundGateway,omitempty"`
	Daemon       string   `json:"daemon"`
	Name         string   `json:"name"`
	Services     []string `json:"services"`
	Models       string   `json:"models"`
	Scheduler    string   `json:"scheduler"`
}

var hostAlias = regexp.MustCompile("^[a-zA-Z][a-zA-Z0-9_-]{0,31}$")

func localEndpoint(raw, path string) bool {
	u, err := url.Parse(raw)
	if err != nil || u.User != nil || u.Scheme != "http" || u.Path != path || u.Port() == "" || raw != "http://"+u.Host+path {
		return false
	}
	ip, err := netip.ParseAddr(u.Hostname())
	return err == nil && (ip.IsLoopback() || ip.IsPrivate() || netip.MustParsePrefix("100.64.0.0/10").Contains(ip))
}
func readInfrastructure(file string, hosts map[string]routeHost) *infrastructure {
	data, err := os.ReadFile(file)
	var i infrastructure
	if err != nil || len(data) > 2048 || json.Unmarshal(data, &i) != nil || !hostAlias.MatchString(i.Name) {
		return nil
	}
	h, ok := hosts[i.Daemon]
	if !ok || h.Bound || h.OS != "linux" || len(i.Services) == 0 {
		return nil
	}
	seen := map[string]bool{}
	for _, s := range i.Services {
		switch s {
		case "Magpie", "Multica", "EasyFleet", "Bield":
		default:
			return nil
		}
		if seen[s] {
			return nil
		}
		seen[s] = true
	}
	if !localEndpoint(i.Models, "/v1/models") || !localEndpoint(i.Scheduler, "") {
		return nil
	}
	// Never let free-form inventory text select where agents send credentials.
	if i.Gateway != "https://magpie.hwj123hwj.asia/v1" {
		i.Gateway = ""
	}
	if i.BoundGateway != "https://magpie.hwj123hwj.asia:17443/v1" {
		i.BoundGateway = ""
	}
	return &i
}
