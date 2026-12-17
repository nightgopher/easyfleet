#!/usr/bin/env python3
"""Run on a trusted administrator's machine. No keys are embedded or saved here."""
import argparse
import json
import re
import shlex
import subprocess
import sys

CONTROL = 'seoul-tunnel'
TAG = 'tag:easyfleet-monitor'
SSH = ['ssh', '-T', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes', '-oConnectTimeout=12',
       '-oForwardAgent=no', '-oClearAllForwardings=yes']
AGENT = r'''
import json, os, time, urllib.request

def counters():
    with open('/proc/stat') as f:
        fields=list(map(int,f.readline().split()[1:9]))
    return sum(fields),fields[3]+fields[4]

a,b=counters()
time.sleep(1)
c,d=counters()
with open('/proc/meminfo') as f:
    mem={line.split(':')[0]:int(line.split()[1])*1024 for line in f}
v=os.statvfs('/')
with open('/proc/uptime') as f:
    uptime=int(float(f.read().split()[0]))
sample=dict(CPU=round(100*(1-(d-b)/max(1,c-a)),2),Load=list(os.getloadavg()),Uptime=uptime,
            Memory=dict(Total=mem['MemTotal'],Used=mem['MemTotal']-mem['MemAvailable']),
            Disk=dict(Total=v.f_blocks*v.f_frsize,Used=(v.f_blocks-v.f_bfree)*v.f_frsize))
class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None
request=urllib.request.Request('http://100.64.0.1:14701/metrics',data=json.dumps(sample).encode(),
                               headers={'Content-Type':'application/json'})
try:
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),Direct()).open(request,timeout=8) as response:
        if response.status!=204:
            raise SystemExit('Unexpected metrics response')
except urllib.error.HTTPError as e:
    if e.code!=429:
        raise
'''
PREFLIGHT = r'''
set -eu
test "$(id -u)" = 0 || { echo "需要目标机 root SSH 或免交互 sudo" >&2; exit 1; }
. /etc/os-release
case "$ID:$VERSION_CODENAME" in ubuntu:jammy|ubuntu:noble|debian:bookworm|debian:trixie) ;; *) echo "暂不支持该系统" >&2; exit 1;; esac
test -c /dev/net/tun && test -d /run/systemd/system || exit 1
for x in python3 curl gpg apt-get; do command -v "$x" >/dev/null || exit 1; done
curl -fsS --max-time 12 https://hs.hwj123hwj.asia/health >/dev/null
base=/var/lib/easyfleet-linux
if test -f "$base/name"; then
    test "$(cat "$base/name")" = "$1" || exit 1
    echo resume
else
    for file in "$base" /var/lib/tailscale /etc/systemd/system/easyfleet-monitor.{service,timer} /etc/apt/sources.list.d/easyfleet-tailscale.list /usr/share/keyrings/easyfleet-tailscale.gpg; do
        if test -e "$file" || test -L "$file"; then echo "已有 $file，停止以免覆盖" >&2; exit 1; fi
    done
    if command -v tailscale >/dev/null; then echo "已有 Tailscale，保留原私网" >&2; exit 1; fi
    echo new
fi
'''
INSTALL = r'''
set -eu
. /etc/os-release
base=/var/lib/easyfleet-linux
if ! test -f "$base/name"; then
    mkdir -m 755 "$base"
    echo "$1" > "$base/name"
fi
test "$(cat "$base/name")" = "$1"
if ! command -v tailscale >/dev/null; then
    key=/usr/share/keyrings/easyfleet-tailscale.gpg
    src=/etc/apt/sources.list.d/easyfleet-tailscale.list
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    curl -fsS --max-time 30 "https://pkgs.tailscale.com/stable/$ID/$VERSION_CODENAME.noarmor.gpg" -o "$tmp/key"
    test "$(gpg --batch --show-keys --with-colons "$tmp/key" | awk -F: '/^pub:/{p=1} /^fpr:/ && p{print $10;p=0}')" = 2596A99EAAB33821893C0A79458CA832957F5868
    install -m644 "$tmp/key" "$key"
    echo "deb [signed-by=$key] https://pkgs.tailscale.com/stable/$ID $VERSION_CODENAME main" > "$src"
    opts=(-o Dir::Etc::sourcelist="$src" -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0 -o Acquire::Retries=2)
    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
    apt-get "${opts[@]}" update >&2
    apt-get "${opts[@]}" --no-install-recommends --no-remove -y install tailscale=1.104.5 >&2
fi
systemctl enable --now tailscaled >&2
tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["BackendState"])'
'''
JOIN = r'''
set -eu
test "$(cat /var/lib/easyfleet-linux/name)" = "$1"
tailscale up --login-server=https://hs.hwj123hwj.asia --auth-key=file:/dev/stdin --hostname="$1" --accept-dns=false --accept-routes=false --shields-up --netfilter-mode=off --timeout=50s
'''
SERVICE = r'''
set -eu
base=/var/lib/easyfleet-linux
test "$(cat "$base/name")" = "$1"
curl -fsS --max-time 12 https://hs.hwj123hwj.asia/health >/dev/null
tailscale debug prefs | python3 -c 'import json,sys;p=json.load(sys.stdin);sys.exit(0 if p.get("ControlURL","").rstrip("/")=="https://hs.hwj123hwj.asia" and p["ShieldsUp"] and not p["CorpDNS"] and not p["RouteAll"] and p["NetfilterMode"]==0 else 1)'
tailscale status --json | python3 -c 'import json,sys;p=json.load(sys.stdin)["Self"]; print(p["HostName"],p["TailscaleIPs"][0]);sys.exit(0 if p["HostName"]==sys.argv[1] and "tag:easyfleet-monitor" in p.get("Tags",[]) else 1)' "$1"
cat > "$base/report.py.next"
python3 -I -B -c 'import sys;compile(open(sys.argv[1]).read(),"report.py","exec")' "$base/report.py.next"
chmod 644 "$base/report.py.next"
mv "$base/report.py.next" "$base/report.py"
cat >/etc/systemd/system/easyfleet-monitor.service <<'UNIT'
[Unit]
Description=EasyFleet resource summary
After=tailscaled.service network-online.target
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -IB /var/lib/easyfleet-linux/report.py
DynamicUser=yes
ProtectSystem=strict
ProtectHome=yes
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
CapabilityBoundingSet=
RestrictAddressFamilies=AF_INET AF_UNIX
TimeoutStartSec=15
UNIT
cat >/etc/systemd/system/easyfleet-monitor.timer <<'UNIT'
[Unit]
Description=EasyFleet monitoring only
[Timer]
OnBootSec=30s
OnUnitActiveSec=30s
AccuracySec=1s
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now easyfleet-monitor.timer
for i in 1 2 3; do
    if systemctl start easyfleet-monitor.service; then systemctl is-active easyfleet-monitor.timer;exit 0;fi
    sleep 3
done
exit 1
'''

def ssh(host, command, data=b'', timeout=60):
    return subprocess.run(SSH+[host,command],input=data,stdout=subprocess.PIPE,
                          check=True,timeout=timeout).stdout.strip()

def target(host, name, script, data=b'', timeout=60):
    return ssh(host,'if [ "$(id -u)" = 0 ];then set --;else set -- sudo -n;fi; '
               'exec "$@" bash -c '+shlex.quote(script)+' easyfleet '+shlex.quote(name),data,timeout)

def onboard(host,name):
    if not re.fullmatch(r'(?:[A-Za-z_][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}',host):
        raise SystemExit('请填写已核验的 SSH 主机别名或 user@host')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',name):
        raise SystemExit('设备名须为 1 至 63 位小写字母、数字或中划线，首尾不能是中划线')
    print('1/4 核对系统、私网和设备名',flush=True)
    mode=target(host,name,PREFLIGHT)
    if mode not in (b'new',b'resume'):
        raise SystemExit('无法识别目标')
    nodes=json.loads(ssh(CONTROL,'headscale nodes list -o json'))
    exists=any(name in (n.get('name'),n.get('given_name')) for n in nodes)
    if mode==b'new' and exists:
        raise SystemExit('设备名已被使用，请换一个名称')
    print('2/4 准备 Tailscale，保留现有 DNS 与默认路由',flush=True)
    state=target(host,name,INSTALL,timeout=300)
    if state==b'NeedsLogin' and exists:
        raise SystemExit('已存在同名节点，请检查原设备身份，未重复注册')
    if state==b'NeedsLogin':
        print('3/4 使用五分钟内有效的单次授权加入监控组',flush=True)
        key=ssh(CONTROL,'headscale preauthkeys create --tags '+TAG+' --expiration 5m -o json')
        token=json.loads(key)['key'].encode()
        if not token or b'\n' in token:
            raise SystemExit('授权不可用')
        target(host,name,JOIN,token,75)
    elif state==b'Running':
        print('3/4 复用已登记节点，跳过签发')
    else:
        raise SystemExit('私网状态尚未就绪，请检查后重试')
    print('4/4 核对身份并验收首次上报',flush=True)
    print(target(host,name,SERVICE,AGENT.encode(),90).decode())
    print('已接入。请在 EasyFleet 设备中心查看指标。')


# Management runs on the trusted workstation, never in the browser or as the
# monitored service. Source and destination selections are stable node IDs.
MINI = 'mini-via-seoul'
SERVICES = ('magpie','multica')
DOMAIN = '.hwj123hwj.asia'

def require(ok, message):
    if not ok:
        raise ValueError(message)

def resolve(nodes, peer, sources, services):
    import ipaddress
    by_id={str(n['id']):n for n in nodes}
    def address(i):
        require(re.fullmatch('[1-9][0-9]{0,15}',i) and i in by_id,'设备不存在')
        ips=[ip for ip in by_id[i]['ip_addresses'] if ipaddress.ip_address(ip) in ipaddress.ip_network('100.64.0.0/10')]
        require(len(ips)==1,'设备私网地址未知')
        return ips[0]
    ip=address(peer)
    require(TAG in (by_id[peer].get('tags') or []) and ip!='100.64.0.1','目标不是受管 Linux 服务器')
    require(all(s in SERVICES for s in services),'服务名称错误')
    sources=sorted(set(sources))
    for i in sources:
        require(i!=peer and address(i)!='100.64.0.1' and not by_id[i].get('tags'),'请选择开发设备')
    return dict(id=peer,ip=ip,sources=sources,addresses=[address(i) for i in sources],services=sorted(set(services)))

def policy(text,p):
    marker=' // easyfleet-node-'+p['id']
    header='  "acls": [\n'
    require(text.count(header)==1,'未识别的 Headscale 策略')
    rules=[]
    if p['sources']:
        rules.append(dict(action='accept',proto='tcp',src=p['addresses'],dst=[p['ip']+':22']))
    if p['services']:
        rules.append(dict(action='accept',proto='tcp',src=[p['ip']],dst=['100.64.0.1:17443']))
    clean=''.join(l for l in text.splitlines(True) if not l.rstrip().endswith(marker))
    return clean.replace(header,header+''.join('    '+json.dumps(r)+','+marker+'\n' for r in rules))

def gateway(text,p):
    # Add only location-level rules. Never widen the server-level allowlist,
    # especially the dedicated /_directories/ broker for a different device.
    marker=' # easyfleet-node-'+p['id']
    lines=[l for l in text.splitlines(True) if not l.rstrip().endswith(marker)]
    for service in SERVICES:
        anchor='    server_name '+service+DOMAIN+';\n'
        starts=[i for i,l in enumerate(lines) if l==anchor and lines[i-1]=='    listen 100.64.0.1:17443 ssl;\n']
        require(len(starts)==1,'Mini 网关版本不匹配')
        start=starts[0]
        end=lines.index('  }\n',start)
        loc='    location ~ ^/'+('v1/(models|chat/completions|embeddings|audio/transcriptions)$' if service=='magpie' else '(api/|auth/|ws(?:/|$))')+' {\n'
        off=lines.index(loc,start,end)+1
        stop=lines.index('    }\n',off,end)
        rules=[l for l in lines[start:off-1] if l.startswith(('    allow ','    deny '))]
        require(rules==['    allow 100.64.0.7;\n','    deny all;\n'],'请先核对上游访问范围')
        base=['      allow 100.64.0.7; # easyfleet-original\n','      deny all; # easyfleet-original\n']
        current=[l for l in lines[off:stop] if l.strip().startswith(('allow ','deny '))]
        require(all(l in base or re.fullmatch(r'      allow 100\.\d+\.\d+\.\d+; # easyfleet-node-\d+\n',l) for l in current),'已有其他访问规则')
        entries=[l for l in current if l not in base]
        if service in p['services']:
            entries.append('      allow '+p['ip']+';'+marker+'\n')
        lines[off:stop]=(sorted(entries)+base if entries else [])+[l for l in lines[off:stop] if l not in current]
    return ''.join(lines)

# File replacement is serialized; retain the mounted Nginx file inode. Apply
# only if the exact version reviewed by the administrator is still current.
WRITE = r"""
import os,sys,hashlib,subprocess,fcntl,tempfile,pathlib
kind,expected=sys.argv[1:]
root=pathlib.Path.home()/'easyfleet'
if kind=='policy':
    path=pathlib.Path('/etc/headscale/acl.hujson')
    check=['headscale','policy','check','-f',str(path)]
    reload=['systemctl','reload','headscale']
elif kind=='gateway':
    os.chdir(root/'gateway')
    path=pathlib.Path('nginx.conf')
    check=['docker','compose','exec','-T','gateway','nginx','-t']
    reload=check[:-1]+['-s','reload']
else:
    path=pathlib.Path('/etc/hosts')
    check=reload=None
new=sys.stdin.buffer.read()
with path.open('r+b') as f:
    fcntl.flock(f,fcntl.LOCK_EX)
    old=f.read()
    if hashlib.sha256(old).hexdigest()!=expected:sys.exit('配置已变化，请重新核对')
    if old==new:sys.exit(0)
    with tempfile.NamedTemporaryFile(prefix='easyfleet-before-',dir=path.parent,delete=False) as backup:
        backup.write(old)
        print('备份',backup.name,file=sys.stderr)
    def save(data):
        f.seek(0);f.write(data);f.truncate();f.flush();os.fsync(f.fileno())
        if check:
            subprocess.run(check,check=True)
            subprocess.run(reload,check=True)
    try:save(new)
    except BaseException:
        save(old)
        raise
"""

def hosts(text,p):
    marker=' # easyfleet-services'
    clean=''.join(l for l in text.splitlines(True) if not l.rstrip().endswith(marker))
    entries=[]
    for service in p['services']:
        name=service+DOMAIN
        addresses=[l.split()[0] for l in clean.splitlines() if name in l.partition('#')[0].split()[1:]]
        require(all(ip=='100.64.0.1' for ip in addresses),'已有冲突的域名映射')
        if not addresses:entries.append(name)
    return clean+('' if not entries else ('' if clean.endswith('\n') else '\n')+'100.64.0.1 '+' '.join(entries)+marker+'\n')

def configure(host, peer, sources, services, preview=False):
    import hashlib
    require(re.fullmatch(r'(?:[A-Za-z_][\w.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}',host),'无效 SSH 目标')
    def remote(command,data=b''):
        return ssh(host,'if [ "$(id -u)" = 0 ];then set --;else set -- sudo -n;fi; exec "$@" '+command,data)
    identity=json.loads(remote('tailscale status --json'))['Self']
    peer=peer or str(identity['ID'])
    nodes=json.loads(ssh(CONTROL,'headscale nodes list -o json'))
    p=resolve(nodes,peer,sources,services)
    require(str(identity['ID'])==peer and TAG in identity.get('Tags',[]) and p['ip'] in identity['TailscaleIPs'],'SSH 目标与所选设备不一致')
    require(remote('cat /var/lib/easyfleet-linux/name').decode()==identity['HostName'],'非助手接入的设备')
    require(any(str(n['id'])==peer and identity['HostName']==n.get('name') for n in nodes),'设备名与控制端不匹配')
    connection=ssh(host,'printf %s "$SSH_CONNECTION"').decode().split()
    require(len(connection)==4 and connection[2] not in identity['TailscaleIPs'],'请通过独立管理地址连接，避免应用规则时中断 SSH')
    oldShield=remote("tailscale debug prefs | python3 -c 'import json,sys;print(json.load(sys.stdin)[\"ShieldsUp\"])'")
    require(oldShield in (b'True',b'False'),'无法核实入站状态')
    oldShield=oldShield==b'True'
    def read_file(where,path):
        # Preserve whitespace and final newlines across the SSH interface.
        import base64
        run=remote if where==host else lambda cmd:ssh(where,cmd)
        return base64.b64decode(run('base64 -w0 '+path),validate=True).decode()
    require(host not in (MINI,CONTROL),'不能修改管理节点')
    old={'policy':read_file(CONTROL,'/etc/headscale/acl.hujson'),
         'gateway':read_file(MINI,'easyfleet/gateway/nginx.conf'),
         'hosts':read_file(host,'/etc/hosts')}
    new={k:fn(old[k],p) for k,fn in [('policy',policy),('gateway',gateway),('hosts',hosts)]}
    print('目标',identity['HostName'],p['ip'],'节点',peer)
    for i,ip in zip(p['sources'],p['addresses']):
        print('允许 SSH 任务和部署',next(n['name'] for n in nodes if str(n['id'])==i),ip,'→',p['ip'], 'TCP 22')
    if not sources:print('不授予开发设备私网 SSH 访问')
    print('服务器可连接的 Mini 服务',', '.join(p['services']) or '无')
    print('只修改网络访问，不创建 SSH 账号、模型授权或 Multica 登录。')
    if new['policy']!=old['policy']:
        ssh(CONTROL,'headscale policy check -f /dev/stdin',new['policy'].encode())
    if preview:return
    require(input('将替换此节点原有的 EasyFleet 网络规则。输入目标私网 IP 确认：').strip()==p['ip'],'已取消')
    def write(k,a,b):
        if a==b:return
        cmd='python3 -c '+shlex.quote(WRITE)+' '+k+' '+hashlib.sha256(a.encode()).hexdigest()
        if k=='hosts':remote(cmd,b.encode())
        else:ssh(CONTROL if k=='policy' else MINI,cmd,b.encode())
    undo=[]
    try:
        require(resolve(json.loads(ssh(CONTROL,'headscale nodes list -o json')),peer,sources,services)==p,'设备映射变化')
        if not oldShield:
            remote('tailscale set --shields-up=true')
        for k in ['gateway','policy','hosts']:
            write(k,old[k],new[k])
            undo.append(k)
        if sources:
            remote('systemctl is-active --quiet ssh || systemctl is-active --quiet sshd')
            remote('tailscale set --shields-up=false')
        for service in p['services']:
            endpoint=service+DOMAIN+':17443/'+('v1/models' if service=='magpie' else 'api/me')
            result=remote("curl --noproxy '*' -sS --retry 3 --retry-connrefused --max-time 8 -o /dev/null -w '%{http_code}' https://"+endpoint)
            require(result in (b'200',b'401'),'Mini 接口未通过连接检查')
        profile=json.dumps(p).encode()
        name='easyfleet/peer-samples/'+peer+'.access'
        ssh(MINI,'set -eu; umask 077; f=$(mktemp easyfleet/peer-samples/access.XXXXXXXX); cat >"$f"; mv "$f" '+name,profile)
    except BaseException:
        failures=[]
        try:remote('tailscale set --shields-up=true')
        except Exception:failures.append('入站保护')
        for k in reversed(undo):
            try:write(k,new[k],old[k])
            except Exception:failures.append(k)
        if failures:
            raise ValueError('恢复未完成，需核对备份和访问规则：'+', '.join(failures))
        if not oldShield:remote('tailscale set --shields-up=false')
        raise
    print('网络配置已应用。刷新设备详情查看记录。')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='在可信管理机配置 Linux 服务器')
    parser.add_argument('--configure',action='store_true',help='调整已接入设备的网络能力')
    parser.add_argument('--peer',help='已接入目标的设备 ID')
    parser.add_argument('--ssh-from',action='append',default=[],help='允许 SSH 的开发设备 ID')
    parser.add_argument('--service',action='append',default=[],choices=SERVICES)
    parser.add_argument('--preview',action='store_true',help='只读预览已接入设备的变更')
    parser.add_argument('host',nargs='?')
    parser.add_argument('name',nargs='?')
    args=parser.parse_args()
    try:
        host=args.host or input('已信任的 SSH 目标：').strip()
        if not (args.configure or args.preview or args.peer):
            onboard(host,args.name or input('设备名：').strip())
        if args.configure or args.preview or args.peer or args.ssh_from or args.service:
            configure(host,args.peer,args.ssh_from,args.service,args.preview)
    except ValueError as e:
        sys.exit(str(e))
    except (subprocess.SubprocessError,KeyError):
        sys.exit('接入未完成，请根据上方阶段检查 SSH、私网和监控服务后重试。')
