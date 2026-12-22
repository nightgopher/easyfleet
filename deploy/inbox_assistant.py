"""Mini connector for the bound owner's private bot chat and approval cards."""
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
import queue
import re
import runpy
from pathlib import Path
import subprocess
import threading
import time

URL = 'https://easyfleet.hwj123hwj.asia/#roles/inbox'
base=runpy.run_path(str(Path(__file__).with_name('feishu_inbox.py')))
render=base['outbound']
groups=runpy.run_path(str(Path(__file__).with_name('inbox_history.py')))
FORMATS={'text':'纯文本','post':'富文本','interactive':'飞书卡片','auto':'智能推荐'}
STATES = {
    'ready': ('待确认', 'blue'), 'checking': ('正在核对原消息', 'orange'),
    'sending': ('正在发送', 'orange'), 'sent': ('已发送', 'green'),
    'stale': ('已失效 · 未发送', 'grey'), 'failed': ('未发送', 'red'),
    'uncertain': ('结果未确认 · 请在飞书核对，系统不会重发', 'red'),
    'closed': ('已关闭或已过期', 'grey'),
    'queued': ('正在重新拟稿', 'grey'), 'drafting': ('正在重新拟稿', 'grey'),
}


def clock_text(zone, timestamp, explicit=''):
    zones=[zone,'Asia/Shanghai'] if not explicit else [explicit]
    lines=[]
    for name in dict.fromkeys(zones):
        local=datetime.fromtimestamp(timestamp,ZoneInfo(name))
        label={'Asia/Shanghai':'北京时间','America/Los_Angeles':'美国太平洋时间'}.get(name,name)
        lines.append(f"{label} {local:%Y年%m月%d日} 星期{'一二三四五六日'[local.weekday()]} {local:%H:%M:%S}")
    return '\n'.join(lines)


def clock_request(text):
    text=re.sub(r'\s+','',text).strip('。，、?？!！')
    match=re.fullmatch(r'(?:请问|告诉我|你知道)?(?:现在|今天|当前)?(北京时间|北京|中国|美国西海岸|美西|洛杉矶|美国太平洋时间)?(?:现在|今天|当前)?(?:是)?(几点(?:钟)?|什么时候|什么时间|几月几[日号]|几号|星期几|周几|时间|日期|哪一天|多少点|什么日期)?(?:了|啊|呢|呀|吗)*',text)
    if not match or not (match[2] or match[1] in ('北京时间','美国太平洋时间')):
        return None
    if not match[1]:
        return ''
    return 'Asia/Shanghai' if match[1] in ('北京时间','北京','中国') else 'America/Los_Angeles'


def question_text(message):
    """Read one visible representation only. Never fetch linked content or media."""
    kind=message.get('msg_type')
    if kind not in ('text','post'):
        return ''
    try:
        body=json.loads(message['body']['content'])
        if kind=='text':
            return body['text'].strip()
        if 'content' not in body:
            body=next(body[lang] for lang in ('zh_cn','en_us','ja_jp') if lang in body)
        lines=[body.get('title','')]
        for paragraph in body['content']:
            parts=[]
            for node in paragraph:
                tag=node.get('tag')
                if tag in ('text','code_block','code'):
                    parts.append(node['text'])
                elif tag=='a':
                    parts.append(node.get('text') or node['href'])
                elif tag=='at':
                    parts.append('@'+node['user_name'])
                elif tag=='emotion':
                    continue
                else:
                    return ''
            lines.append(''.join(parts))
        return '\n'.join(lines).strip()
    except (ValueError,KeyError,TypeError,AttributeError,StopIteration):
        return ''


def plain(s):
    return dict(tag='plain_text',content=s)


def readable(text):
    # Normalize generated prose, not the raw group transcript.
    text=re.sub(r'(?m)^#{1,6}\s+','',text)
    text=re.sub(r'\*\*([^\n*]+)\*\*',r'\1',text)
    text=re.sub(r'(?m)^\s*[-*]\s+','• ',text)
    text=re.sub(r'(?<=确认)，(?:都)?还?是 *ready *状态','',text)
    text=re.sub(r'(?<![a-zA-Z0-9_])ready *状态','待确认',text)
    return re.sub(r'(?<=状态) *[：为]? *ready\b','为待确认',text)


def private_query(api,text,items,quoted):
    """Read the named peer's recent incoming messages, independent of draft eligibility."""
    contacts=[r for r in items if r.get('kind')=='p2p' and not r['mid'].startswith('new_')]
    anchor=next((r for r in contacts if quoted and r['id']==quoted),None)
    if quoted and not anchor:
        return None
    direct=re.search(r'私聊|私发|单聊|私信|发给我|给我发|发我的|发来的',text)
    if not anchor and (not direct and ('群' in text or not re.search('卡片|来信|发的消息',text))):
        return None
    if not anchor and not re.search('看|读|说|评价|分析|意见|内容|消息|卡片|回[复答]|提到|意思|问题|建议|怎么',text):
        return None
    if not anchor and not direct and not re.search('发的卡片|发的消息|的来信|的那张卡片',text) and not any(len(r['name'])>=2 and r['name'] in text for r in contacts):
        return None
    # Resolve against Feishu's current p2p directory, not model output or the last group.
    peers=[p for p in base['targets'](api) if p['kind']=='p2p']
    if anchor:
        matches=[p for p in peers if p['chat']==anchor['chat'] and p['who']==anchor['who']]
    else:
        matches=[p for p in peers if len(p['name'])>=2 and p['name'] in text]
    if not matches:
        if anchor or re.search('私聊|私发|单聊|私信',text):
            return '最近会话中没有匹配到这位联系人。请写全飞书姓名，或引用对应的私聊草稿卡。'
        return None
    if len(matches)!=1:
        return '匹配到多位联系人，请引用对应的私聊草稿卡，避免查看错误会话。'
    peer=matches[0]
    data=api.cli('im','+chat-messages-list','--chat-id',peer['chat'],'--order','desc',
                 '--page-size','30','--no-reactions')
    only_card='卡片' in text
    rows=[]
    for m in data['messages']:
        if (m.get('deleted') or m.get('chat_id')!=peer['chat'] or
                (m.get('sender') or {}).get('id')!=peer['who'] or
                (anchor and m.get('message_id')!=anchor['mid'])):
            continue
        card=m.get('msg_type')=='interactive'
        if only_card and not card and not anchor:
            continue
        if rows and ('最新' in text or '最后一条' in text or len(rows)>=4):
            break
        stamp=str(m.get('create_time',''))[:16]
        if rows:
            try:
                gap=datetime.fromisoformat(rows[0]['time'])-datetime.fromisoformat(stamp)
                if not 0<=gap.total_seconds()<=3600:
                    break
            except ValueError:
                break
        body=base['visible_message'](m)
        if not body:
            if rows:
                break
            return '找到了这条私聊，但没有可读取的文字。图片、附件或受限卡片请在飞书查看。'
        rows.append(dict(time=stamp,text=body[:6000]+('…（已截断）' if len(body)>6000 else ''),card=card))
        if card or anchor:
            break
    if not rows:
        return '该私聊最近 30 条中没有找到对应的可见来信。已撤回的消息不会读取。'
    # Keep full card text when a colleague adds short clarifications after it.
    if len(rows)>1 and not rows[-1]['card']:
        rows=rows[:1]
    if len(rows)>1:
        for r in rows[:-1]:
            if len(r['text'])>1000:
                r['text']=r['text'][:1000]+'…（已截断）'
    return dict(name=peer['name'],rows=rows[::-1])


def owner_payload(answer,info):
    """Private, read-only cards. Neither model text nor history creates actions."""
    kind=info.get('kind','')
    if not kind and ('~~~' in answer or chr(96)*3 in answer):
        return 'text',dict(text=answer)
    text=answer if kind in ('history','pending') else readable(answer)
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    if not lines or (not kind and len(text)<=100 and len(lines)<=2):
        return 'text',dict(text=text)

    def block(content,color='default',size='normal'):
        return dict(tag='div',text=dict(plain(content),text_color=color,text_size=size))
    def section(title,body):
        if title and re.fullmatch(r'[^\W_](?:[^\W_]|[·（） 、，.／-]){0,47}',title):
            parts.append(dict(tag='markdown',content='**'+title+'**'))
        elif title:
            parts.append(block(title,'blue'))
        if body:
            parts.append(block(body))
    def folded(label,children):
        return dict(tag='collapsible_panel',expanded=False,header=dict(title=plain(label)),elements=children)

    parts=[]
    header=dict(template='blue',title=plain('消息摘要'))
    if kind=='history':
        header.update(title=plain(info['name']),subtitle=plain('群消息摘录 · 北京时间'))
        entries=lines[1:-1]
        if len(entries)>4:
            parts.append(folded(f'更早的 {len(entries)-4} 条摘录',[block('\n\n'.join(entries[:-4]))]))
        for line in entries[-4:]:
            label,_,body=line.partition(' · ')
            parts.extend([block(label,'grey','notation'),block(body)] if body else [block(line)])
        parts.extend([dict(tag='hr'),block(lines[-1],'grey','notation')])
    elif kind=='pending':
        header.update(title=plain(f"{info['count']} 条草稿待确认"),template='orange',
                      subtitle=plain('仅供查看 · 请在原确认卡或收件箱操作'))
        for target,excerpt in info['rows']:
            if parts:
                parts.append(dict(tag='hr'))
            section(target,excerpt)
        for note in info['notes']:
            parts.append(block(note,'grey','notation'))
        parts.append(dict(tag='button',text=plain('打开收件箱'),behaviors=[dict(type='open_url',default_url=URL)]))
    else:
        if kind=='private':
            header.update(title=plain(info['name']+' · 私聊来信'),subtitle=plain(info['subtitle']))
        if kind=='group':
            group=info['name']
            header.update(title=plain(group+' · 讨论摘要'))
            prefix='「'+group+'」· '
            if lines[0].startswith(prefix):
                header['subtitle']=plain(lines.pop(0)[len(prefix):]+' · 北京时间')
            if lines and lines[-1]==info.get('source'):
                lines.pop()
        if lines:
            lead=lines.pop(0)
            if len(lead)>140:
                first=re.search(r'[。！？]',lead)
                if first and first.end()<len(lead):
                    lines.insert(0,lead[first.end():].strip())
                    lead=lead[:first.end()]
            parts.append(block(lead))
        if lines:
            parts.append(dict(tag='hr'))
        visible=3 if len(lines)>4 else len(lines)
        for line in lines[:visible]:
            match=re.fullmatch(r'(?:\d+[.、]\s*|• )?([^：\n]{2,35})：\s*(.+)',line)
            if match:
                section(*match.groups())
            else:
                parts.append(block(line))
        if len(lines)>visible:
            parts.append(folded('展开更多详情',[block('\n\n'.join(lines[visible:]))]))
        if kind=='private':
            for row in info.get('originals',[]):
                label='展开卡片文字' if row['card'] else '展开来信文字'
                parts.append(folded(label+' · '+row['time'][5:],[
                    block(row['text'][i:i+1200]) for i in range(0,len(row['text']),1200)]))
        source=info.get('source','')
        if kind=='group' and re.fullmatch(r'https://applink\.feishu\.cn/client/chat/open\?openChatId=oc_[\w-]+&position=\d+',source):
            parts.append(dict(tag='button',text=plain('查看群内原消息'),
                              behaviors=[dict(type='open_url',default_url=source)]))
    if not parts:
        return 'text',dict(text=text)
    return 'interactive',{'schema':'2.0','config':{'enable_forward':False},
                          'header':header,'body':{'elements':parts}}


def signature(row):
    # Bind exactly what was shown, including original message and revision.
    fields = ('id','mid','chat','who','kind','name','sender','text','draft','token')
    return hashlib.sha256(json.dumps([row[k] for k in fields]+[row.get('format','text'),row.get('identity','user')]).encode()).hexdigest()


def card(row, warning=''):
    phase=row['phase']
    title,color=STATES[phase]
    elements=[]
    def line(s):
        elements.append(dict(tag='div',text=plain(s)))
    if row.get('name'):
        group=row['kind']=='group'
        line(('群聊 · '+row['name']+' · '+row['sender']) if group else '私聊 · '+row['name'])
        text=row.get('text','')
        line(('发信要点\n' if row['mid'].startswith('new_') else '来信\n')+text[:450]+('…' if len(text)>450 else ''))
        if row.get('draft'):
            line(('回复草稿' if phase=='ready' else '回复内容')+'\n'+row['draft'])
    if row.get('reason'):
        line(row['reason'])
    if warning:
        line(warning)
        color='red'
    actions=[]
    if phase=='ready':
        choice=row.get('format','text')
        kind,body=render(choice,row['draft'])
        target='助手机器人' if row.get('identity')=='bot' else '本人账号'
        if row.get('identity')=='bot' and not group:
            target+='（对方会收到机器人私信）'
        line(target+' · '+('智能推荐 → ' if choice=='auto' else '')+FORMATS[kind])
        if kind=='interactive':
            line('卡片标题 · '+body['header']['title']['content'])
        choices=[]
        for fmt in FORMATS:
            if fmt!=choice:
                choices.append(dict(tag='button',text=plain('改为'+FORMATS[fmt]),type='default',
                                    value=dict(inbox=row['id'],revision=signature(row),op='style',format=fmt)))
        elements.append(dict(tag='action',actions=choices))
        for op,label,style in [('confirm','确认发送到群' if group else '确认发送','primary'),
                               ('dismiss','不用回复','default')]:
            actions.append(dict(tag='button',text=plain(label),type=style,
                                value=dict(inbox=row['id'],revision=signature(row),op=op)))
    actions.append(dict(tag='button',text=plain('打开收件箱'),url=URL))
    elements.append(dict(tag='action',actions=actions))
    return dict(header=dict(title=plain('EasyFleet · '+title),template=color),elements=elements)


class Assistant:
    def __init__(self,relay,home,save):
        self.relay,self.api,self.cfg=relay,relay.api,relay.cfg
        self.save=save
        tz=home/'owner-timezone'
        self.zone=tz.read_text().strip() if tz.exists() else 'Asia/Shanghai'
        try:
            ZoneInfo(self.zone)
        except (ValueError, KeyError):
            self.zone='Asia/Shanghai'
        self.path=home/('bot-'+hashlib.sha256(json.dumps(
            [self.cfg[k] for k in ('owner','app','self')]).encode()).hexdigest()+'.json')
        self.state=json.loads(self.path.read_text()) if self.path.exists() else dict(
            cards={},cursor=int(time.time()*1000),seen=[])
        self.flush()
        self.lock=threading.RLock()
        self.history=[]
        self.groups=groups['Groups'](self.api)
        self.warnings={}
        self.refresh=threading.Event()
        self.wake=threading.Event()
        self.incoming=queue.Queue(maxsize=12)
        self.pending={}
        self.epoch=0

    def flush(self):
        self.save(self.path,json.dumps(self.state))

    def notice(self):
        return ' '.join(self.warnings.copy().values())

    def snapshot(self,action='inbox-list',**kw):
        data=self.relay.handle(self.cfg['owner'],dict(action=action,**kw))
        if data.get('error'):
            raise ConnectionError()
        return data

    def bind(self):
        self.api.verify()
        bot=self.api.cli('api','GET','/open-apis/bot/v3/info',role='bot')
        if not bot.get('open_id') or bot['app_name']!=self.cfg['appName']:
            raise ValueError()
        chats=self.api.cli('im','+chat-list','--types=p2p','--sort','active_time','--page-size','100')
        chat=next((c['chat_id'] for c in chats['chats']
                   if c.get('p2p_target_type')=='bot' and c.get('p2p_target_id')==bot['open_id']), None)
        with self.lock:
            if chat:
                self.state.update(chat=chat,bot=bot['open_id'])
                self.flush()
            if self.state.get('bot')!=bot['open_id']:
                raise ValueError()
            return self.state['chat']

    def send(self,kind,content,key):
        # No recipient parameter is accepted from a model, callback or worker.
        self.api.verify()
        result=self.api.cli('im','+messages-send','--user-id',self.cfg['self'],
                            '--msg-type',kind,'--content','-','--idempotency-key',key,
                            role='bot',stdin=json.dumps(content,ensure_ascii=False))
        return result['message_id']

    def patch(self,mid,body):
        if not re.fullmatch('om_[a-zA-Z0-9_-]+',mid):
            raise ValueError()
        self.api.cli('api','PATCH','/open-apis/im/v1/messages/'+mid,'--data','-',role='bot',
                     stdin=json.dumps(dict(content=json.dumps(body,ensure_ascii=False))))

    def sync(self):
        with self.lock:
            snap=self.snapshot()
            rows={r['id']:r for r in snap['items']}
            cards=self.state['cards']
            errors=False
            for rid in list(cards):
                if rid not in rows:
                    try:
                        if cards[rid]['mid']:
                            self.patch(cards[rid]['mid'],card(dict(phase='closed')))
                    except Exception:
                        errors=True
                    del cards[rid]
                    self.flush()
            for rid,r in rows.items():
                try:
                    self.sync_row(rid,r)
                except Exception:
                    errors=True
            if errors:
                raise ConnectionError()

    def sync_row(self,rid,r):
        cards=self.state['cards']
        old=cards.get(rid)
        ready=r['phase']=='ready'
        if not old and not ready:
            return
        revision=signature(r) if ready else ''
        if old and (old['phase'],old['revision'])==(r['phase'],revision):
            return
        if old and old.get('attempt',0)>time.time()-60:
            raise ConnectionError()
        body=card(r)
        if old and old.get('mid'):
            mid=old['mid']
            old['attempt']=time.time()
            self.patch(mid,body)
        else:
            # One delivery attempt per revision even if the CLI loses the receipt.
            if old and old.get('pending')==revision:
                raise ConnectionError()
            if not ready:
                del cards[rid]
                self.flush()
                return
            cards[rid]=dict(phase='pending',revision='',pending=revision,mid='')
            self.flush()
            mid=self.send('interactive',body,'ef-card-'+revision[:32])
        cards[rid]=dict(phase=r['phase'],revision=revision,mid=mid)
        self.flush()

    def click(self,event):
        if event.get('type')!='card.action.trigger' or event.get('operator_id')!=self.cfg['self']:
            return
        value=json.loads(event['action_value'])
        rid,op=value.get('inbox'),value.get('op')
        if op not in ('confirm','dismiss','style') or not rid:
            return
        with self.lock:
            rec=self.state['cards'].get(rid)
            if not rec or rec['mid']!=event.get('message_id') or rec['phase']!='ready' or rec['revision']!=value.get('revision'):
                return
            try:
                snap=self.snapshot()
                r=next((i for i in snap['items'] if i['id']==rid),None)
                if not snap['enabled'] or not r or r['phase']!='ready' or signature(r)!=rec['revision']:
                    return
                options=dict(format=r.get('format','text'),identity=r.get('identity','user'))
                if op=='style':
                    if value.get('format') not in FORMATS:
                        return
                    self.snapshot('inbox-style',id=rid,token=r['token'],text=r['draft'],
                                  format=value['format'],identity=options['identity'])
                    return
                # Disable buttons before dispatch. Never retry an ambiguous confirmation.
                self.patch(rec['mid'],card(dict(r,phase='checking' if op=='confirm' else 'closed')))
                rec.update(phase='checking' if op=='confirm' else 'closed',revision='')
                self.flush()
                self.snapshot('inbox-'+op,id=rid,token=r['token'],text=r['draft'],**options)
            except Exception:
                rec.update(phase='unknown',revision='')
                self.flush()
                self.patch(rec['mid'],card(dict(phase='uncertain'),'未取得确认结果，请刷新收件箱核对。'))
            finally:
                self.refresh.set()

    def received(self,event):
        # Events are wakeups only. Read the original in the verified owner DM.
        if (event.get('type')=='im.message.receive_v1' and event.get('chat_type')=='p2p'
                and event.get('sender_type')=='user' and event.get('sender_id')==self.cfg['self']
                and event.get('chat_id') and event['chat_id']==self.state.get('chat')):
            self.wake.set()

    def callbacks(self,key='card.action.trigger'):
        dm=key=='im.message.receive_v1'
        warning='dm-events' if dm else 'events'
        while True:
            try:
                with subprocess.Popen(['lark-cli','event','consume',key,'--as','bot',
                                       '--profile',self.cfg['profile'],'--timeout','12h'],
                                      stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as proc:
                    self.warnings.pop(warning,None)
                    for line in proc.stdout:
                        try:
                            (self.received if dm else self.click)(json.loads(line))
                        except Exception:
                            (self.wake if dm else self.refresh).set()
            except Exception:
                pass
            self.warnings[warning]=('私聊实时通知中断，正在轮询。' if dm else '飞书按钮连接中断，请在工作台确认。')
            time.sleep(4)

    def answer(self,text,snap,quoted=None,info=None):
        if info is None:
            info={}
        if not snap['enabled']:
            return '消息助手已暂停。请到工作台开启。'
        request=clock_request(text)
        if request is not None:
            return clock_text(self.zone,time.time(),request)
        short=text.strip(' \n，、。?？!！').lower()
        if short in ('好','好的','好嘞','收到','明白','谢谢','ok','行','嗯','嗯嗯'):
            return '好的，有需要随时找我。'
        if short in ('待处理','待确认','待回复','有哪些消息需要我回复','现在有哪些消息需要我回复',
                     '目前有哪些消息需要我回复','我有哪些消息需要回复','还有哪些消息没回','谁的消息待我确认'):
            items=snap.get('items',[])
            ready=[r for r in items if r['phase']=='ready']
            lines=[f"当前有 {len(ready)} 条草稿待确认。"]
            previews=[]
            for r in ready[:10]:
                target=r['name'] if r['kind']=='p2p' else r['name']+' · '+r['sender']
                lines.append('· '+target[:70])
                excerpt=' '.join(r.get('draft','').split())
                previews.append((target[:70],excerpt[:96]+('…' if len(excerpt)>96 else '')))
            other=sum(r['phase'] in ('failed','drafting','queued') for r in items)
            if other:
                lines.append(f"另有 {other} 条正在拟稿或需要检查，请查看收件箱。")
            unknown=sum(r['phase']=='uncertain' for r in items)
            if unknown:
                lines.append(f"历史记录中有 {unknown} 条发送结果未确认，请在飞书核对，避免重复回复。")
            if previews:
                info.update(kind='pending',rows=previews,count=len(ready),notes=lines[1+len(previews):])
                if len(ready)>len(previews):
                    info['notes'].insert(0,'更多草稿请到收件箱查看。')
            return '\n'.join(lines)
        if text.strip(' \n，、。?？!！') in ('在吗','在么','你好','在不在','帮助','状态'):
            return f"在的。当前有 {snap['count']} 条草稿待确认。"+('\n'+groups['HELP'] if short=='帮助' else '')
        if len(text)>4000:
            return '这条消息比较长，请分段发给我。'
        if self.history and time.time()-self.history[-1][0]>1800:
            self.history.clear()
        try:
            private=private_query(self.api,text,snap.get('items',[]),quoted)
        except Exception as exc:
            return '未能读取私聊原文。'+base['describe'](exc)
        if private:
            self.groups.clear()
            if isinstance(private,str):
                return private
            parts=[r['time'][5:]+(' 卡片' if r['card'] else ' 来信') for r in private['rows']]
            info.update(kind='private',name=private['name'],subtitle=' · '.join(parts)+' · 北京时间',
                        originals=private['rows'])
            if re.search('原文|原消息|全文|完整内容|卡片内容|读一下|能看到吗|看得到吗',text) and not re.search('评价|建议|分析|总结|怎么|如何',text):
                return '已读取来信文字，展开可查看。图片、附件和链接内容未读取。'
            return self.snapshot('owner-chat',question=text,private=private)['answer']
        try:
            reply,context=self.groups.select(text,snap.get('items',[]),quoted)
        except Exception as exc:
            self.groups.clear()
            return '未能读取群历史。'+base['describe'](exc)+'。请检查群成员身份和历史可见范围。'
        if reply:
            if self.groups.focus and ' · 北京时间 · 消息摘录\n' in reply:
                info.update(kind='history',name=self.groups.focus['name'])
            return reply
        if context:
            data=self.snapshot('owner-chat',question=context.pop('question',text),clock=clock_text(self.zone,time.time()),zone=self.zone,group=context)
            info.update(kind='group',name=context['name'],source=context.get('source',''))
            return data['answer']
        data=self.snapshot('owner-chat',question=text,clock=clock_text(self.zone,time.time()),zone=self.zone,history=[i[1:] for i in self.history])
        answer=data['answer']
        self.history=(self.history+[(time.time(),text[:800],answer[:800])])[-4:]
        return answer

    def remove_typing(self,mid,rid):
        for delay in (0,1,4):
            try:
                if delay:
                    time.sleep(delay)
                self.api.cli('im','reactions','delete','--message-id',mid,'--reaction-id',rid,role='bot')
                with self.lock:
                    self.state['typing'].pop(mid,None)
                    self.flush()
                return
            except Exception:
                continue
        self.warnings['typing']='未能撤掉输入表情，回复功能仍可用。'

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
            self.warnings['typing']='输入表情不可用，请检查机器人表情权限。回复功能仍可用。'
            return
        try:
            with self.lock:
                self.state.setdefault('typing',{})[mid]=rid
                self.flush()
            self.warnings.pop('typing',None)
            done.wait(180)
        finally:
            self.remove_typing(mid,rid)

    def read(self,chat):
        start=max(int(time.time()-900),self.state['cursor']//1000-10)
        params=dict(container_id_type='chat',container_id=chat,start_time=str(start),
                    sort_type='ByCreateTimeAsc',page_size=50)
        data=self.api.cli('api','GET','/open-apis/im/v1/messages','--params',json.dumps(params))
        for m in data.get('items',[]):
            mid=m['message_id']
            if (not re.fullmatch('om_[a-zA-Z0-9_-]+',mid) or m['chat_id']!=chat
                    or m.get('deleted') or m['sender'].get('sender_type')!='user'
                    or m['sender'].get('id')!=self.cfg['self']):
                continue
            ts=int(m['create_time'])
            with self.lock:
                if ts<self.state['cursor'] or mid in self.state['seen'] or mid in self.pending:
                    continue
                if self.incoming.full():
                    break
                done=threading.Event()
                self.pending[mid]=done
                if abs(time.time()-ts/1000)<120:
                    threading.Thread(target=self.typing,args=(mid,done),daemon=True).start()
                self.incoming.put_nowait((m,done,self.epoch))

    def reply_one(self):
        m,done,epoch=self.incoming.get()
        mid=m['message_id']
        try:
            with self.lock:
                if epoch!=self.epoch:
                    return
                self.state.update(cursor=max(self.state['cursor'],int(m['create_time'])),
                                  seen=(self.state['seen']+[mid])[-100:])
                self.flush()
            question=question_text(m)
            info={}
            try:
                snap=self.snapshot()
                if not snap['enabled']:
                    self.history.clear()
                    self.groups.clear()
                    return
                with self.lock:
                    quoted=next((rid for rid,rec in self.state['cards'].items()
                                 if m.get('parent_id') and rec.get('mid')==m['parent_id']),None)
                answer=(self.answer(question,snap,quoted,info) if question else
                        '我收到了这条消息，但暂时无法完整读取。请用文字或纯文字的富文本发给我，图片、语音和文件可以先描述一下重点。')
            except Exception:
                answer='暂时连不上 Alice 或拟答服务，请稍后再试。未向同事发送消息。'
            if epoch==self.epoch:
                kind,body=owner_payload(answer,info)
                key='ef-dm-'+hashlib.sha256(mid.encode()).hexdigest()[:32]
                try:
                    self.send(kind,body,key)
                except ValueError as exc:
                    # Only an explicit content rejection is safe to fall back from.
                    if kind!='interactive' or getattr(exc,'uncertain',True) or '错误码 230099）' not in str(exc):
                        raise
                    self.send('text',dict(text=readable(answer)),key+'-t')
                self.warnings.pop('dm-send',None)
        except Exception:
            self.warnings['dm-send']='私聊回复未确认送达，请核对飞书。'
        finally:
            done.set()
            with self.lock:
                self.pending.pop(mid,None)
                if epoch!=self.epoch:
                    self.history.clear()
                    self.groups.clear()
            self.incoming.task_done()

    def replies(self):
        while True:
            self.reply_one()

    def messages(self):
        while True:
            try:
                chat=self.bind()
                with self.lock:
                    leftovers=[(mid,rid) for mid,rid in self.state.get('typing',{}).items()
                               if mid not in self.pending]
                for mid,rid in leftovers:
                    self.remove_typing(mid,rid)
                while True:
                    notified=self.wake.is_set()
                    self.wake.clear()
                    if self.snapshot()['enabled']:
                        self.read(chat)
                    else:
                        with self.lock:
                            self.epoch+=1
                            for done in self.pending.values():
                                done.set()
                            if not self.pending:
                                self.history.clear()
                                self.groups.clear()
                            self.state['cursor']=int(time.time()*1000)
                    self.warnings.pop('chat',None)
                    # A push may precede visibility in the history API.
                    self.wake.wait(1 if notified else 7)
            except Exception:
                self.warnings['chat']='助手私聊暂不可用，请核对飞书授权和机器人会话。'
                time.sleep(15)

    def cards(self):
        while True:
            self.refresh.clear()
            try:
                self.sync()
                self.warnings.pop('card',None)
            except Exception:
                self.warnings['card']='确认卡片同步失败，请在工作台核对。'
            self.refresh.wait(3)

    def start(self):
        for target in (self.messages,self.replies,self.cards,self.callbacks):
            threading.Thread(target=target,daemon=True).start()
        threading.Thread(target=self.callbacks,args=('im.message.receive_v1',),daemon=True).start()
