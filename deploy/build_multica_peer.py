"""Build a device-specific Multica daemon without changing the upstream checkout."""
import ipaddress
import re
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if len(sys.argv) != 5:
    raise SystemExit("Usage: build_multica_peer.py SERVER_DIR OUTPUT HOSTNAME PRIVATE_IP")
host = sys.argv[3].lower()
address = ipaddress.ip_address(sys.argv[4])
if (not re.fullmatch(r"[a-z0-9.-]+", host)
        or address not in ipaddress.ip_network("100.64.0.0/10")):
    raise SystemExit("Expected DNS name and private peer address")
server = Path(sys.argv[1]).resolve()
output = Path(sys.argv[2]).resolve()
source = server / 'internal/daemon'
revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=server, text=True).strip()
if revision != 'ad2c3d2f2bed6d0e07b7bb53973fab090d00680e':
    raise SystemExit('Recheck the overlay against this Multica revision before deploying')

# Only the dedicated Mini HTTPS endpoint gets a private route. The TLS hostname
# and certificate verification are unchanged. No DNS changes for Git, Codex or macOS.
dial = '''
package daemon

import (
    "context"
    "net"
    "time"
)

func fleetPeer(addr string) string {
    if addr == "@HOST@:17443" {
        return "@ADDRESS@:17443"
    }
    return addr
}

func fleetDial(next func(context.Context,string,string)(net.Conn,error)) func(context.Context,string,string)(net.Conn,error) {
    if next == nil {
        next = (&net.Dialer{Timeout:30*time.Second,KeepAlive:30*time.Second}).DialContext
    }
    return func(ctx context.Context, network, addr string)(net.Conn,error){
        return next(ctx, network, fleetPeer(addr))
    }
}
'''
test = '''
package daemon

import "testing"

func TestFleetPeerRoute(t *testing.T) {
    for in, want := range map[string]string{
        "@HOST@:17443":"@ADDRESS@:17443",
        "@HOST@:443":"@HOST@:443",
        "example.org:17443":"example.org:17443",
        "127.0.0.1:7890":"127.0.0.1:7890",
    } {
        if got:=fleetPeer(in); got!=want { t.Fatalf("%s became %s",in,got) }
    }
    if newAPITransport()==nil { t.Fatal("missing HTTP transport") }
}
'''
with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    replacements = {}
    def overlay(name, body):
        dst = directory / name
        dst.write_text(body.replace('@HOST@', host).replace('@ADDRESS@', str(address)))
        subprocess.run(['gofmt','-w',dst],check=True)
        replacements[str(source/name)] = str(dst)
    overlay('fleet_peer.go', dial)
    overlay('fleet_peer_test.go', test)
    for name, token, code in [
        ('client.go','httptransport.ApplyRootCAs(t)', 't.DialContext = fleetDial(t.DialContext)'),
        ('wakeup.go','dialer := websocket.Dialer{','NetDialContext: fleetDial(nil),'),
    ]:
        body = (source/name).read_text()
        if body.count(token) != 1:
            raise SystemExit('Unexpected upstream code in '+name)
        overlay(name,body.replace(token,token+'\n'+code))
    manifest = directory / 'overlay.json'
    manifest.write_text(json.dumps({'Replace':replacements}))
    def run(*args):
        subprocess.run(args,cwd=server,check=True)
    run('go','test','-overlay',manifest,'-run','TestFleetPeerRoute|Test.*Wakeup|Test.*APITransport','./internal/daemon')
    flags = '-s -w -X main.version=0.15.1 -X main.commit='+revision[:9]+'-fleet -X main.buildCommit='+revision
    run('go','build','-overlay',manifest,'-trimpath','-ldflags',flags,'-o',output,'./cmd/multica')
