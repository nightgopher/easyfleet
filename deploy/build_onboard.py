"""Assemble a reproducible, credential-free Mac onboarding kit."""
from pathlib import Path
import os
import plistlib
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]


def build(output, archives=None):
    with ZipFile(output,'w') as kit:
        def add(name,data,mode):
            entry=ZipInfo('EasyFleet/'+name)
            entry.external_attr=(0o100000|mode)<<16
            kit.writestr(entry,data,compress_type=ZIP_DEFLATED)
        for item in ('deploy/onboard.py','deploy/fleet-magpie','web/easyfleet-network.py','deploy/mac_metrics.py'):
            add(Path(item).name,(ROOT/item).read_bytes(),0o600)
        add('扫码登录.webloc',plistlib.dumps({'URL':'https://multica.hwj123hwj.asia/auth/fleet-device'}),0o600)
        if archives:
            for arch in ('arm64','amd64'):
                name='multica-'+arch+'.tar.gz'
                add(name,(Path(archives)/name).read_bytes(),0o600)
        for name,args in [('开始接入','--apply'),('检查状态',''),('授权其他 Mac','--approve')]:
            add(name+'.command',f'''#!/bin/zsh -f
cd -- "${{0:A:h}}" || exit 1
if ! command -v python3 >/dev/null; then
  echo '需要先安装 Python 3'
  exit 1
fi
exec python3 -I ./onboard.py{(" "+args) if args else ""}
''',0o700)


if __name__=='__main__':
    build(ROOT/'web/easyfleet-mac.zip',os.getenv('EASYFLEET_MAC_ARCHIVES'))
