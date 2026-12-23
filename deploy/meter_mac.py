"""Private Meter Pi endpoint. Mini talks to a reverse SSH Unix socket, never TCP."""
import json
from pathlib import Path
import re
import socket

MODEL = 'magpie/ea-easycode/glm-5.3-flash'
LINK = Path.home()/'.local/state/easyfleet/meter-mac'
OFFLINE = '这台 MacBook Pro 当前未连接，Meter 专家暂不可用。'
NOTE_TOOLS = {'meter_progress', 'meter_rules'}
CODE = 'meter_code'
TOPICS = {'router': 'Router', 'quota|额度': '额度', '账单': '账单', '积分': '积分',
          'pipeline|管道': '数据管道', '看板|dashboard': '看板', '用量': '用量',
          '对账': '对账', '上线': '上线', '进度|进展': '进度', '同步': '同步'}


def topics(text):
    return [label for pattern,label in TOPICS.items() if re.search(pattern,text,re.I)]


def send(stream, obj):
    payload = json.dumps(obj,ensure_ascii=False).encode()
    if len(payload)>32000:
        raise ValueError('too large')
    stream.write(payload+b'\n')
    stream.flush()


def recv(stream):
    line = stream.readline(32002)
    if not line.endswith(b'\n') or len(line)>32001:
        raise ConnectionError('invalid worker response')
    return json.loads(line)


FACTORY_MODEL='magpie/zcode/GLM-5.3-Flash'


def factory_request(instruction,question):
    """One stateless, tool-free Pi call. Never enter the Meter evidence protocol."""
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(str(LINK/'current'))
        with sock.makefile('rwb') as stream:
            send(stream,dict(factory=FACTORY_MODEL))
            if recv(stream)!=dict(factory=FACTORY_MODEL):
                raise ConnectionError('wrong worker')
            sock.settimeout(56)
            send(stream,dict(instruction=instruction,question=question))
            result=recv(stream)
            if result.get('error')=='busy':
                raise BlockingIOError('worker busy')
            answer=result.get('answer')
            if not isinstance(answer,str) or not 0<len(answer)<=4000:
                raise ValueError('invalid factory answer')
            return answer


def request(data=None, fetch=None):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(2.5)
        sock.connect(str(LINK/'current'))
        with sock.makefile('rwb') as stream:
            send(stream,dict(ping=True))
            if recv(stream)!=dict(runtime='mac-pi',model=MODEL):
                raise ConnectionError('wrong worker')
            if data is None:
                return True
            sock.settimeout(54)
            send(stream,data)
            used={}
            while True:
                res=recv(stream)
                if 'fetch' in res:
                    name=res['fetch']
                    if name not in NOTE_TOOLS or name in used:
                        raise ValueError('unauthorized tool')
                    used[name]=fetch(name)
                    send(stream,used[name])
                    continue
                if res.get('error'):
                    raise ValueError('analysis unavailable')
                if 'code' in res:
                    if not re.fullmatch(r'[0-9a-f]{12}/[0-9a-f]{12}',res['code']):
                        raise ValueError('invalid revisions')
                    used[CODE]=res['code']
                if not used or not isinstance(res.get('answer'),str) or not 0<len(res['answer'])<=1200:
                    raise ValueError('bad answer')
                return res['answer'],used


def online():
    try:
        return request()
    except (OSError,ValueError,TypeError):
        return False
