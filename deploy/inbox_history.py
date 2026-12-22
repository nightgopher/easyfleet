"""Read-only Feishu group history. Only Mini can select a chat and fetch resources."""
import base64
import io
import json
from pathlib import Path
import re
import tempfile
import time

IMAGE = re.compile(r'!\[Image\]\(img_[\w-]+\)')
REFERENCE = re.compile(r'参考|上面|前面|之前发|刚才发|上文|那[份张]|截图|配图|图片|[两2]页|[Pp][Pp][Tt]')
OLDER = ('更早','再往前','继续往前','上一页','更早的消息','往前翻')
HELP = '可以直接问「某某项目群里谁负责什么」，也可以发「群历史 群名」查看原文，发「更早」翻页，或引用群消息确认卡问「看看上面那两页」。'
ROLES = re.compile(r'分工|职责|各自|负责|牵头|谁来|谁在做|谁做|谁管|谁跟|谁接|谁对接|谁.{0,6}安排|每个人.{0,8}(?:干|做)|任务分配|怎么分配|角色|项目经理')
TOPIC = re.compile(r'进展|进度|现状|什么情况|怎么样|咋样|到哪|最新|最近|讨论|(?:聊|说)了(?:什么|啥)|在聊|在忙|干啥|干什么|结论|定了|决策|待办|风险|下一步|复盘|总结|梳理|安排|背景|来龙去脉|什么事|做什么|提到|决议|谁说|怎么定|有啥|有什么|怎么回事|任务')
ASSIGN = re.compile(r'项目经理|负责|分工|牵头|统筹|负责人|主导|任命|分配|接手|接替|改由|转交|换人|对接人|协助|配合.{0,6}完成')
WORK = re.compile(r'交付|汇报|验收|推进|进展|同步|协调|跟进|整理|合入|任务|计划|测试|方案|POC|验证|结论|排期|安排|落地',re.I)


def subject(text):
    """Return a group hint from the owner's words only, never from message bodies."""
    s=re.sub(r'^(?:所以|对[啦了]|那[么]?|请问|麻烦|你|能不能|帮我|给我|请|再|查一下|查查|看一下|看看|看下|看|说说|梳理一下|总结一下|总结|关于|刚才说的|[，, ])+', '',text)
    m=re.match(r'([^，,。？！?【】「」\n]{0,48}?)(?:那个|这个|的)?(大群|小群|群)',s)
    if not m:
        return '', ''
    hint=m[1].strip()
    if hint in ('这','个','刚才','刚才的','刚刚','上面','刚加的','新加的','该','我们','咱们','之前','之前的','刚才那个','那个','这个'):
        hint=''
    return hint,m[2]


def by_size(api,choices,label):
    # Only an explicit size hint can disambiguate, before reading any messages.
    if label not in ('大群','小群') or not 2<=len(choices)<=5:
        return choices
    try:
        sizes=[]
        for group in choices:
            if not re.fullmatch(r'oc_[\w-]+',group['chat']):
                return choices
            meta=api.cli('api','GET','/open-apis/im/v1/chats/'+group['chat'])
            if meta.get('name')!=group['name'] or int(meta.get('user_count') or 0)<1:
                return choices
            sizes.append((int(meta['user_count']),group))
    except Exception:
        return choices
    sizes.sort(key=lambda pair:pair[0],reverse=label=='大群')
    a,b=sizes[0][0],sizes[1][0]
    return [sizes[0][1]] if max(a,b)>=2*min(a,b) else choices


def page(api, chat, cursor='', size=20, pages=1):
    if not re.fullmatch(r'oc_[\w-]+',chat) or not isinstance(cursor,str) or len(cursor)>4096:
        raise ValueError()
    args=['im','+chat-messages-list','--chat-id',chat,'--order','desc',
          '--page-size',str(size),'--no-reactions']
    if cursor:
        args.append('--page-token='+cursor)
    if pages>1:
        args.extend(['--page-all','--page-limit',str(pages)])
    data=api.cli(*args)
    rows=[]
    for m in data['messages']:
        if m.get('deleted') or m.get('chat_id')!=chat or m.get('msg_type')=='system':
            continue
        kind=m.get('msg_type')
        text=m.get('content') or ''
        if not isinstance(text,str):
            text=''
        images=kind=='image' or (kind=='post' and bool(IMAGE.search(text)))
        if kind=='image':
            text='[图片]'
        elif kind=='post':
            text=IMAGE.sub('[图片]',text)
        elif kind=='file':
            name=re.search(r'name="([^"]+)"',text)
            text='[文件] '+(name[1] if name else '')
        elif kind not in ('text','interactive'):
            text='[其他消息，请在飞书查看]'
        position=str(m.get('message_position',''))
        url=('https://applink.feishu.cn/client/chat/open?openChatId='+chat+'&position='+position
             if position.isdigit() else '')
        sender=(m.get('sender') or {}).get('name') or '未知发送人'
        rows.append(dict(sender=sender[:80],time=str(m.get('create_time',''))[:16],
                         text=text[:1500]+('…' if len(text)>1500 else ''),url=url,
                         mid=m['message_id'],images=images))
    return rows,(data.get('page_token') or '') if data.get('has_more') else ''


def briefing(api,group,question,rows,cursor,roles):
    """Search one chat, keep the raw paging cursor separate, send bounded evidence."""
    if cursor:
        older,_=page(api,group['chat'],cursor,50,10 if roles else 2)
        rows=rows+older
    unique={}
    for row in rows:
        if not re.search(r'密码|口令|验证码|密钥|(?:token|password|secret|api[_-]?key)\s*[:=]',row['text'],re.I):
            unique.setdefault(row['mid'],row)
    usable=list(unique.values())
    candidates=[]
    seen=set()
    for i,r in enumerate(usable):
        text=r['text']
        if text in ('[图片]','[其他消息，请在飞书查看]') or len(text.strip())<2:
            continue
        assign=ASSIGN.search(text)
        score=(14 if roles and assign else 0)+(4 if WORK.search(text) else 0)
        if roles and re.search('将作为|项目经理.{0,6}负责|改由|接替|任命|一起负责',text):
            score+=12
        if roles and '@' in text and re.search('你们|麻烦|辛苦|合入|请.{0,12}(?:整理|确认|跟进)',text):
            score+=10
        if roles and re.search('主讲|分享分工|差旅|预订|会议室|接待|充电器',text):
            score-=32
        if roles and re.search('合入|诊断|项目.{0,10}进度同步|跟我一起|参与|团队分工|验收方案|私有化部署',text):
            score+=7
        if '@' in text:
            score+=3
        if r['sender'] in question:
            score+=5
        if i<12:
            score+=4 if roles else 9
        if roles and r['sender'] not in seen and WORK.search(text):
            score+=6
            seen.add(r['sender'])
        start=max(0,assign.start()-48) if roles and assign else 0
        stop=start+(145 if roles else 320)
        snippet=re.sub(r'https?://\S+', '[链接]',text[start:stop])
        snippet=('…' if start else '')+' '.join(snippet.split())+('…' if len(text)>stop else '')
        candidates.append((score,i,dict(time=r['time'],sender=r['sender'],text=snippet)))
    if not candidates:
        return None
    ranked=sorted(candidates,key=lambda c:-c[0])[:26 if roles else 24]
    evidence=[r for _,_,r in sorted(ranked,key=lambda c:-c[1])]
    return dict(name=group['name'],rows=evidence,
                highlights=[evidence.index(r) for _,_,r in ranked[:6]],
                source=usable[ranked[0][1]]['url'],scanned=len(usable),topic='roles' if roles else 'project')


def for_ocr(path):
    # Private link may be slow. Avoid blocking control traffic with large PNGs.
    if path.stat().st_size<=240_000:
        return path.read_bytes()
    from PIL import Image,ImageOps
    with Image.open(path,formats=('JPEG','PNG','WEBP')) as src:
        if src.width*src.height>24_000_000:
            raise ValueError()
        src.thumbnail((2048,2048))
        image=ImageOps.exif_transpose(src).convert('L')
        out=io.BytesIO()
        image.save(out,'JPEG',quality=87,optimize=True)
        return out.getvalue() if out.tell()<path.stat().st_size else path.read_bytes()


def pictures(api,chat,mid):
    # Never take a resource key from Markdown, the model, or a remote request.
    if not re.fullmatch(r'om_[\w-]+',mid):
        return []
    m=api.cli('api','GET','/open-apis/im/v1/messages/'+mid)['items'][0]
    if m['chat_id']!=chat or m['message_id']!=mid or m.get('deleted'):
        return []
    body=json.loads(m['body']['content'])
    if m['msg_type']=='image':
        nodes=[body]
    elif m['msg_type']=='post':
        nodes=[n for line in body.get('content',[]) for n in line if n.get('tag')=='img']
    else:
        return []
    result=[]
    with tempfile.TemporaryDirectory(dir='/tmp') as folder:
        for idx,node in enumerate(nodes[:2]):
            key=node.get('image_key','')
            if not re.fullmatch(r'img_[\w-]+',key):
                continue
            path=Path(folder)/f'{idx}.png'
            api.cli('im','+messages-resources-download','--message-id',mid,'--type','image',
                    '--file-key',key,'--output',str(path))
            if 0<path.stat().st_size<=4_000_000:
                result.append(base64.b64encode(for_ocr(path)).decode('ascii'))
    return result


def material(api,group,question,anchor=None,rows=None):
    """Never mix different groups. Anchor automatic enrichment before the exact mention."""
    if rows is None:
        rows,_=page(api,group['chat'],size=50)
    if anchor:
        idx=next((i for i,r in enumerate(rows) if r['mid']==anchor['mid']),None)
        if idx is None:
            return None
        rows=rows[idx:]
        question+=' '+anchor.get('text','')
    if not rows:
        return None
    explicit=[r for r in rows if len(r['sender'])>=2 and r['sender'] in question]
    selected=rows[:6 if anchor else 20]
    pics=None
    if REFERENCE.search(question):
        options=[r for r in rows if r['images']]
        named=[r for r in options if r in explicit]
        if named:
            options=named
        elif re.search(r'@\S{2,}',question) and explicit:
            options=[]
        if re.search('两页|2页|两张|2张',question):
            options.sort(key=lambda r:r['text'].count('[图片]')!=2)
        pics=next(iter(options),None)
    if pics and pics not in selected:
        selected.append(pics)
    for r in explicit[:3]:
        if r not in selected:
            selected.append(r)
    evidence=[]
    for r in reversed(selected):
        line=dict(time=r['time'],sender=r['sender'],text=r['text'][:500])
        if r is pics:
            try:
                line['pictures']=pictures(api,group['chat'],r['mid'])
            except Exception:
                line['pictures']=[]
        evidence.append(line)
    return dict(name=group['name'],rows=evidence,source=(pics or rows[0])['url'])


class Groups:
    def __init__(self,api):
        self.api=api
        self.clear()

    def clear(self):
        self.focus=None
        self.until=0
        self.cursor=''
        self.current=''
        self.choices=[]
        self.pending_question=''

    def select(self,text,items,quoted):
        if time.monotonic()>self.until:
            self.clear()
        groups=[r for r in items if r.get('kind')=='group' and r.get('chat')]
        short=text.strip(' \n。？！?!')
        if short in ('退出群历史','清空群历史上下文'):
            self.clear()
            return '已退出群历史。',None
        pick=re.fullmatch(r'(?:选|第)(\d{1,2})(?:个)?',short)
        original=text
        if pick and self.choices and self.pending_question:
            text=self.pending_question
            short=text.strip(' \n。？！?!')
        older=short in OLDER
        if older and (not self.focus or not self.cursor):
            return '没有可继续翻看的记录。'+HELP,None
        command=re.fullmatch(r'(?:查(?:看)?|读(?:取)?|看看)?(?:群历史消息|群历史|历史消息|群消息记录|群聊记录|群聊历史消息|群聊历史|群消息历史|聊天记录)[ ：:]*([^，。！？?]*)',short)
        named=re.search(r'[【「]([^】」]+)[】」]',short)
        natural=re.fullmatch(r'(?:帮我|请)?(?:读一下|看看|查一下|查|看下|总结一下|总结|回顾|读取)?(.{2,60}?)(?:群里|群|的)(?:的)?(?:历史消息|聊天记录|群历史|历史记录|历史|最近的讨论|(?:最近|之前)?(?:聊|说)了什么)',short)
        if natural and natural[1] in ('这个','那个','刚才的','上面那个','新加的','刚加的'):
            natural=None
        known=[r for r in groups if len(r['name'])>=3 and r['name'] in short]
        roles=bool(ROLES.search(short))
        hint,label=subject(short)
        topical=bool(roles or TOPIC.search(short) or
                     (label and not REFERENCE.search(short) and re.search('谁|什么|哪些|啥|怎么|如何|多少|哪天|多久|有没有|了吗|几点',short)))
        # A new group in the question takes priority over a previous conversation.
        if not label and topical and not named and not command:
            names={r['name'] for r in groups if len(r['name'])>=3 and r['name'] in short}
            if len(names)==1:
                hint=next(iter(names))
            elif not names:
                project=re.match(r'(?:你|帮我|看看|所以|请问|说说|那)*([\w.-]{2,24}项目)(?:的|现在|目前|谁|最近|进展|分工|，|,)',short)
                if project and not project[1].endswith(('这个项目','那个项目','当前项目','哪个项目')):
                    hint=project[1]
        ask_history=natural and not re.search('总结|聊了什么|说了什么|回顾',short)
        discuss=bool(not (command or older or ask_history) and topical and
                     (label or named or hint or quoted or (pick and self.pending_question)
                      or (self.focus and (roles or re.search('进展|进度|该项目|这个项目|最新情况|之前的决定',short)))))
        question=bool(REFERENCE.search(short) or re.search('上下文|历史|聊了什么|群里|提到|往前|群消息|聊天记录',short))
        follow=bool(self.focus and re.fullmatch(
            r'(?:那|所以|嗯|好|好的|[，, ])*(?:你觉得|你认为|你看|帮我看看)?'
            r'(?:这个项目|这事|这件事|这个群|现在|目前|情况|进展|进度|接下来|后面|还有什么)*'
            r'(?:怎么样|咋样|如何|怎么看|到哪了|到哪一步|怎么办|怎么做|还有什么问题|风险|问题|建议)'
            r'[了啊呢呀嘛哈吧么 ]*',short))
        if not (discuss or command or natural or older or quoted or (pick and self.choices) or
                (named and (question or '总结' in short)) or question or follow or
                (self.focus and re.search('总结|继续|再看|这群|这个群|谁说|整理|拟稿|怎么回',short))):
            return None,None
        self.api.verify()
        target=None
        anchor=None
        raw=bool(not discuss and (older or command or pick or (natural and not re.search('总结|聊了什么|说了什么|回顾',short))))
        if pick and self.choices:
            if not 1<=int(pick[1])<=len(self.choices):
                return '请选择列表中的群序号。',None
            target=self.choices[int(pick[1])-1]
        elif quoted and not (command or (discuss and (hint or named))):
            anchor=next((r for r in groups if r['id']==quoted),None)
            if not anchor:
                return '这张卡片没有可查看的群记录。'+HELP,None
            target=anchor
        elif command or named or (natural and not (discuss and label)) or (discuss and hint):
            if named or command:
                name=(named or command)[1].strip()
            elif hint and (discuss or (natural and label in ('大群','小群'))):
                name=hint
            else:
                name=natural[1].strip() if natural else hint
            if not name:
                return HELP,None
            data=self.api.cli('im','+chat-list','--types=group','--sort','active_time','--page-size','100',
                              '--page-all','--page-limit','3')
            choices=list({c['chat_id']:dict(name=c['name'],chat=c['chat_id']) for c in data['chats']
                     if c.get('chat_mode')=='group' and name.casefold() in (c.get('name') or '').casefold()}.values())
            exact=[c for c in choices if c['name'].casefold()==name.casefold()]
            choices=by_size(self.api,exact or choices,label if label and not named else '')
            if not choices:
                self.clear()
                return '最近 300 个群中没有匹配的群，请核对群名或引用对应的确认卡。',None
            if len(choices)==1:
                target=choices[0]
        elif known and not older:
            choices=list({r['chat']:r for r in known}.values())
            if len(choices)==1:
                target=choices[0]
        elif self.focus:
            target=self.focus
        elif discuss:
            choices=list({r['chat']:r for r in groups}.values())
            if not choices:
                return '想了解哪个群？请带上群名再问一次。',None
            if len(choices)==1:
                target=choices[0]
        else:
            if not (REFERENCE.search(short) or re.search('群里|群消息|上下文|群历史|聊天记录',short)):
                return None,None
            candidates=[r for r in groups if r['phase']=='ready' and not r['mid'].startswith('new_')]
            exact=[r for r in candidates if r['name'] in text] or [
                r for r in candidates if any(x in text and x in r.get('text','') for x in ('两页','截图','图片','两张','PPT'))]
            if not exact and not re.search('群里|群消息|上下文|群历史|聊天记录|上面|前面|那两页|刚才发|之前发',short):
                return None,None
            choices=list({r['chat']:r for r in reversed(exact or candidates)}.values())
            if not choices:
                return HELP,None
            if len(choices)==1:
                target=anchor=choices[0]
        if not target:
            self.clear()
            self.choices=choices[:8]
            self.pending_question=text if discuss else ''
            self.until=time.monotonic()+600
            return '请回复「选1」这样的序号，或指定完整群名。\n'+'\n'.join(
                f"{i}. {g['name']} · {g['chat'][-6:]}" for i,g in enumerate(self.choices,1)),None
        latest=discuss or (follow and re.search('现在|目前|进展|进度',short))
        token=self.cursor if older else self.current if target is self.focus and not latest else ''
        if anchor and anchor['mid'].startswith('new_'):
            anchor=None
        rows,cursor=page(self.api,target['chat'],token,50 if anchor else 20)
        self.focus=dict(chat=target['chat'],name=target['name'])
        self.current,self.cursor,self.choices=token,cursor,[]
        self.until=time.monotonic()+600
        heading='「'+target['name']+'」'
        self.pending_question=''
        if discuss:
            result=briefing(self.api,target,text,rows,cursor,roles)
            if not result:
                return heading+'没有找到可用于回答的文字记录，请核对群名和历史可见范围。',None
            if original!=text:
                result['question']=text
            return None,result
        if not rows:
            return heading+'本页没有可读消息。'+('回复「更早」继续。' if cursor else '只能读取飞书对你可见的历史。'),None
        if raw:
            lines=[]
            for r in reversed(rows):
                snippet=' '.join(r['text'].split())
                lines.append(f"{r['time'][5:]} {r['sender'][:24]} · {snippet[:140]}"+('…' if len(snippet)>140 else ''))
            return heading+' · 北京时间 · 消息摘录\n'+'\n'.join(lines)+'\n'+('回复「更早」翻页。' if cursor else '已到可见记录开头。')+'回复「总结一下」可总结本页。',None
        result=material(self.api,target,text,anchor,rows)
        if not result:
            return heading+'最近记录里没找到对应的原消息。'+HELP,None
        return None,result
