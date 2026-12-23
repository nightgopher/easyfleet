"""Bridge verified owner DMs to the workbench's private Multica sessions."""
import hashlib
import json
from pathlib import Path
import re
import threading
import time
import urllib.request

BASE = 'http://127.0.0.1:17880'
PROVIDERS = {'pi', 'codex', 'zcode', 'claude', 'antigravity'}


def uuid(value):
    return isinstance(value, str) and bool(re.fullmatch(
        r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', value))


def native(role):
    return uuid(role.get('runtime'))


class Refused(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self, owner):
        cfg = json.loads((Path.home()/'.multica/profiles/easyfleet/config.json').read_text())
        self.workspace = cfg['workspace_id']
        self.owner = owner
        if cfg['server_url'].rstrip('/') != BASE or not uuid(self.workspace):
            raise Refused('请检查 Mini 上的工作台连接配置。')
        self.headers = {'Authorization': 'Bearer '+cfg['token'], 'X-Workspace-ID': self.workspace,
                        'Content-Type': 'application/json'}
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        if self.call('me')['id'] != owner:
            raise Refused('工作台账号和飞书绑定不一致，已暂停。')

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        req = urllib.request.Request(BASE+'/api/'+path, data, self.headers)
        with self.http.open(req, timeout=10) as res:
            return json.load(res)

    def target(self, role):
        rid = role['runtime']
        rows = self.call('runtimes?owner=me&workspace_id='+self.workspace)
        r = next((x for x in rows if x['id'] == rid and x['owner_id'] == self.owner
                  and x['workspace_id'] == self.workspace), None)
        if not r or r['status'] != 'online':
            raise Refused('这位专家的设备暂时离线，恢复连接后再试。')
        if r.get('profile_id'):
            if r['provider'] != 'pi' or not re.fullmatch(r'EasyAgent(?: · [^(]+)? \([^)]+\)', r['name']):
                raise Refused('当前执行配置不可用，请重新选择 Agent。')
        elif r['provider'] not in PROVIDERS:
            raise Refused('当前 Agent 不可用，请重新选择。')
        project = role.get('project')
        if project:
            if not uuid(project):
                raise Refused('项目配置无效。')
            p = self.call('projects/'+project)
            if (p.get('visibility') != 'private' or p.get('creator_id') != self.owner
                    or p.get('workspace_id') != self.workspace):
                raise Refused('飞书专家只能使用你自己的私有项目。')
            resources = self.call('projects/'+project+'/resources')['resources']
            dirs = [x['resource_ref'] for x in resources if x['resource_type'] == 'local_directory']
            if dirs and not any(d['daemon_id'] == r['daemon_id'] for d in dirs):
                raise Refused('项目目录没有绑定到专家所在设备。')
        return r

    def preset(self, role, runtime, previous):
        def matches(a):
            return (a['owner_id'] == self.owner and a['workspace_id'] == self.workspace
                    and a['permission_mode'] == 'private' and not a.get('archived_at')
                    and a['runtime_id'] == runtime['id'] and not a.get('thinking_level')
                    and (a.get('model') or '') == role['model'] and not a.get('instructions')
                    and not a.get('custom_args') and not a.get('has_custom_env'))
        path = 'agents?workspace_id='+self.workspace
        agent = next((a for a in self.call(path) if (not previous or a['id'] == previous)
                      and matches(a)), None)
        if not agent and not previous:
            agent = self.call(path, dict(name=(runtime['name']+' · '+role['model'])[:80],
                              runtime_id=runtime['id'], model=role['model'],
                              thinking_level='', permission_mode='private'))
        if not agent or not matches(agent) or not uuid(agent['id']):
            raise Refused('执行配置有变化，请发 /clear 重新开始。')
        return agent['id']


class Sessions:
    def __init__(self, bot):
        self.bot = bot
        self.lock = threading.Lock()
        self.lanes = {}

    def ask(self, role, question, channel):
        key = hashlib.sha256((channel+'\0'+role['id']).encode()).hexdigest()
        with self.lock:
            lane = self.lanes.setdefault(key, threading.Lock())
        path = self.bot.path.with_suffix('.native-'+key)
        with lane:
            if question.strip() in ('清空上下文', '/clear'):
                path.unlink(missing_ok=True)
                return '下一条会开启新对话。旧记录仍可在工作台查看。'
            try:
                client = Client(self.bot.cfg['owner'])
                runtime = client.target(role)
                state = json.loads(path.read_text()) if path.exists() else {}
                version = [role['rev'], role['runtime'], role['model'], role.get('project') or '', client.workspace]
                if state.get('version') != version:
                    state = {}
                with self.lock:
                    aid = client.preset(role, runtime, state.get('agent'))
                if not state:
                    data = dict(agent_id=aid, title='〔飞书专家〕'+role['name']+
                                (' · 管家' if channel == 'steward' else ' · 私聊'))
                    if role.get('project'):
                        data['project_id'] = role['project']
                    session = client.call('chat/sessions', data)
                    state = dict(version=version, agent=aid, session=session['id'])
                elif uuid(state.get('session')):
                    session = client.call('chat/sessions/'+state['session'])
                else:
                    raise Refused('会话记录无效，请发 /clear 重新开始。')
                sid = state['session']
                if (not uuid(sid) or session['id'] != sid or session['workspace_id'] != client.workspace
                        or session['creator_id'] != client.owner or session['agent_id'] != aid
                        or session['status'] != 'active' or (session.get('project_id') or '') != version[3]):
                    raise Refused('原会话已归档或配置有变化，请发 /clear 开始新对话。')
                base = 'chat/sessions/'+sid
                if client.call(base+'/pending-task').get('task_id'):
                    raise Refused('上一条还在执行，进度可在工作台查看。这条还没提交。')
                if not state.get('started'):
                    question += '\n\n---\n【EasyFleet 专家配置】\n'+role['name']+'\n'+role['prompt']
                    if role.get('memory'):
                        question += '\n'+role['memory']
                self.bot.save(path, json.dumps(state))
                sent = client.call(base+'/messages', dict(content=question, steer=False))
                task = sent.get('message_task_id') or sent['task_id']
                if not uuid(task):
                    raise Refused('提交结果还没确认，请在工作台查看，暂时不要重发。')
                self.bot.save(path, json.dumps(dict(state, started=True)))
                return self.wait(client, base, task)
            except Refused as exc:
                return str(exc)
            except (KeyError, TypeError, ValueError, OSError):
                return '连接工作台时出错，请先在工作台核对任务状态，避免重复执行。'

    @staticmethod
    def wait(client, base, task):
        deadline = time.monotonic()+300
        while time.monotonic() < deadline:
            time.sleep(1)
            if client.call(base+'/pending-task').get('task_id') == task:
                continue
            for msg in reversed(client.call(base+'/messages')):
                if msg.get('task_id') == task and msg.get('role') == 'assistant':
                    if msg.get('failure_reason') or not (msg.get('content') or '').strip():
                        return 'Agent 没能完成这次任务，具体错误可在工作台的飞书专家对话里查看。'
                    return msg['content']
        return '还没拿到最终结果，请在工作台的飞书专家对话里查看进度。'
