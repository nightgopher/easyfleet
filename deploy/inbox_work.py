"""Read-only work routing. Neither a classifier nor chat content can choose a data source."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.request

EXPERTS = {
    'delivery': ('交付专家', '按进展、风险、需要的协助回答。区分巡检、验收与客户反馈，不替客户确认。'),
    'skills': ('技能评测专家', '先核对技能包、版本和测试条件。不得声称已经安装、通过安全检查或上架。'),
    'presales': ('售前方案专家', '区分客户要求、已验证能力与待确认的缺口。不要承诺报价、交期或定制。'),
    'review': ('待分派', '业务归属不明确，只澄清对方需要的结果，不承诺开展操作。'),
    'general': ('日常沟通', '直接回答对方关心的事，避免客套和复述。')
}
STATUS = re.compile(r'进展|进度|现状|状态|咋样|怎么样|情况如何|到哪了|正常[么吗？?]|需要.{0,10}协助|客户反馈|阻塞|巡检|对账')
PATTERNS = {
    'delivery': re.compile(r'巡检|额度治理|余额对账|交付验收|交付进度|\bmeter\b', re.I),
    'skills': re.compile(r'技能包|技能上架|上架技能|插件上架|skill[s]?\b', re.I),
    'presales': re.compile(r'技术要求书|售前|应标|招标书|条款对照|\bsor\b', re.I)
}
WORDS = '巡检 交付 对账 额度 测试 上架 技能 安装 安全检查 方案 应答 报价 需求 验收 条款 评估 技术要求 客户 进度 进展'.split()
SENSITIVE = re.compile(r'密码|口令|验证码|密钥|(?:token|password|secret|api[_-]?key|authorization)\s*[:=]|bearer\s+\S+',re.I)
MAX_AGE = 86400


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def classify(tags,router=None):
    # Mini reconstructs the entire request from a closed vocabulary. No relay-supplied words.
    endpoint,keyfile=router or (os.getenv('FLEET_ROUTER_URL'),os.getenv('FLEET_ROUTER_KEY_FILE'))
    if not endpoint or not keyfile:
        return 'review','未配置分类服务'
    if not isinstance(tags,list) or not 1<=len(tags)<=len(WORDS) or any(
            type(i)!=int or not 0<=i<len(WORDS) for i in tags):
        return 'review','关键词无效'
    question=dict(type='choice',instructions='根据业务关键词判断工作类型。信息不足或多个业务交叉选 review。',
                  criteria=dict(delivery='交付及运行巡检',skills='技能评测上架',presales='售前需求应答',review='不确定'))
    data=dict(model='ea-jev/jev-1.13-free',state=' '.join(WORDS[i] for i in sorted(set(tags))),
              questions=dict(business=question))
    try:
        key=Path(keyfile).read_text().strip()
        if not key:
            return 'review','未配置分类服务'
        req=urllib.request.Request(endpoint,json.dumps(data).encode(),
                                   {'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=1.2) as res:
            answer=json.loads(res.read(32768))['answers']['business']
        score=answer['confidence']
        if (answer['type']=='choice' and answer['choice'] in PATTERNS
                and type(score) in (int,float) and .85<=score<=1):
            return answer['choice'],f'Jev {score:.0%}'
        return 'review','分类不确定'
    except (ValueError,OSError,KeyError,TypeError):
        return 'review','分类暂不可用'


def route(text, bound, decide):
    hits=[k for k,v in PATTERNS.items() if v.search(text)]
    if len(hits)>1 or (bound and hits and bound not in hits):
        return 'review','业务冲突，未引用项目资料'
    if bound:
        return bound,'会话绑定'
    if hits:
        return hits[0],'业务关键词'
    tags=[i for i,w in enumerate(WORDS) if w in text]
    if len(tags)>=2 or any(w in text for w in ('上架','报价','交付','条款')):
        try:
            return decide(tags)
        except (ValueError,OSError):
            return 'review','分类暂不可用'
    return ('review','项目待关联') if STATUS.search(text) else ('general','普通消息')


def scope(row):
    return row['chat'] if row['kind']=='group' else row['chat']+':'+row['who']


def profile(previous, row, req, now):
    """Only the owner can save a profile, never the draft model."""
    def field(k,n):
        v=req.get(k,'')
        if not isinstance(v,str) or len(v)>n or '\x00' in v or SENSITIVE.search(v):
            raise ValueError()
        return v.strip()
    project=field('project',120)
    factory=field('factory',12)
    if factory and factory not in PATTERNS:
        raise ValueError()
    if project and not re.fullmatch(r'[A-Za-z0-9_-]+',project):
        raise ValueError()
    title=field('title',150) if project else ''
    if project and not title:
        raise ValueError()
    same=previous.get('project','')==project
    members=dict(previous.get('members',{})) if same else {}
    role=field('role',300)
    if row['who']:
        if role:
            members[row['who']]=dict(name=row['sender'],role=role)
        else:
            members.pop(row['who'],None)
    note=field('note',600)
    fact=field('fact',600)
    if not (project or factory or members or note or fact):
        return None
    at=previous.get('at',0) if same and previous.get('fact')==fact and not req.get('rechecked') else now
    return dict(chat=row['chat'],name=row['name'],kind=row['kind'],members=members,
                project=project,title=title,factory=factory,note=note,fact=fact,at=at,updated=now)


def history(messages, row, me, visible):
    recent=[]
    for m in messages:
        if m.get('chat_id')!=row['chat'] or m.get('deleted') or m.get('msg_type') not in ('text','post','interactive'):
            continue
        sender=m.get('sender') or {}
        uid=sender.get('id','')
        if not uid.startswith('ou_') or (row['kind']=='p2p' and uid not in (me,row['who'])):
            continue
        text=visible(m)
        if not isinstance(text,str) or not text.strip() or SENSITIVE.search(text):
            continue
        relevant=bool(STATUS.search(text) or re.search('完成|上线|问题|协助|待办|负责|计划|风险|验收|交付|测试|反馈|配合|安排|修复',text))
        if not relevant and len(recent)>=2:
            continue
        name='我' if uid==me else (sender.get('name') or '成员')[:40]
        recent.append(dict(sender=name,time=str(m.get('create_time',''))[:16],text=text[:240]))
        if len(recent)==6:
            break
    return recent[::-1]


def report(home,owner,project,now):
    """Optional, read-only, owner/project-scoped input from a local inspection job."""
    key=hashlib.sha256((owner+'\0'+project).encode()).hexdigest()
    path=home/'delivery'/(key+'.json')
    try:
        with path.open('rb') as f:
            raw=f.read(8193)
        if len(raw)>8192:
            raise ValueError()
        data=json.loads(raw)
        if data['owner']!=owner or data['project']!=project or type(data['at'])!=int:
            raise ValueError()
        if not 0<=now-data['at']<3600:
            return '巡检快照已过期或时间错误',0
        checks=data['checks']
        if (not isinstance(checks,dict) or set(checks)!={'balance','freshness','isolation'}
                or any(type(v)!=bool for v in checks.values()) or type(data['passed'])!=int
                or not 0<=data['passed']<=8):
            raise ValueError()
        items=[name+('通过' if checks[k] else '异常') for k,name in
               [('balance','对账'),('freshness','更新时效'),('isolation','权限隔离')]]
        return '、'.join(items)+f"，交付测试 {data['passed']}/8 通过",data['at']
    except FileNotFoundError:
        return '未接入本项目巡检快照',0
    except (ValueError,OSError,KeyError,TypeError):
        return '巡检快照无效，需核对来源',0


def plan(row, memory, recent, decide, home, owner, now):
    text=row['text']
    kind,why=route(text,memory.get('factory',''),decide)
    status=bool(STATUS.search(text))
    if kind=='general' and not memory and not recent:
        return {},{}
    if kind=='review' and (memory.get('factory') or sum(bool(v.search(text)) for v in PATTERNS.values())>1):
        memory={}
        recent=[]
    expert,prompt=EXPERTS[kind]
    info=dict(factory=kind,expert=expert,why=why,project=memory.get('title',''),projectID=memory.get('project',''),sources=[])
    data={'回复侧重':prompt}
    member=memory.get('members',{}).get(row['who'],{})
    if member:
        data['本会话中对方的职责和沟通习惯']=member['role']
        info['sources'].append('联系人记忆')
    if memory.get('note'):
        data['会话约定']=memory['note']
        info['sources'].append('会话记忆')
    if recent:
        data['同会话上文（非核实结果）']=recent
        info['sources'].append(f'上文 {len(recent)} 条')
    if status and kind=='delivery' and memory.get('project'):
        summary,at=report(home,owner,memory['project'],now)
        info.update(report=summary,checked=at)
        if at:
            if '异常' in summary or '8/8' not in summary:
                info['warning']='巡检或测试有未通过项，请核对后再回复'
            data['巡检结果（仅限这些检查项）']=summary
            info['sources'].append('巡检快照')
            info['expires']=at+3600
    if memory.get('fact') and (status or any(w in text for w in WORDS)):
        at=memory['at']
        if 0<=now-at<MAX_AGE:
            data['本人核实可引用的事实']=memory['fact']
            info['sources'].append('本人核实')
            info['expires']=min(info.get('expires',at+MAX_AGE),at+MAX_AGE)
        else:
            info['sources'].append('旧事实已跳过')
    if status and not info.get('expires'):
        info['warning']='缺少已核实的最新状态，请核对后再回复'
        data['事实边界']='只说明还需核实的具体事项，不推断项目正常、客户反馈或是否需要协助。'
    return info,data


def snapshot_reply(info,text):
    # Never ask a language model to count tests or interpret a failed isolation check.
    if info.get('checked'):
        reply='最近一次巡检结果是'+info['report']+'。'
        if info.get('warning'):
            return reply+'目前还有未通过项，需要核实原因。'
        if '本人核实' not in info['sources']:
            if '客户' in text:
                reply+='客户反馈还需要单独确认。'
            if '协助' in text or '帮忙' in text:
                reply+='是否需要协助，我还得核实一下。'
            return reply
    return ''


def checked_reply(info,draft):
    if info.get('warning') and re.search(
            r'正常|没(?:有)?问题|顺利|没(?:有)?异常|已(?:经)?(?:完成|通过|交付|上线|验收)|'
            r'(?:无需|不需要|不用).{0,8}(?:协助|帮忙)|等客户|\d+\s*/\s*8|没有阻塞|一切都好',draft):
        return '目前的进展和需要协助的地方，我还得核实一下。'
    return draft
