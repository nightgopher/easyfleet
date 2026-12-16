#!/bin/bash
# Publish only the reviewed fields. Never copy the source vault.
set -euo pipefail
doc=${1:?Quiet Markdown file required}
daemon=${2:?Multica daemon ID required}
target=${3:?SSH host required}
python3 - "$doc" "$daemon" <<'PY' | ssh "$target" 'set -eu; cd ~/easyfleet/workbench; umask 077; tmp=$(mktemp .infra.XXXXXXXX); trap "rm -f $tmp" EXIT; cat >"$tmp"; test -s "$tmp"; mv "$tmp" infrastructure.json'
import ipaddress,json,re,sys
from pathlib import Path
def require(ok):
    if not ok: raise SystemExit("Invalid service inventory")
lines=Path(sys.argv[1]).read_text().splitlines()
def field(key):
    prefix="- "+key+" = "
    found=[line[len(prefix):].strip() for line in lines if line.startswith(prefix)]
    require(len(found)==1)
    return found[0]
def endpoint(key,path):
    value=field(key)
    m=re.fullmatch(r"http://([0-9.]+):([0-9]+)"+path,value)
    require(m and 0<int(m[2])<=65535)
    ip=ipaddress.ip_address(m[1])
    require(any(ip in ipaddress.ip_network(x) for x in ["127.0.0.0/8","100.64.0.0/10","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"]))
    return value
name=field("基础设施主机")
services=[s.strip() for s in field("承载服务").split(",")]
require(re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,31}",name) and re.fullmatch("[a-f0-9-]{36}",sys.argv[2]))
require(len(services)==len(set(services)) and set(services)<={"Magpie","Multica","EasyFleet","Bield"})
extra={}
for key, label, expected in [('gateway','模型 API','https://magpie.hwj123hwj.asia/v1'), ('boundGateway','绑定设备模型 API','https://magpie.hwj123hwj.asia:17443/v1')]:
    if any(line.startswith('- '+label+' = ') for line in lines):
        require(field(label)==expected)
        extra[key]=expected
print(json.dumps(dict(**extra,name=name,daemon=sys.argv[2],services=services,models=endpoint("模型列表入口","/v1/models"),scheduler=endpoint("调度入口",""))))
PY
