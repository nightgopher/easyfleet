"""Mini's private Unix socket worker. The gateway authenticates the daemon owner."""
import json
import os
import re
import runpy
import secrets
import socketserver
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home() / '.local/share/easyfleet/meeting-runtime'
BOT = 'cli_a97aeade66f85cc6'
PROFILE = 'easyfleet-meeting'
MODEL = 'magpie/ea-easycode/glm-5.3-flash'
lib = runpy.run_path(str(ROOT / 'deploy/fleet-meeting'))
save = lib['save']
experts = runpy.run_path(str(ROOT/'deploy/experts.py'))
lock = threading.RLock()
active = {'joining', 'listening', 'stopping', 'uncertain'}
jobs = {}
model_env = {}
inbox = None


def ready():
    try:
        profiles = json.loads(subprocess.check_output(['lark-cli', 'profile', 'list'], timeout=5))
        return any(p['appId'] == BOT and p['name'] == PROFILE for p in profiles)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return False


def call(action, *args):
    if not ready():
        raise RuntimeError('机器人尚未配置')
    return lib['call'](action, *args, '--profile', PROFILE)


def folder(j):
    return HOME / 'jobs' / j['id']


def update(j, **fields):
    with lock:
        j.update(fields, updated=int(time.time()))
        save(folder(j)/'state.json', json.dumps(j, ensure_ascii=False))


def rows(j):
    path = folder(j)/'captions.json'
    return json.loads(path.read_text()) if path.exists() else {}


def generate(j, question=''):
    lines = sorted(rows(j).values(), key=lambda x: x['start'])
    if not lines:
        raise ValueError('没有字幕')
    # Keep the complete evidence on Mini. Never silently truncate a meeting.
    source = '\n'.join(f"[{r['start'][11:19]}] {r['text']}" for r in lines)
    role = ROOT/'agents/meeting/AGENTS.md'
    task = '只回答用户的追问，给出原话时间。问题为 '+question if question else '整理会议纪要。重点关注 '+j['focus']
    task += ' 所有时间使用字幕中实际出现的 [HH:MM:SS]，不要编造。'
    if j.get('rolePrompt'):
        task+='\n专家侧重点：'+j['rolePrompt']
    for attempt in range(2):
        reply = subprocess.run(['pi', '--no-session', '--no-tools', '--no-extensions', '--no-skills',
            '--no-context-files', '--no-prompt-templates', '--no-themes', '--append-system-prompt',
            str(role), '--model', j.get('meetingModel') or MODEL, '-p', task], input=source, text=True, capture_output=True, env={**os.environ, **model_env},
            timeout=300)
        if reply.returncode:
            raise RuntimeError('Pi unavailable')
        try:
            lib['check_citations'](reply.stdout, lines)
            return reply.stdout.strip()
        except ValueError:
            task += ' 上一次时间校验失败。逐字复制方括号及其中的时分秒。'
    raise ValueError('未通过引用检查')


def review(j):
    try:
        question = j.get('question','')
        result = generate(j, question)
        if question:
            update(j, phase='done', answers=[*j.get('answers',[]), dict(question=question, text=result)], question='')
        else:
            save(folder(j)/'draft.md', result)
            update(j, phase='done')
    except Exception:
        update(j, phase='review_failed')


def finish(j, ended=False):
    if not ended:
        try:
            call('leave','--meeting-id',j['mid'])
        except Exception:
            update(j, phase='uncertain')
            return
    if j['count'] and j['auto']:
        update(j, phase='reviewing')
        review(j)
    else:
        update(j, phase='saved' if j['count'] else 'empty')


def listen(j):
    if not j.get('mid'):
        try:
            m = call('join','--meeting-number',j['number'])['meeting']
            mid = str(m['id'])
            if not mid.isascii() or not mid.isdigit():
                raise ValueError()
        except Exception as exc:
            if isinstance(exc,lib['MeetingError']):
                reason = str(exc)
            elif isinstance(exc,subprocess.TimeoutExpired):
                reason = '飞书请求超时，请先核对参会列表再决定是否重试'
            elif isinstance(exc,(KeyError,TypeError,ValueError)):
                reason = '飞书响应中没有有效会议 ID，请核对参会列表'
            else:
                reason = 'Mini 未能执行入会命令，请检查机器人配置和 CLI'
            update(j,phase='join_failed',joinError=reason)
            return
        with lock:
            update(j, mid=mid, title=m.get('topic',''), phase='stopping' if
                   str(m.get('meeting_no')) != j['number'] or j['phase']=='stopping' else 'listening')
    fails = 0
    start = []
    while True:
        started = time.monotonic()
        try:
            data = call('events','--meeting-id',j['mid'],'--page-all','--page-size','100',*start)
            current = rows(j)
            previous = current.copy()
            lib['merge'](current, data, j['mid'])
            if previous != current:
                save(folder(j)/'captions.json', json.dumps(current,ensure_ascii=False))
            fails = 0
            if previous != current or j.get('delayed') or j['count'] != len(current):
                update(j,count=len(current),delayed=False,syncError='',
                       captionVersion=j.get('captionVersion',0)+1)
            if data['meeting'].get('status') in ('ended','finished','end') or data['meeting'].get('end_time'):
                finish(j,True)
                return
            if current:
                stamp = max(r['start'] for r in current.values())
                start = ['--start',str(int(lib['datetime'].fromisoformat(stamp).timestamp())-90)]
        except Exception as exc:
            fails += 1
            reason = str(exc) if isinstance(exc,lib['MeetingError']) else type(exc).__name__
            update(j,delayed=True,syncError=reason)
        if fails>=5 or time.time()>=j['deadline'] or j['phase']=='stopping':
            finish(j)
            return
        # Aim for three seconds between starts, with backoff on transient failures.
        wait = min(15, 3 * 2**(fails-1)) if fails else max(1, 3-(time.monotonic()-started))
        while wait > 0 and time.time()<j['deadline'] and j['phase']!='stopping':
            step = min(1, wait)
            time.sleep(step)
            wait -= step


def launch(fn,j):
    threading.Thread(target=fn,args=(j,),daemon=True).start()


def parse(value):
    links = set(re.findall(r'https://vc\.feishu\.cn/j/([0-9]{9})(?![0-9])', value))
    ids = set(re.findall(r'(?:会议\s*(?:ID|号)|会议号码)\s*[:：]?\s*([0-9]{3}\s*[0-9]{3}\s*[0-9]{3})(?![0-9])',value,re.I))
    numbers = links | {''.join(i.split()) for i in ids}
    if len(numbers)==1:
        return numbers.pop()
    return lib['number'](''.join(value.split()))


def summary(j):
    return {k:v for k,v in j.items() if k not in ('owner','mid','answers','question','rolePrompt')}


def request(owner, req):
    action = req.get('action','list')
    if action.startswith('inbox-'):
        return inbox.handle(owner, req) if inbox else dict(configured=False, count=0)
    with lock:
        if action=='experts' or action.startswith('expert-'):
            return experts['handle'](owner,req,globals())
        mine = [j for j in jobs.values() if j['owner']==owner]
        if action=='list':
            participants=[{k:r[k] for k in ('id','name','focus','minutes','auto')} for r in experts['profiles'](HOME,owner) if r['meeting']]
            return dict(ready=ready(),participants=participants,jobs=sorted(map(summary,mine),key=lambda j:-j['created']))
        if action=='join':
            try:
                number = parse(req['invite'])
                minutes = int(req['minutes'])
                focus = req.get('focus','').strip()
                if not 1<=minutes<=240 or len(focus)>400:
                    raise ValueError()
            except Exception:
                return dict(error='请提供一个 9 位飞书会议号或官方入会链接，并检查时长')
            role=next((r for r in experts['profiles'](HOME,owner) if r['id']==req.get('expert','meeting')),None)
            if not role or not role['meeting']:
                return dict(error='请在专家中心启用飞书参会')
            if not ready():
                return dict(error='Mini 尚未配置指定的 easyagent 助手')
            if any(x['phase'] in active for x in jobs.values()):
                return dict(error='机器人已有进行中的会议，请先确认已退会')
            now = int(time.time())
            j = dict(id=secrets.token_hex(12),owner=owner,number=number,focus=focus,
                     expert=role['id'],expertName=role['name'],rolePrompt=role['prompt'],
                     meetingModel=role['model'] if role['runtime']=='mini' else '',
                     auto=req.get('auto') is True,created=now,deadline=now+minutes*60,count=0)
            folder(j).mkdir(mode=0o700,parents=True)
            update(j,phase='joining')
            jobs[j['id']]=j
            launch(listen,j)
            return summary(j)
        j=jobs.get(req.get('id'))
        if not j or j['owner']!=owner:
            return dict(error='找不到会议')
        phase=j['phase']
        if action=='stop' and phase in ('joining','listening','uncertain'):
            update(j,phase='stopping')
            if phase=='uncertain':
                launch(finish,j)
        elif action=='review' and phase in ('saved','done','review_failed') and j['count']:
            if any(x['phase']=='reviewing' for x in jobs.values()):
                return dict(error='正在整理其他会议，请稍后重试')
            question=req.get('question','').strip()
            if len(question)>400:
                return dict(error='问题过长')
            update(j,question=question,phase='reviewing')
            launch(review,j)
        elif action=='detail':
            draft=folder(j)/'draft.md'
            return dict(**summary(j), draft=draft.read_text() if draft.exists() else '',
                        answers=j.get('answers',[]), question=j.get('question',''),
                        captions=[[r['start'][11:19],r['text']] for r in sorted(rows(j).values(),key=lambda r:r['start'])])
        else:
            return dict(error='任务状态已变化，请刷新后重试')
        return summary(j)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            owner=self.headers['X-Owner']
            size=int(self.headers['Content-Length'])
            if not owner or not 0<size<=16384:
                raise ValueError()
            payload=request(owner,json.loads(self.rfile.read(size)))
        except Exception:
            payload=dict(error='请检查输入或稍后重试')
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(payload,ensure_ascii=False).encode())

    def log_message(self,*args):
        pass


def main():
    global inbox
    # Capture only the classifier endpoint and key file path before cleaning the
    # environment. Child processes (including CLI/model tools) must not inherit them.
    router=tuple(os.environ.pop(k,'') for k in ('FLEET_ROUTER_URL','FLEET_ROUTER_KEY_FILE'))
    # Do not forward unrelated EasyAgent configuration to child processes.
    for k in list(os.environ):
        if k not in ('PATH','HOME','USER','LANG','LC_ALL','PI_CODING_AGENT_DIR','EA_API_KEY','XDG_RUNTIME_DIR'):
            del os.environ[k]
    model_env['EA_API_KEY']=os.environ.pop('EA_API_KEY','')
    os.umask(0o077)
    HOME.mkdir(parents=True,exist_ok=True)
    path=HOME/'api.sock'
    path.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(path), Handler) as server:
        for state in (HOME/'jobs').glob('*/state.json'):
            j=json.loads(state.read_text())
            jobs[j['id']]=j
            if j['phase'] in ('listening','stopping') and j.get('mid'):
                launch(listen,j)
            elif j['phase']=='reviewing':
                update(j,phase='review_failed')
            elif j['phase'] in ('joining','stopping'):
                update(j,phase='join_failed')
        module = ROOT/'deploy/feishu_inbox.py'
        if (HOME/'alice.key').exists():
            inbox = runpy.run_path(str(ROOT/'deploy/inbox_peer.py'))['serve'](HOME,router,model_env)
        elif module.is_file():
            inbox = runpy.run_path(str(module))['setup'](HOME, save, model_env,router)
        server.serve_forever()


if __name__=='__main__':
    main()
