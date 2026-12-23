"""Meter worker for the owner Mac only. No direct access from the network."""
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import socketserver
import subprocess
import sys
import tempfile
import threading

ROOT=Path(__file__).resolve().parent
client=runpy.run_path(str(ROOT/'meter_mac.py'))
MODEL,NOTE_TOOLS,CODE,TOPICS,send,recv=(client[k] for k in ('MODEL','NOTE_TOOLS','CODE','TOPICS','send','recv'))


def git(repo,*args):
    return subprocess.check_output(['/usr/bin/git','--no-replace-objects','-C',str(repo),*args],
        env={'HOME':str(Path.home()),'PATH':'/usr/bin:/bin','GIT_OPTIONAL_LOCKS':'0',
             'GIT_TERMINAL_PROMPT':'0','GIT_NO_LAZY_FETCH':'1'},
        stderr=subprocess.DEVNULL,timeout=4).decode('utf-8',errors='replace')


def facts(question):
    # Never send source text, arbitrary paths, Git messages or user-controlled Git
    # arguments to Pi. Pin all checks to these two remote-tracking snapshots.
    base=Path.home()/'Projects/company/mevo/meter'
    results={}
    revs=[]
    for title,folder in [('看板','mevometer-dashboard-go'),('管道','mevometer-pipeline')]:
        repo=base/folder
        if repo.resolve()!=repo or not (repo/'.git').is_dir():
            raise ValueError('missing repo')
        sha=git(repo,'rev-parse','--verify','refs/remotes/origin/main^{commit}').strip()
        if not re.fullmatch('[a-f0-9]{40}',sha):
            raise ValueError('invalid revision')
        revs.append(sha[:12])
        date=git(repo,'show','-s','--format=%cs',sha).strip()
        if not re.fullmatch(r'\d{4}-\d\d-\d\d',date):
            raise ValueError('invalid date')
        row=results[title]=dict(版本=sha[:12],提交日期=date)
        if title=='看板' and re.search('router|路由|取数|用量|额度',question,re.I):
            src=git(repo,'show',sha+':internal/jobs/router_quota_api_task.go')
            read=git(repo,'show',sha+':internal/api/router_quota_read.go')
            write=git(repo,'show',sha+':internal/jobs/router_quota_publish.go')
            assembly=git(repo,'show',sha+':internal/jobs/assembly.go')
            checks=[]
            if re.search(r'"sync_router.py":\s+RouterQuotaAPITask\(',assembly) and 'readRouterQuotaHTTPDay(ctx, client, day.Format(time.DateOnly))' in src and 'time.LoadLocation("Asia/Shanghai")' in src:
                checks.append('Router 同步任务按北京时间逐日通过 HTTP 接口读取。')
            if re.search(r'days := options.LookbackDays\s+if days == 0 \{\s+days = 2\s+\}',src) and 'options.Window != nil' in src:
                checks.append('未指定时间窗口且回溯天数为零时默认取两天。回溯天数与执行频率无关。')
            if 'INSERT INTO public.router_quota_daily' in write and 'FROM public.router_quota_daily' in read:
                checks.append('同步写入日汇总表 router_quota_daily，看板用量查询读这张表。')
            row['已核对的实现']=checks
        # Only known categories and counts leave the machine.
        files=git(repo,'ls-tree','-r','--name-only',sha,'--','internal','cmd').splitlines()
        row['相关非测试Go文件名命中数仅作定位']=dict(
            (label,sum(bool(re.search(pattern,f,re.I)) and f.endswith('.go') and not f.endswith('_test.go') for f in files))
            for pattern,label in [('router','Router'),('quota','额度'),('ledger','台账'),('derive','数据衍生'),
                                  ('ownership','归属'),('billing','账单'),('easyclaw','EasyClaw')]
            if re.search(pattern+'|'+label,question,re.I))
    return results,'/'.join(revs)


def execute(data,lookup):
    pi=runpy.run_path(str(ROOT/'meter_pi.py'))
    port,key=runpy.run_path(str(ROOT/'alice_pi.py'))['credentials']()
    allowed=NOTE_TOOLS|{CODE}
    if (not isinstance(data,dict) or set(data)!={'本次提问','必须调用的工具','前文主题'}
            or not isinstance(data['本次提问'],str) or not 0<len(data['本次提问'])<=4000
            or not set(data['必须调用的工具'])<=allowed or not set(data['前文主题'])<=set(TOPICS.values())):
        raise ValueError('invalid data')
    evidence={}
    def fetch(name):
        if name!=CODE:
            return lookup(name)
        result,evidence['code']=facts(data['本次提问']+' '+' '.join(data['前文主题']))
        return result
    with tempfile.TemporaryDirectory() as tmp:
        provider=dict(baseUrl=f'https://magpie.hwj123hwj.asia:{port}/v1',api='openai-completions',
            apiKey='$EA_API_KEY',models=[dict(id=MODEL.split('/',1)[1],name='GLM Flash',
            contextWindow=128000,maxTokens=6000,compat=dict(supportsDeveloperRole=False,supportsStore=False))])
        (Path(tmp)/'models.json').write_text(json.dumps(dict(providers=dict(magpie=provider))))
        args=['/opt/homebrew/bin/node','--require',str(ROOT/'alice_gateway.cjs'),
              str(Path.home()/'.npm-global/lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js')]
        answer,used=pi['run'](key,data,allowed,fetch,command=args,agent_dir=tmp)
        if not set(data['必须调用的工具'])<=used.keys():
            raise ValueError('missing evidence')
        return dict(answer=answer,**evidence)


def factory(data):
    if (not isinstance(data,dict) or set(data)!={'instruction','question'}
            or not all(isinstance(data[k],str) and 0<len(data[k])<=limit and '\0' not in data[k]
                       for k,limit in [('instruction',3400),('question',7200)])):
        raise ValueError('invalid factory input')
    home=Path.home()
    args=['/opt/homebrew/bin/node',str(home/'.npm-global/bin/pi'),'--no-session','--no-tools',
          '--no-extensions','--no-skills','--no-context-files','--no-prompt-templates','--no-themes',
          '--model',client['FACTORY_MODEL'],'--thinking','off','-p']
    with tempfile.TemporaryDirectory() as tmp:
        env=dict(HOME=str(home),PATH='/opt/homebrew/bin:/usr/bin:/bin',LANG='en_US.UTF-8',
                 PI_CODING_AGENT_DIR=tmp)
        config=json.loads((home/'.pi/agent/models.json').read_text())['providers']['magpie']
        model=client['FACTORY_MODEL'].split('/',1)[1]
        config['models']=[m for m in config['models'] if m['id']==model]
        if len(config['models'])!=1:
            raise ValueError('ZCode unavailable')
        env['FACTORY_PI_KEY']=config['apiKey']
        config['apiKey']='$FACTORY_PI_KEY'
        (Path(tmp)/'models.json').write_text(json.dumps(dict(providers=dict(magpie=config))))
        prompt=Path(tmp)/'role.txt'
        prompt.write_text(data['instruction'])
        proc=subprocess.run(args+['--system-prompt',str(prompt)],input=data['question'],
            text=True,cwd=tmp,env=env,
            capture_output=True,timeout=50,check=True)
        answer=proc.stdout.strip()
        if not 0<len(answer)<=4000:
            raise ValueError('invalid ZCode answer')
        return dict(answer=answer)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(55)
        try:
            hello=recv(self.rfile)
            if hello==dict(factory=client['FACTORY_MODEL']):
                send(self.wfile,hello)
            elif hello=={'ping':True}:
                send(self.wfile,dict(runtime='mac-pi',model=MODEL))
            else:
                return
            data=recv(self.rfile)
            def lookup(name):
                if name not in NOTE_TOOLS:
                    raise ValueError()
                send(self.wfile,dict(fetch=name))
                return recv(self.rfile)
            if not self.server.slots.acquire(False):
                send(self.wfile,dict(error='busy'))
                return
            try:
                send(self.wfile,factory(data) if 'factory' in hello else execute(data,lookup))
            finally:
                self.server.slots.release()
        except (OSError,ConnectionError):
            return
        except Exception as exc:
            print(type(exc).__name__,file=sys.stderr,flush=True)
            send(self.wfile,dict(error='analysis'))


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads=True


def serve(target):
    # SSH creates a unique, private listener on Mini. A symlink is switched
    # only after forwarding succeeds. No SSH login into the Mac is needed.
    import fcntl
    os.umask(0o077)
    lock=(ROOT/'worker.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    path=ROOT/'worker.sock'
    path.unlink(missing_ok=True)
    name=secrets.token_hex(8)+'.sock'
    remote=target+'/'+name
    with Server(str(path),Handler) as srv:
        srv.slots=threading.BoundedSemaphore(2)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        script=('set -eu; cd '+target+'; test -S '+name+'; ln -s '+name+' '+name+'.new; '
                'mv -Tf '+name+'.new current; trap "rm -f '+name+'" EXIT; cat >/dev/null')
        with subprocess.Popen(['/usr/bin/ssh','-T','-oBatchMode=yes','-oForwardAgent=no',
                '-oExitOnForwardFailure=yes','-oConnectTimeout=7','-oServerAliveInterval=10',
                '-oServerAliveCountMax=2','-R',remote+':'+str(path),'mini-via-seoul',script],
                stdin=subprocess.PIPE) as tunnel:
            return tunnel.wait()


if __name__=='__main__':
    target=sys.argv[1]
    if not re.fullmatch(r'/home/q/\.local/state/easyfleet/(meter-mac|mac-qa\.[a-zA-Z0-9]+/link)',target):
        raise SystemExit(2)
    raise SystemExit(serve(target))
