"""Read public GitHub skill documentation from one explicit owner URL. No clone or execution."""
import concurrent.futures
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# Do not interpret arbitrary URLs, embedded redirects or git credentials.
LINK = re.compile(r'(?<![a-z0-9_./?=&:%@-])https://github\.com/([a-z0-9-]{1,39})/'
                  r'([a-z0-9_.-]{1,100})/?(?=$|[\s，。！？、；）】>)]|[\u4e00-\u9fff])',re.I|re.ASCII)
MARKETS = {'marketplace.json','.claude-plugin/marketplace.json','.agents/plugins/marketplace.json'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def read(url,deadline,limit,accept='application/vnd.github+json'):
    left=deadline-time.monotonic()
    if left<=0:
        raise TimeoutError()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    req=urllib.request.Request(url,headers={'Accept':accept,'User-Agent':'EasyFleet-Skill-Review'})
    with opener.open(req,timeout=min(left,5)) as response:
        data=response.read(limit+1)
        if len(data)>limit:
            raise OverflowError()
        return data


def metadata(repo,commit,path,deadline,sensitive):
    url='https://raw.githubusercontent.com/'+repo+'/'+commit+'/'+urllib.parse.quote(path)
    entry={'path':path}
    try:
        text=read(url,deadline,256*1024,'text/plain').decode('utf-8-sig')
        if path.endswith('.json'):
            doc=json.loads(text)
            if path in MARKETS:
                plugins=doc.get('plugins')
                if isinstance(plugins,list):
                    entry['pluginCount']=len(plugins)
            else:
                deps=doc.get('dependencies',{})
                scripts=doc.get('scripts',{})
                if isinstance(deps,dict) and isinstance(scripts,dict):
                    entry['dependencyCount']=len(deps)
                    entry['dependencies']=[d for d in list(deps)[:24] if re.fullmatch('[a-zA-Z0-9@./_-]{1,55}',d)]
                    entry['installHooks']=sorted(set(scripts)&{'install','preinstall','postinstall','prepare'})
            entry['read']=True
            return entry
        entry['bytes']=len(text.encode())
        header=re.match(r'^---\r?\n(.{1,8192}?)\r?\n---(?:\r?\n|$)',text,re.S)
        if header:
            for key,value in re.findall(r'^(name|description|license|compatibility):[ \t]*([^\r\n]+)',header[1],re.M):
                value=value.strip(" \t'\"")
                if value and value not in ('|','>','>-','|-') and not sensitive.search(value):
                    entry[key]=value[:260]
        body=text[header.end():] if header else text
        entry['body']='\n'.join(line for line in body.splitlines()
                              if not sensitive.search(line) and '\x00' not in line)
        entry['read']=True
    except (OSError,OverflowError,ValueError,AttributeError,RecursionError):
        entry['read']=False
    return entry


def inspect(repo,sensitive,commit=None):
    deadline=time.monotonic()+10
    api='https://api.github.com/repos/'+repo
    if commit is None:
        commit=read(api+'/commits/HEAD',deadline,80,'application/vnd.github.sha').decode().strip()
    if not re.fullmatch('[0-9a-f]{40}',commit):
        raise ValueError()
    tree=json.loads(read(api+'/git/trees/'+commit+'?recursive=1',deadline,3000000))
    files={i['path'] for i in tree['tree'] if i['type']=='blob' and i.get('mode') in ('100644','100755')}
    paths=sorted(p for p in files if p.split('/')[-1]=='SKILL.md')
    def safe(p):
        return (len(p)<=180 and not set(p.split('/')) & {'','.','..'} and
                re.fullmatch(r'[\w./ -]+',p) and not sensitive.search(p))
    selected=[p for p in paths if safe(p)][:4]
    manifests=sorted(files & MARKETS)
    packages=sorted(p for p in files if p.split('/')[-1]=='package.json' and safe(p))
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        rows=list(pool.map(lambda p:metadata(repo,commit,p,deadline,sensitive),
                           selected+manifests+packages[:2]))
        docs=[]
        for item in rows[:len(selected)]:
            folder=item['path'][:-len('SKILL.md')]
            for filename in ('references/tools.md','requirements.txt','pyproject.toml','references/setup.md','README.md'):
                path=folder+filename
                if path in files and safe(path) and (not filename.startswith('references/') or filename in item.get('body','')):
                    docs.append(path)
                    break
        extra=list(pool.map(lambda p:metadata(repo,commit,p,deadline,sensitive),docs))
    return dict(repository=repo,commit=commit,docs=extra,partial=bool(tree['truncated']),count=len(paths),
                skills=rows[:len(selected)],manifests=manifests,packageCount=len(packages),
                licenseFile=bool(files & {'LICENSE','LICENSE.md','LICENSE.txt'}),
                checks=rows[len(selected):])


def summary(data):
    lines=[f"{data['repository']} · {data['commit'][:10]}"]
    if data['partial']:
        lines.append('目录不完整，只统计了 GitHub 返回的部分。')
    if len(data['skills'])<data['count']:
        lines.append(f"共发现 {data['count']} 个技能文件，这次选取 {len(data['skills'])} 个。")
    for skill in data['skills']:
        path=skill['path']
        if not skill['read']:
            lines.append(path+' 暂时读不到正文。')
            continue
        license=skill.get('license','')
        label='，声明 '+license if re.fullmatch(r'[A-Za-z0-9. +()-]{1,30}',license) else ''
        lines.append(f"{path} 已读取{label}。")
    for row in data['checks']:
        path=row['path']
        if 'pluginCount' in row:
            lines.append(f"{path} 包含 {row['pluginCount']} 个插件条目。")
        elif 'dependencyCount' in row:
            hooks='，含安装脚本 '+', '.join(row['installHooks']) if row['installHooks'] else ''
            lines.append(f"{path} 列出 {row['dependencyCount']} 个直接依赖{hooks}。")
            if row['dependencies']:
                lines.append('依赖名称（最多 24 项）\n'+'、'.join(row['dependencies']))
        else:
            lines.append(path+(' 已读取，结构待核对。' if row['read'] else ' 未能读取或解析。'))
    return '\n'.join(lines)


def listing(text,data):
    # For a plain listing request, only ask for a choice the repository cannot answer.
    if (not re.search('上架|发布',text) or re.search('怎么|如何|为什么|能否|能不能|可以|评估|分析|风险|功能|能力|干啥|做什么|依赖|需要|要求|区别|[?？]',text)
            or data['count']>4 or data['partial'] or not all(s['read'] for s in data['skills'])):
        return ''
    names=[s['path'].split('/')[-2] if '/' in s['path'] else data['repository'].split('/')[-1]
           for s in data['skills']]
    rest=re.sub(r'https://github\.com/[^\s，。！？、；）】>)]*',' ',text,flags=re.I)
    chosen=[n for n in names if re.search(r'(?<![a-zA-Z0-9_-])'+re.escape(n)+r'(?![a-zA-Z0-9_-])',rest,re.I)]
    if len(names)>1 and not chosen and not re.search('全部|都上|一起|两个都|全上',rest):
        if len(names)==2:
            return f'这个仓库里有 2 个技能。你想上架 {names[0]} 还是 {names[1]}？也可以选两个都上。'
        return '这个仓库里有 '+str(len(names))+' 个技能。你想上架 '+'、'.join(names)+' 中的哪一个，还是全部？'
    return '已找到 '+'、'.join(chosen or names)+'。上架前还需要核对市场格式、依赖和权限，再做隔离测试。'


def lookup(text,sensitive,commit=None):
    """Return a user-visible finding and optional evidence. Process the current turn only."""
    if not text or 'github.com/' not in text.lower() or sensitive.search(text):
        return '',None
    links=LINK.findall(text)
    if len(links)>1:
        return '这条消息有多个仓库，请先选一个检查。',None
    if not links:
        return '暂时只支持公开的 GitHub 仓库首页。请发 https://github.com/作者/仓库名 这种地址，不带参数。',None
    owner,name=links[0]
    name=re.sub(r'\.git$','',name,flags=re.I)
    if name in ('','.','..') or name.endswith('.'):
        return '仓库名不完整，请检查地址。',None
    repo=owner+'/'+name
    try:
        data=inspect(repo,sensitive,commit)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code==404:
            return f'无法公开读取 {repo}，请核对仓库名或可见范围。',None
        if exc.code in (403,429):
            return f'GitHub 暂时限制访问 {repo}，请稍后重试。',None
        return f'读取 {repo} 时 GitHub 返回 HTTP {exc.code}，未完成检查。',None
    except OverflowError:
        return f'{repo} 的目录过大，未完成检查。',None
    except (OSError,ValueError,KeyError,TypeError):
        return f'这次没能从 GitHub 读到 {repo} 的版本或目录，请稍后重试。',None
    lead=f"已查 {repo}（{data['commit'][:10]}）。"
    if data['partial']:
        lead+='GitHub 只返回了部分目录。'
    if not data['count']:
        return lead+'在返回的目录里没找到 SKILL.md，请确认技能所在的仓库或分支。',None
    names=[s['path'].split('/')[-2] if '/' in s['path'] else '根目录' for s in data['skills']]
    lead+=f"找到 {data['count']} 份 SKILL.md。"
    if names:
        lead+='本次查看 '+'、'.join(names)+'。'
    if data['manifests']:
        lead+=f"另有 {len(data['manifests'])} 份 marketplace.json。"
    n=sum(s['read'] for s in data['skills'])
    if not n:
        return lead+'本次未能读取技能说明，尚未安装或上架。',None
    if n<data['count']:
        lead+=f'本次只读到 {n} 份技能说明。'
    return lead,data


def context(cache,version,text,sensitive):
    """One pinned repository per conversation. Never extract URLs from prior model output."""
    now=time.monotonic()
    if cache.get('version')!=version or now>=cache.get('expires',0):
        cache.clear()
    if 'github.com/' in text.lower():
        cache.clear()
        lead,data=lookup(text,sensitive)
        if data:
            cache.update(version=version,expires=now+600,data=data)
        return lead,data
    if re.search(r'https?://|换个仓库|另一个仓库|清空上下文|/clear|换个话题',text,re.I):
        cache.clear()
    if 'pin' in cache and not cache.get('data'):
        repo,commit=cache['pin']
        lead,data=lookup('https://github.com/'+repo,sensitive,commit)
        if not data:
            return lead,None
        cache['data']=data
    return '',cache.get('data')


def excerpt(body,question,limit):
    """Sample the introduction and question-relevant passages across the whole file."""
    if len(body)<=limit:
        return body
    terms=re.findall(r'[a-z][a-z0-9._+-]{2,}|[\u4e00-\u9fff]{2,}',question.lower())[:24]
    if re.search('外部|能力|依赖|环境|安装|上架|运行|权限|工具|配置',question):
        terms+=['requires','python','ffmpeg','optional','install','dependencies','api key','node ','offline','network']
    if re.search('创意|想象|视频|宣传|分镜|设计|画面|例子',question):
        terms+=['motion','idea','brief','viewer','opening','transition','story','scene','example']
    lines=[x.strip() for x in body.splitlines() if x.strip()]
    head=body[:limit//3]
    rest=[]
    left=limit-len(head)-1
    for line in sorted(lines,key=lambda x:-sum(t in x.lower() for t in terms)):
        if left<32:
            break
        if line[:50] in head:
            continue
        part=line[:min(left,380)]
        rest.append(part)
        left-=len(part)+1
    return head+'\n'+'\n'.join(rest)


def evidence(data,question,prior=''):
    """Keep model input bounded even for long documents and multi-skill packages."""
    for size in (1500,850,440,200):
        docs=[]
        for skill in data['skills']+data.get('docs',[]):
            row={k:skill[k][:min(320,size)] for k in ('path','description','compatibility','license') if k in skill}
            row['正文摘录']=excerpt(skill.get('body',''),question,size) if skill['read'] else '读取失败'
            docs.append(row)
        checks=[{k:(v[:min(24,size//45)] if isinstance(v,list) else v) for k,v in row.items()} for row in data['checks']]
        payload=dict(本人问题=question,仓库=data['repository'],版本=data['commit'],文件=docs,清单=checks,
                     技能文件数=data['count'],目录不完整=data['partial'])
        if prior:
            payload['对话背景']=prior[:min(size,520)]
        value=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        if len(value)<=7200:
            return value
    return ''


def test_request(text):
    return bool(re.search(r'测试|试跑|跑一下|跑一遍|测一下|测下|能跑吗',text) and
                not re.search(r'怎么|如何|流程|写.*用例|方案|原理|区别|不用测|先别|不要|无需|为什么',text))


def check_files(data):
    """Report only concrete checks, never imply a functional run."""
    passed=[]
    issues=[]
    for row in data['skills']:
        name=row.get('name','')
        if not row['read'] or not row.get('body','').strip():
            issues.append(row['path']+' 正文没读到')
        elif not re.fullmatch('[a-zA-Z0-9_-]{1,64}',name) or not row.get('description'):
            issues.append(row['path']+' 的名称或简介没能解析')
        elif '/' in row['path'] and name!=row['path'].split('/')[-2]:
            issues.append(row['path']+' 的名称与目录不一致')
        else:
            passed.append(name)
    if data['partial'] or len(data['skills'])!=data['count']:
        issues.append('还有部分目录或技能没检查到')
    plugins=0
    for row in data['checks']:
        if row['path'] in MARKETS:
            if row.get('pluginCount',0)>0:
                plugins+=1
            else:
                issues.append(row['path']+' 未找到可读取的插件条目')
        elif 'dependencyCount' not in row:
            issues.append(row['path']+' 依赖列表没能解析')
    result=[f"我检查了 {data['repository']} 的文件，还没实际运行技能。"]
    if passed:
        result.append('、'.join(passed)+' 的名称、简介和正文都能读到。')
    if plugins:
        result.append(f'{plugins} 份市场清单都能解析，里面有插件条目。')
    if issues:
        result.append('需要再看一下这些地方。'+'。'.join(issues)+'。')
    result.append('我在这里还不能安装依赖、运行技能。')
    return '\n'.join(result)
