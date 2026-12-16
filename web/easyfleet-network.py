#!/usr/bin/env python3
"""Install the Mini private routes in the current user's Clash Verge Rev."""
import argparse
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path.home() / 'Library/Application Support/io.github.clash-verge-rev.clash-verge-rev'
MINI = '100.64.0.1'
DOMAINS = [k+'.hwj123hwj.asia' for k in ('easyfleet','multica','magpie','easyagent','bield')]
BEGIN = '// EasyFleet private routes begin'
END = '// EasyFleet private routes end'


def script(source):
    if BEGIN in source:
        if source.count(BEGIN)!=1 or source.count(END)!=1 or not source.rstrip().endswith(END):
            raise ValueError('EasyFleet 脚本块已被手工编辑，请先检查')
        source = source.split(BEGIN)[0]
    if not re.search(r'(?m)^function main\s*\(', source):
        raise ValueError('全局脚本没有标准 main 入口，未修改')
    # Preserve the subscription and any existing global transformations.
    return source.rstrip()+'\n\n'+BEGIN+"""
const easyFleetPrevious = main
main = function(config, profileName) {
  const result = easyFleetPrevious(config, profileName) || config
  const hosts = Object.assign({}, result.hosts || {})
  const domains = %s
  for (const name of domains) hosts[name] = '%s'
  result.hosts = hosts
  const first = domains.map(name => 'DOMAIN,' + name + ',DIRECT')
  result.rules = first.concat((result.rules || []).filter(rule => !first.includes(rule)))
  return result
}
""" % (repr(DOMAINS), MINI) + END+'\n'


def bypass(source, resolved):
    if not resolved:
        return source
    pattern = r'(?m)^system_proxy_bypass:[ \t]*(.*)$'
    match = re.search(pattern,source)
    if not match:
        return source.rstrip()+'\nsystem_proxy_bypass: '+','.join(resolved)+'\n'
    raw = match[1].strip()
    if raw in ('null','~'):
        raw = ''
    if len(raw)>=2 and raw[0] in ("'",'"') and raw[0]==raw[-1]:
        raw = raw[1:-1]
    if not re.fullmatch(r'[a-zA-Z0-9.*_:/<> ,;-]*', raw):
        raise ValueError('代理例外格式特殊，未覆盖')
    values = [v.strip() for v in raw.split(',') if v.strip()]
    if all(d in values for d in resolved):
        return source
    values = list(dict.fromkeys(values+resolved))
    return source[:match.start()]+ "system_proxy_bypass: '"+','.join(values)+"'"+source[match.end():]


def resolves(host):
    try:
        return {r[4][0] for r in socket.getaddrinfo(host,443)} == {MINI}
    except OSError:
        return False


def running():
    return subprocess.run(['pgrep','-u',str(os.getuid()),'-x','clash-verge'],
                          stdout=subprocess.DEVNULL).returncode == 0


def replace(path,text):
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False) as f:
        f.write(text)
    os.replace(f.name,path)


def install(root, resolved):
    js,settings = root/'profiles/Script.js',root/'verge.yaml'
    original = {p:p.read_text() for p in (js,settings)}
    changes = {js:script(original[js]),settings:bypass(original[settings],resolved)}
    if changes == original:
        print('直连规则已配置')
        return
    backup = Path(tempfile.mkdtemp(prefix='before-easyfleet-',dir=root))
    for p in original:
        shutil.copy2(p,backup/p.name)
    print('原配置备份',backup)
    try:
        for p,text in changes.items():
            if text!=original[p]:
                replace(p,text)
    except Exception:
        for p,text in original.items():
            replace(p,text)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true',help='安装规则，若 Clash 正在运行将短暂重启')
    args=parser.parse_args()
    if sys.platform!='darwin' or not (ROOT/'profiles/Script.js').exists():
        sys.exit('请在 Mac 上先启动一次 Clash Verge Rev')
    resolved=[d for d in DOMAINS if resolves(d)]
    print('系统 DNS 可直连',len(resolved),'个域名，其余使用 Clash 内置映射')
    current=(ROOT/'profiles/Script.js').read_text()
    prefs=(ROOT/'verge.yaml').read_text()
    if args.apply and (script(current)!=current or bypass(prefs,resolved)!=prefs):
        restart=running()
        if restart:
            subprocess.run(['osascript','-e','tell application "Clash Verge" to quit'],check=True,timeout=20)
            for _ in range(50):
                if not running():
                    break
                time.sleep(.2)
            if running():
                sys.exit('请先从菜单退出 Clash Verge 再运行')
        try:
            install(ROOT,resolved)
        finally:
            if restart:
                subprocess.run(['open','-g','-a','Clash Verge'],check=True)
                time.sleep(4)
    active=(ROOT/'clash-verge.yaml').read_text().partition('\nrules:\n')[2].splitlines()
    ok=all('DOMAIN,'+d+',DIRECT' in line for d,line in zip(DOMAINS,active[:5])) and len(active)>=5
    print('当前配置已生效' if ok else '尚未加载，请启动 Clash Verge 并检查全局脚本')
    if not ok:
        sys.exit(1)


if __name__=='__main__':
    main()
