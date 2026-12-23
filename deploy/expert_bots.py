"""Separate Feishu bot identities. Only direct questions from the pinned owner."""
import hashlib
import json
import queue
import re
import subprocess
import threading
import time

PROFILES={'skills':'easyfleet-skills','presales':'easyfleet-sales','delivery':'easyfleet-meter'}
EVENT='im.message.receive_v1'
PIN_TTL=600


def bindings(parent):
    path=parent.path.with_suffix('.expert-bots')
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError('private bot configuration required')
    rows=json.loads(path.read_text())
    used={parent.cfg['app']}
    for lane,row in rows.items():
        if (lane not in PROFILES or row.get('role')!=parent.dispatch.business.get(lane)
                or not row.get('role') or not re.fullmatch('cli_[A-Za-z0-9]+',row['app'])
                or row['app'] in used or not re.fullmatch('ou_[A-Za-z0-9_-]+',row['self'])):
            raise ValueError('invalid bot binding')
        used.add(row['app'])
    return rows


class Direct:
    def __init__(self,parent,lane,row,feishu,render):
        self.parent,self.lane,self.row=parent,lane,row
        self.profile=PROFILES[lane]
        self.api=feishu(dict(profile=self.profile))
        self.render=render
        scope=hashlib.sha256(json.dumps([parent.cfg['owner'],row['app'],row['self']]).encode()).hexdigest()
        self.path=parent.home/('direct-'+scope+'.json')
        self.seen=json.loads(self.path.read_text()) if self.path.exists() else []
        self.history=[]
        self.repository={}
        self.pin_path=self.path.with_suffix('.repo')
        self.warning='expert-'+lane
        self.typing_path=self.path.with_suffix('.typing')
        self.typing_lock=threading.Lock()
        self.reactions=json.loads(self.typing_path.read_text()) if self.typing_path.exists() else {}
        self.incoming=queue.Queue(maxsize=8)
        self.pending=set()
        self.pending_lock=threading.Lock()

    def verify(self):
        if bindings(self.parent).get(self.lane)!=self.row:
            raise ValueError('binding changed')
        proc=subprocess.run(['lark-cli','whoami','--profile',self.profile,'--as','bot'],
                            capture_output=True,text=True,timeout=10,check=True)
        current=json.loads(proc.stdout)
        if (current.get('appId')!=self.row['app'] or current.get('profile')!=self.profile
                or current.get('identity')!='bot'):
            raise ValueError('wrong app')

    def forget(self):
        self.history.clear()
        self.repository.clear()
        if self.lane=='skills':
            self.pin_path.unlink(missing_ok=True)

    def restore(self,version,question):
        if self.lane!='skills':
            return
        if re.search('https?://|换个仓库|另一个仓库|换个话题',question,re.I):
            self.forget()
            return
        if self.repository.get('expires',0)>time.monotonic():
            return
        self.repository.clear()
        if not self.pin_path.is_file() or self.pin_path.is_symlink():
            return
        try:
            pin=json.loads(self.pin_path.read_text())
            remaining=pin['until']-time.time()
            repo,sha=pin['repository'],pin['commit']
            if (pin['version']==list(version) and 0<remaining<=PIN_TTL
                    and re.fullmatch('[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}',repo)
                    and re.fullmatch('[a-f0-9]{40}',sha)):
                # Only resume a prior subject on a related follow-up, never on greetings.
                if (self.history or re.search('技能|仓库|测试|试跑|上架|依赖|检查|这俩|这两|刚才|之前|上次|继续|功能|那个包|版本|安装',question)
                        or repo.split('/')[-1].lower() in question.lower()):
                    self.repository.update(pin=(repo,sha),version=(*version,self.parent.epoch),
                                           expires=time.monotonic()+min(600,remaining))
                return
        except (ValueError,TypeError,KeyError):
            pass
        self.pin_path.unlink(missing_ok=True)

    def analyze(self,question):
        parent=self.parent
        role=parent.dispatch.roles().get(self.lane)
        if not role or role['id']!=self.row['role']:
            return '专家配置有变化，请检查绑定。'
        if not question or len(question)>4000:
            return '请发一段不超过 4000 字的文字。'
        if parent.dispatch.work['SENSITIVE'].search(question):
            return '请去掉敏感信息再提问。'
        if parent.dispatch.native(role):
            answer=parent.dispatch.sessions.ask(role,question,'direct-'+self.row['app']+'-'+self.row['self'])
            if parent.dispatch.roles().get(self.lane)!=role:
                return '配置已更新，原任务可在工作台查看。'
            return answer
        if question.strip() in ('清空上下文','/clear'):
            self.forget()
            return '这段对话的上下文已清空。'
        if self.lane=='skills' and question.strip(' ，、。?？!！') in ('在吗','在么','你好','在不在'):
            return '在的，发个 GitHub 仓库链接给我就行，我先看看里面有哪些技能。'
        now=int(time.time())
        version=(role['id'],role['rev'])
        self.restore(version,question)
        recent=[m for m in self.history if m['version']==version and 0<=now-m['at']<600][-4:]
        if self.lane=='delivery':
            answer=parent.web_meter(role,recent+[dict(text=question)])
        else:
            prompt=question
            if recent:
                history='\n'.join(('你之前说：' if m['role']=='assistant' else '用户之前说：')+m['text'] for m in recent)
                prompt=f'之前的对话仅供参考。\n{history}\n\n用户现在问：{question}'
            answer=parent.dispatch.consult(role,prompt,owner_text=question,repository=self.repository)
        if parent.dispatch.roles().get(self.lane)!=role:
            self.forget()
            return '配置已更新，请重新提问。'
        if self.lane=='skills' and 'github.com/' in question.lower() and self.repository.get('data'):
            data=self.repository['data']
            pin=dict(repository=data['repository'],commit=data['commit'],version=version,until=now+PIN_TTL)
            self.parent.save(self.pin_path,json.dumps(pin))
        if not answer.startswith('本次分析没有返回结果'):
            self.history=(recent+[dict(text=t[:600],role=k,at=now,version=version)
                                  for k,t in [('user',question),('assistant',answer)]])[-4:]
        return answer

    def remove_typing(self,mid,rid):
        for delay in (0,1,4):
            try:
                if delay:
                    time.sleep(delay)
                self.api.cli('im','reactions','delete','--message-id',mid,'--reaction-id',rid,role='bot')
                with self.typing_lock:
                    self.reactions.pop(mid,None)
                    self.parent.save(self.typing_path,json.dumps(self.reactions))
                self.parent.warnings.pop(self.warning+'-cleanup',None)
                return
            except Exception:
                continue
        self.parent.warnings[self.warning+'-cleanup']='专家未能撤掉输入表情。'

    def typing(self,mid,done):
        if done.is_set():
            return
        try:
            result=self.api.cli('im','reactions','create','--message-id',mid,'--data','-',role='bot',
                                stdin=json.dumps(dict(reaction_type=dict(emoji_type='Typing'))))
            rid=result['reaction_id']
            if not isinstance(rid,str) or not rid:
                raise ValueError()
        except Exception:
            self.parent.warnings[self.warning+'-typing']='专家输入表情不可用，请检查机器人权限。'
            return
        try:
            with self.typing_lock:
                self.reactions[mid]=rid
                self.parent.save(self.typing_path,json.dumps(self.reactions))
            self.parent.warnings.pop(self.warning+'-typing',None)
            done.wait(330)
        finally:
            self.remove_typing(mid,rid)

    def receive(self,event):
        mid=event.get('message_id') or event.get('id','')
        if (event.get('type')!=EVENT or event.get('chat_type')!='p2p'
                or event.get('sender_type')!='user' or event.get('sender_id')!=self.row['self']
                or not re.fullmatch(r'om_[a-zA-Z0-9_-]+',mid)):
            return
        age=time.time()-int(event['create_time'])/1000
        if not 0<=age<=900:
            return
        with self.pending_lock:
            if mid in self.seen or mid in self.pending:
                return
            self.verify()
            self.pending.add(mid)
        done=threading.Event()
        try:
            if age<120:
                threading.Thread(target=self.typing,args=(mid,done),daemon=True).start()
            self.incoming.put((mid,event,done))
        except Exception:
            done.set()
            with self.pending_lock:
                self.pending.discard(mid)
            raise

    def reply_one(self):
        mid,event,done=self.incoming.get()
        try:
            self.verify()
            with self.pending_lock:
                self.seen=(self.seen+[mid])[-256:]
                self.parent.save(self.path,json.dumps(self.seen))
            self.reply(mid,event)
        finally:
            done.set()
            with self.pending_lock:
                self.pending.discard(mid)
            self.incoming.task_done()

    def replies(self):
        while True:
            try:
                self.reply_one()
            except Exception:
                self.parent.warnings[self.warning]='专家私聊未处理或回执未确认，请检查绑定和权限。'

    def reply(self,mid,event):
        text=event.get('content') if event.get('message_type') in ('text','post') else ''
        try:
            answer=self.analyze(text.strip() if isinstance(text,str) else '')
        except Exception:
            answer='这次没能完成分析，请检查专家和设备连接。'
        self.verify()
        role=self.parent.dispatch.roles()[self.lane]
        kind,body=self.render(answer,dict(kind='analysis',direct=True,name=role['name'],
                                          native=self.parent.dispatch.native(role)))
        key='ef-'+hashlib.sha256((self.row['app']+mid).encode()).hexdigest()[:32]
        self.api.cli('im','+messages-send','--user-id',self.row['self'],'--msg-type',kind,
                     '--content','-','--idempotency-key',key,role='bot',stdin=json.dumps(body,ensure_ascii=False))
        self.parent.warnings.pop(self.warning,None)

    def run(self):
        threading.Thread(target=self.replies,daemon=True).start()
        backoff=5
        first=True
        while True:
            try:
                self.verify()
                if first:
                    first=False
                    for mid,rid in list(self.reactions.items()):
                        threading.Thread(target=self.remove_typing,args=(mid,rid),daemon=True).start()
                args=['lark-cli','event','consume',EVENT,'--profile',self.profile,'--as','bot','--timeout','12h']
                with subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as proc:
                    for line in proc.stdout:
                        backoff=5
                        try:
                            self.receive(json.loads(line))
                        except Exception:
                            self.parent.warnings[self.warning]='专家私聊未处理或回执未确认，请检查绑定和权限。'
                    if proc.wait():
                        raise ConnectionError()
            except Exception:
                self.parent.warnings[self.warning]='专家机器人连接中断，请检查飞书应用。'
            time.sleep(backoff)
            backoff=min(300,backoff*2)


def start(parent,feishu,render):
    if not parent.dispatch or not parent.dispatch.business:
        return
    try:
        for lane,row in bindings(parent).items():
            direct=Direct(parent,lane,row,feishu,render)
            threading.Thread(target=direct.run,daemon=True).start()
    except Exception:
        parent.warnings['bots']='请检查独立专家机器人配置，原管家仍可使用。'
