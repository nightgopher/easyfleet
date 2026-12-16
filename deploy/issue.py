"""Mini only. Provision one model-only grant for a trusted SSH operator."""
import os
from pathlib import Path
import re
import subprocess
import sys


def provision(label, run):
    if not re.fullmatch('EasyFleet-Mac-[0-9a-f]{12}',label):
        raise ValueError('invalid device label')

    def lookup():
        return [line.split()[0] for line in run('list').splitlines()
                if line.split()[1:2]==[label]]

    if lookup():
        raise ValueError('duplicate label')
    grant=run('add',label).strip()
    key,=lookup()
    try:
        for capability,scope in [('admin','off'),('issuer','off'),('mcp','none'),('memory','off')]:
            run(capability,key,scope)
        if not re.fullmatch(r'[!-~]{16,4096}',grant):
            raise ValueError('unexpected response')
        return grant
    except Exception:
        run('remove',key)
        raise


if __name__=='__main__':
    if sys.stdout.isatty() or len(sys.argv)!=2:
        sys.exit(1)
    root=Path.home()/'.local/share/ea-magpie'
    def command(*args):
        return subprocess.check_output([root/'bin/magpie','gateway-key',*args],
            cwd=root,env=dict(os.environ,HOME=str(root)),text=True,
            stderr=subprocess.DEVNULL,timeout=10)
    try:
        sys.stdout.write(provision(sys.argv[1],command))
    except Exception:
        sys.exit(1)
