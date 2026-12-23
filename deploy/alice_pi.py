"""Paired Alice worker. The peer can request a discussion or the fixed Meter tools."""
import json
import os
from pathlib import Path
import runpy
import stat
import tempfile

ROOT = Path(__file__).resolve().parent
pi = runpy.run_path(str(ROOT/'meter_pi.py'))
MODEL = pi['MODEL']


def credentials():
    root = Path.home()/'.config/easyfleet/personal'
    port = int((root/'port').read_text())
    with os.fdopen(os.open(root/'gateway.key',os.O_RDONLY|os.O_NOFOLLOW),'r') as f:
        info = os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077
                or not 1<=info.st_size<=4096 or port not in (443,17443)):
            raise ValueError('personal gateway')
        key = f.read().strip()
    if not key or not key.isascii() or not key.isprintable() or ' ' in key:
        raise ValueError('personal gateway')
    return port,key


def execute(request, lookup):
    if request['runtime']!='alice-pi' or request['model']!=MODEL:
        raise ValueError('unsupported runtime')
    allowed = set(request['tools'])
    data = request['data']
    if not isinstance(data,dict) or len(json.dumps(data,ensure_ascii=False))>110000:
        raise ValueError('oversized')
    if allowed and not allowed<=pi['LABEL'].keys():
        raise ValueError('unsupported source')
    port,key = credentials()
    with tempfile.TemporaryDirectory() as tmp:
        provider = dict(baseUrl=f'https://magpie.hwj123hwj.asia:{port}/v1',api='openai-completions',
            apiKey='$EA_API_KEY',models=[dict(id=MODEL.split('/',1)[1],name='GLM Flash',
            contextWindow=128000,maxTokens=6000,compat=dict(supportsDeveloperRole=False,supportsStore=False))])
        (Path(tmp)/'models.json').write_text(json.dumps(dict(providers=dict(magpie=provider))))
        args = ['/usr/local/bin/node','--require',str(ROOT/'alice_gateway.cjs'),
                str(ROOT/'pi-runtime/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js')]
        answer,used = pi['run'](key,data,allowed,lookup,command=args,agent_dir=tmp)
    return dict(answer=answer,used=sorted(used),runtime='alice-pi',model=MODEL)
