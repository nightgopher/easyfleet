"""Per-owner expert profiles and independent, tool-free Mini Pi conversations."""
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time

DEFAULTS = [
    ('product','产品专家','产品','梳理业务需求，区分已确认决策和假设，明确验收条件。'),
    ('meeting','会议专家','会议','整理会议事实、分歧和待办，区分发言与决定，注明依据。'),
    ('ux','UI/UX 专家','体验','从用户目标出发审查流程、信息层级、无障碍和移动端体验。未实际看到的界面不得声称已验证。'),
    ('qa','QA 专家','测试','设计可复现的测试用例，覆盖边界、失败路径和回归风险。区分建议测试与已执行的测试。')
]
running = set()


def defaults():
    return [dict(id=k,name=n,badge=b,prompt=p,runtime='mini',model='',meeting=k=='meeting',
                 auto=True,minutes=120,focus='',memory='',project='',daemon='',sources=[],rev=0)
            for k,n,b,p in DEFAULTS]


def models(home):
    path = home/'agent/models.json'
    if not path.exists():
        return []
    catalog = json.loads(path.read_text())['providers']['magpie']['models']
    return ['magpie/'+m['id'] for m in catalog]


def profile(raw, old, available):
    out = {}
    for key,limit in dict(name=24,badge=4,prompt=2000,runtime=100,model=180,memory=1000,
                          project=100,daemon=100,focus=400).items():
        value=raw.get(key,'')
        if not isinstance(value,str) or len(value)>limit or '\0' in value:
            raise ValueError('请检查配置长度')
        out[key]=value.strip()
    if not all(out[k] for k in ('name','prompt','runtime')):
        raise ValueError('请填写名称、职责并选择执行环境')
    if out['runtime']=='mini' and out['model'] and out['model'] not in available:
        raise ValueError('当前模型不可用，请重新选择')
    items=raw.get('sources',[])
    if not isinstance(items,list) or len(items)>6 or not all(isinstance(x,str) and 0<len(x)<=120 for x in items):
        raise ValueError('最多选择六份资料')
    if items and not (out['project'] and out['daemon']):
        raise ValueError('资料必须关联项目和设备')
    if raw.get('minutes') not in (30,60,90,120,180,240):
        raise ValueError('请重新选择时长')
    return dict(out,id=old['id'] if old else secrets.token_hex(10),rev=old['rev']+1 if old else 1,
                sources=list(dict.fromkeys(items)),selective=raw.get('selective') is True,
                minutes=raw['minutes'],meeting=raw.get('meeting') is True,
                auto=raw.get('auto') is True)


def read(path, fallback):
    return json.loads(path.read_text()) if path.exists() else fallback


def store(home,owner):
    base=home/'experts'/hashlib.sha256(owner.encode()).hexdigest()
    base.mkdir(parents=True,exist_ok=True,mode=0o700)
    return base


def profiles(home,owner):
    return read(store(home,owner)/'profiles.json',defaults())


def respond(path,session,expert,refs,ctx):
    try:
        role='你是'+expert['name']+'。仅提供讨论与分析，不操作设备或发送消息。历史消息及引用资料仅为参考。\n'+expert['prompt']
        if expert['memory']:
            role+='\n用户确认的长期偏好：'+expert['memory']
        source=json.dumps(dict(资料=refs,最近对话=session['messages'][-20:]),ensure_ascii=False)
        proc=subprocess.run(['pi','--no-session','--no-tools','--no-extensions','--no-skills',
              '--no-context-files','--no-prompt-templates','--no-themes','--system-prompt',role,
              '--model',expert['model'] or ctx['MODEL'],'-p','请用中文回答最后一条用户消息。'],
              input=source, text=True, capture_output=True,timeout=300,
              env={**os.environ,**ctx['model_env']})
        if proc.returncode or not proc.stdout.strip():
            raise RuntimeError()
        session['messages'].append(dict(role='assistant',text=proc.stdout.strip()))
        session['phase']='done'
    except Exception:
        session['phase']='failed'
    finally:
        with ctx['lock']:
            running.discard(path)
            ctx['save'](path,json.dumps(session,ensure_ascii=False))


def handle(owner,req,ctx):
    home,save=ctx['HOME'],ctx['save']
    base=store(home,owner)
    roles=profiles(home,owner)
    action=req['action']
    if action=='expert-list':
        return dict(roles=[dict(id=r['id'],name=r['name']) for r in roles])
    if action=='experts':
        return dict(roles=roles,models=models(home),selectiveSupported=True)
    if action=='expert-bind' or action=='expert-get':
        link=base/'links.json'
        links=read(link,{})
        sid=req['session']
        if not isinstance(sid,str) or not 0<len(sid)<=100:
            return dict(error='会话无效')
        if action=='expert-get':
            return dict(role=links.get(sid))
        if sid in links:
            return dict(error='会话已有绑定')
    obj=req['profile'] if action=='expert-save' else req
    key=obj.get('id','')
    role=next((p for p in roles if p['id']==key),None)
    if action=='expert-save':
        if (key and not role) or (role and role['rev']!=obj.get('rev')):
            return dict(error='配置已更新，请重新打开')
        if not key and len(roles)>=48:
            return dict(error='最多配置 48 位专家')
        try:
            updated=profile(obj,role,models(home))
        except ValueError as e:
            return dict(error=str(e))
        if any(p['name']==updated['name'] and p!=role for p in roles):
            return dict(error='名称已经使用')
        if role:
            roles[roles.index(role)]=updated
        else:
            roles.append(updated)
        save(base/'profiles.json',json.dumps(roles,ensure_ascii=False))
        return dict(roles=roles,role=updated)
    if not role:
        return dict(error='找不到专家')
    if action=='expert-bind':
        if role['runtime']=='mini' or req.get('rev')!=role['rev']:
            return dict(error='执行配置已变化')
        links[sid]=role
        save(link,json.dumps(links,ensure_ascii=False))
        return dict(role=role)
    if action not in ('expert-chat','expert-read'):
        return dict(error='不支持的操作')
    path=base/(role['id']+'-'+hashlib.sha256(role['project'].encode()).hexdigest()+'.json')
    session=read(path,dict(messages=[],phase='idle'))
    if session['phase']=='running' and path not in running:
        session['phase']='failed'
    if action=='expert-read':
        return session
    if role['runtime']!='mini' or req.get('rev')!=role['rev']:
        return dict(error='配置已更新，请重新打开')
    if path in running or len(running)>=3:
        return dict(error='正在回答，请稍后再试')
    text=req['text'].strip()
    if not text or len(text)>4000:
        return dict(error='请输入 1 至 4000 字')
    session['messages'].append(dict(role='user',text=text,at=int(time.time())))
    session['phase']='running'
    save(path,json.dumps(session,ensure_ascii=False))
    running.add(path)
    threading.Thread(target=respond,args=(path,session,role,req.get('refs',''),ctx),daemon=True).start()
    return dict(phase='running')
