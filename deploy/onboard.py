"""EasyFleet macOS onboarding. Run interactively on the target Mac."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
HOME = Path.home()
BIN = HOME / '.local/bin'
CFG = HOME / '.config/easyfleet/personal'
VAULT = HOME / 'Projects/personal/hwj/personal-vault'
MULTICA = 'https://multica.hwj123hwj.asia'
PAIR_PAGE = MULTICA + '/auth/fleet-device'
DIGEST = {
    'arm64': '859ef173c791340c2b548bee12d1d36ab6c9e7badce1c7bb104b811d9cb40a6c',
    'amd64': '8b3454d5245baf0004b17b674573510829d47e1e3ea47d2a0c3763e50ac5c3d1',
}


class Wait(Exception):
    pass


def run(*cmd, interactive=False, timeout=30, combined=False):
    p = subprocess.run(cmd, timeout=timeout, text=True, errors='replace',
                       stdin=None if interactive else subprocess.DEVNULL,
                       stdout=None if interactive else subprocess.PIPE,
                       stderr=None if interactive else (subprocess.STDOUT if combined else subprocess.DEVNULL))
    if p.returncode:
        raise Wait('命令未完成，请检查网络和登录状态后重试')
    return p.stdout or ''


def ask(message):
    return sys.stdin.isatty() and input(message+' [y/N] ').strip().lower() == 'y'


def download(url, target):
    run('/usr/bin/curl', '-q', '--proto', '=https', '-fsSL', '--retry', '2',
        '--max-time', '150', '-o', target, url, timeout=330)


def put(path, data, mode=0o700):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as f:
        f.write(data)
        f.flush()
        os.chmod(f.name, mode)
        os.link(f.name, path)  # Never replace an existing client or grant.


def restricted():
    profiles = HOME/'.multica/profiles'
    return (profiles/'mini').exists() and not (profiles/'easyfleet').exists()


def network(apply, *, start_pair=False):
    if restricted():
        run('/usr/bin/curl','-q','-fsS','--noproxy','*','--max-time','8',
            '--resolve','multica.hwj123hwj.asia:17443:100.64.0.1',
            '-o','/dev/null',MULTICA+':17443/health')
        return '专用执行端可达 · 保留现有网络范围'

    site = 'https://easyfleet.hwj123hwj.asia'
    names = ('easyfleet.hwj123hwj.asia','multica.hwj123hwj.asia')
    def resolved():
        try:
            return all(socket.gethostbyname(name)=='100.64.0.1' for name in names)
        except OSError:
            return False
    if not resolved():
        ts = Path('/Applications/Tailscale.app/Contents/MacOS/Tailscale')
        if not ts.is_file():
            ts = shutil.which('tailscale')
        if apply and ts and ask('需要组网 DNS。允许启用 Tailscale 下发的 DNS 设置（可能影响其他域名解析）？'):
            run(ts,'set','--accept-dns=true')
            for _ in range(6):
                if resolved():
                    break
                time.sleep(1)
        if not resolved():
            raise Wait('请连接已获批准的私网并在 Tailscale 中启用组网 DNS，随后重试。')
    args=('/usr/bin/curl','-q','-fsS','--noproxy','*','--max-time','9')
    try:
        info=json.loads(run(*args,site+'/_entry/status'))
    except (Wait,ValueError):
        raise Wait('域名已解析，工作台接入服务未响应。请核对私网设备许可和 HTTPS 连接。')
    if info.get('state') not in ('active','legacy'):
        if apply:
            run('/usr/bin/open',site+'/join')
        raise Wait('请在本机打开邀请链接，或访问 '+site+'/join 申请。批准后再运行「开始接入」。')
    if (apply and start_pair and info.get('state') == 'active'
            and info.get('kind') in ('mac', 'team')
            and not (HOME/'.multica/profiles/easyfleet').exists()):
        print('正在打开扫码登录页。请用手机相机扫描电脑上的二维码，核对账号和数字。',flush=True)
        print('如果没有自动打开，请在这台 Mac 的浏览器打开 '+PAIR_PAGE,flush=True)
        try:
            run('/usr/bin/open', PAIR_PAGE)
        except (Wait,OSError,subprocess.SubprocessError):
            print('请用上面的地址手动打开。',flush=True)
        print('登录成功后回到此窗口，按提示注册本机执行工具。',flush=True)
    root = HOME/'Library/Application Support/io.github.clash-verge-rev.clash-verge-rev'
    if apply and root.exists() and ask('是否备份并配置 Clash 私网直连？运行中的 Clash 会重启。'):
        helper = HERE/'easyfleet-network.py'
        run(sys.executable, '-I', helper if helper.exists() else HERE.parent/'web/easyfleet-network.py',
            '--apply', interactive=True, timeout=65)
    return '工作台已放行 · '+info.get('ip','')


def install_multica(dest):
    arch = {'arm64':'arm64','x86_64':'amd64'}[platform.machine()]
    with tempfile.TemporaryDirectory() as tmp:
        archive=HERE/f'multica-{arch}.tar.gz'
        if not archive.is_file():
            archive = Path(tmp)/'cli.tar.gz'
            download('https://github.com/multica-ai/multica/releases/download/v0.15.1/'
                     f'multica-cli-0.15.1-darwin-{arch}.tar.gz',archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=DIGEST[arch]:
            raise Wait('Multica 安装包校验失败')
        with tarfile.open(archive,'r:gz') as tar:
            member = tar.getmember('multica')
            if not member.isfile():
                raise Wait('Multica 安装包格式异常')
            put(dest,tar.extractfile(member).read())


def multica(apply):
    cli = HOME/'.local/share/multica/multica'
    if not cli.is_file():
        installed = shutil.which('multica')
        if installed:
            cli = Path(installed)
        elif apply:
            install_multica(cli)
        else:
            raise Wait('尚未安装 Multica')
    profiles = HOME/'.multica/profiles'
    name = 'mini' if restricted() else 'easyfleet'
    def mc(*args, **opts):
        return run(cli,*args,'--profile',name,**opts)
    if not (profiles/name).exists():
        if not apply:
            raise Wait('尚未注册工作区')
        if not ask('确认登录后，输入 y 并回车注册本机执行工具，允许登录时启动。仅使用网页版可直接回车。继续吗？'):
            raise Wait('等待注册确认')
        mc('setup','self-host','--server-url',MULTICA,'--app-url',MULTICA,
           interactive=True,timeout=360)
        if not (profiles/name).exists():
            raise Wait('Multica 尚未完成登录')
        mc('daemon','autostart','enable')
    try:
        auth = mc('auth','status',combined=True)
    except Wait:
        if not apply or not ask('现有配置无法验证，打开 Multica 登录？'):
            raise Wait('请核对现有 Multica 配置和登录')
        mc('login',interactive=True,timeout=360)
        auth = mc('auth','status',combined=True)
    if not re.search(r'^Server:\s+'+re.escape(MULTICA)+r'(?::17443)?(?:\s|$)',auth,re.M):
        raise Wait('现有配置未指向 Mini，已保留')
    mc('workspace','list')
    try:
        status = mc('daemon','status')
    except Wait:
        status = ''
    if not re.search(r':\s+running\b',status) and apply:
        mc('daemon','start',timeout=70)
        time.sleep(2)
        status = mc('daemon','status')
    if not re.search(r':\s+running\b',status) or not re.search(r'Workspaces:\s+[1-9]',status):
        raise Wait('守护进程尚未连接工作区')
    return name+' · 工作区可访问，守护进程已运行'


SSH=['/usr/bin/ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8']


def approve(target):
    import ipaddress
    if (not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[0-9.]+',target)
            or ipaddress.ip_address(target.split('@')[1]) not in ipaddress.ip_network('100.64.0.0/10')):
        raise Wait('仅支持已受信任的私网 Mac，格式为 用户名@私网IPv4')
    remote=SSH+[target]
    request=run(*remote,'cd ~/.config/easyfleet/personal && test ! -e gateway.key && cat enrollment').strip()
    if not re.fullmatch('[a-f0-9]{12}',request):
        raise Wait('目标设备尚未申请模型权限')
    label='EasyFleet-Mac-'+request
    print('请与目标 Mac 核对设备编号',request,'和地址',target)
    if not ask('允许这台设备调用个人模型并使用付费额度？'):
        raise Wait('未授权')
    issued=subprocess.run(SSH+['q@100.64.0.1','python3','-I','easyfleet/workbench/deploy/issue.py',label],
                          stdin=subprocess.DEVNULL,capture_output=True,timeout=60)
    if issued.returncode or not re.fullmatch(rb'[!-~]{16,4096}',issued.stdout):
        raise Wait('Mini 未签发授权，请核对管理连接与设备编号')
    print('Mini 授权名称',label)
    # The grant goes directly to a new, private file, never to stdout or argv.
    command=('cd ~/.config/easyfleet/personal && umask 077 && set -C && '
             'test "$(cat enrollment)" = '+request+' && cat >gateway.key')
    p=subprocess.run(remote+[command],input=issued.stdout,capture_output=True,timeout=30)
    if p.returncode:
        raise Wait('写入失败，请在 Mini 撤销上述新授权后再试')
    print('已独立授权，请在目标 Mac 重新运行检查状态。')


def magpie(apply):
    client = BIN/'fleet-magpie'
    if apply and not client.exists():
        put(client,(HERE/'fleet-magpie').read_bytes())
    key = CFG/'gateway.key'
    port = CFG/'port'
    if apply and not key.exists():
        CFG.mkdir(mode=0o700, parents=True, exist_ok=True)
        if CFG.is_symlink() or CFG.stat().st_mode & 0o077:
            raise Wait('请检查个人授权目录权限')
        if not port.exists():
            put(port,b'17443\n' if restricted() else b'443\n',0o600)
        request=CFG/'enrollment'
        if not request.exists():
            put(request,os.urandom(6).hex().encode(),0o600)
        code=request.read_text()
        if not re.fullmatch('[a-f0-9]{12}',code):
            raise Wait('设备编号异常，未更改配置')
        print('本机编号',code)
        raise Wait('请在已获准管理 Mini 的 Mac 上运行「授权其他 Mac」，核对编号后批准')
    if not (key.is_file() and port.is_file() and client.is_file()):
        raise Wait('等待个人模型授权，不会使用其他设备的密钥')
    env = os.environ.copy()
    env.pop('MAGPIE_API_KEY',None)
    result = subprocess.run([client,'models'],env=env,capture_output=True,timeout=30)
    if result.returncode:
        raise Wait('模型目录不可用，请核对设备授权与私网入口')
    models=json.loads(result.stdout)
    if not isinstance(models,list) or not models:
        raise Wait('模型目录为空')
    return f'已鉴权 · {len(models)} 个模型可见'


def install_quiet():
    arch = platform.machine()
    with tempfile.TemporaryDirectory() as tmp:
        dmg, mount = Path(tmp)/'quiet.dmg', Path(tmp)/'app'
        download(f'https://download.quiet.md/latest/quiet-md-macos-{arch}.dmg',dmg)
        run('hdiutil','attach','-readonly','-nobrowse','-mountpoint',mount,dmg,timeout=90)
        try:
            app, = mount.glob('*.app')
            run('codesign','--verify','--strict','--deep','-R',
                '=anchor apple generic and identifier "com.s1dashu.quietmd" and certificate leaf[subject.OU] = "9UXM7M6CX5"',app)
            run('spctl','--assess','--type','execute',app)
            dest=HOME/'Applications/Quiet.app'
            dest.parent.mkdir(exist_ok=True)
            if dest.exists():
                raise Wait('已有 Quiet 应用，请检查版本')
            run('ditto',app,dest,timeout=90)
            return dest/'Contents/MacOS/quiet'
        finally:
            run('hdiutil','detach',mount)


def quiet(apply):
    cli=next((p for p in [BIN/'quiet',Path('/Applications/Quiet.app/Contents/MacOS/quiet'),
                           HOME/'Applications/Quiet.app/Contents/MacOS/quiet'] if p.is_file()),None)
    if not cli:
        if not apply:
            raise Wait('尚未安装 Quiet')
        cli=install_quiet()
    if apply and not (BIN/'quiet').exists():
        BIN.mkdir(parents=True,exist_ok=True)
        (BIN/'quiet').symlink_to(cli)
    def sync(*args,**opts):
        return run(cli,'sync',*args,**opts)
    def status():
        return json.loads(sync('status','--json'))
    info=status()
    if (info.get('account') or {}).get('state')!='signed_in':
        if not apply:
            raise Wait('请登录 Quiet')
        sync('login',interactive=True,timeout=360)
        info=status()
        if (info.get('account') or {}).get('state')!='signed_in':
            raise Wait('等待 Quiet 登录')
    if not json.loads(sync('check','--json'))['quiet']['ok']:
        raise Wait('Quiet 同步服务暂不可用')
    if 'this device has the keys' not in sync('e2ee','status'):
        if not apply or not ask('向已授权设备申请 Quiet 加密同步？请在可信设备上核对并允许。'):
            raise Wait('等待可信设备批准')
        sync('e2ee','request',interactive=True,timeout=300)
        if 'this device has the keys' not in sync('e2ee','status'):
            raise Wait('等待可信设备批准')
        info=status()
    def local(d):
        return [f for f in d['folders'] if f['name']=='personal-vault']
    folders=local(info)
    if not folders:
        if VAULT.exists() or VAULT.is_symlink():
            raise Wait('本机已有同名目录，请在 Quiet 中核对关联，未自动合并')
        if not apply or not ask('将加密知识库 personal-vault 下载到 ~/Projects/personal/hwj/？'):
            raise Wait('等待下载知识库')
        rows=[line.split('\t') for line in sync('list-remote').splitlines()]
        matches=[r for r in rows if r[0]=='personal-vault' and 'end-to-end encrypted' in r]
        if len(matches)!=1:
            raise Wait('未找到唯一的加密 personal-vault，请核对账号')
        VAULT.parent.mkdir(parents=True,exist_ok=True)
        sync('clone',matches[0][1],VAULT,timeout=1800)
        folders=local(status())
    if len(folders)!=1 or folders[0]['state']['state']!='synced':
        raise Wait('请在 Quiet 查看同步进度或关联状态')
    if folders[0]['conflicts']:
        raise Wait('存在同步冲突，已保留双方版本，请在 Quiet 核对')
    return 'personal-vault 已同步，无待处理冲突'


def optional_metrics():
    label='asia.easyfleet.entry-metrics'
    plist=HOME/'Library/LaunchAgents'/(label+'.plist')
    if restricted() or plist.exists() or (plist.parent/'asia.easyfleet.metrics.plist').exists():
        return
    info=json.loads(run('/usr/bin/curl','-q','-fsS','--noproxy','*','--max-time','9','https://easyfleet.hwj123hwj.asia/_entry/status'))
    if info.get('state')!='active' or info.get('kind') not in ('team','mac'):
        return
    if not ask('可选，允许登录后每 60 秒向私网工作台上报 CPU、负载、内存、磁盘和运行时长汇总？不含文件和进程。'):
        return
    target=HOME/'.local/share/easyfleet/entry-metrics.py'
    content=(HERE/'mac_metrics.py').read_bytes()
    if not target.exists():
        put(target,content)
    if target.is_symlink() or target.read_bytes()!=content:
        raise Wait('已有采集程序，保留原样。')
    args=[sys.executable,'-I','-B',str(target),'https://easyfleet.hwj123hwj.asia/_entry/metrics']
    run(*args)
    put(plist,plistlib.dumps(dict(Label=label,ProgramArguments=args,StartInterval=60,RunAtLoad=True)),0o600)
    try:
        run('/bin/launchctl','bootstrap','gui/'+str(os.getuid()),plist)
    except Wait:
        plist.unlink()
        raise
    print('基础监控已开启。可在登录项中关闭。')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--approve',action='store_true')
    args=parser.parse_args()
    apply=args.apply
    if sys.platform!='darwin' or os.getuid()==0:
        sys.exit('请在 Mac 上以普通用户运行')
    os.umask(0o077)
    if args.approve:
        try:
            approve(input('新 Mac 的 SSH 用户名@私网IPv4（仅已建立信任的设备） ').strip())
        except (OSError,ValueError,Wait,subprocess.SubprocessError) as exc:
            sys.exit(str(exc) if isinstance(exc,Wait) else '审批未完成，请检查私网连接与授权状态')
        return
    failed=[]
    for name,fn in [('私网',network),('Multica',multica),('Magpie',magpie),('Quiet',quiet)]:
        if failed:
            break
        if name in ('Magpie','Quiet'):
            if not apply or not ask('可选，仅限本人设备。继续配置个人'+name+'？同事设备请直接回车。'):
                continue
        print('\n检查 '+name,flush=True)
        try:
            print('✓',network(apply, start_pair=True) if fn is network else fn(apply))
        except (Wait,OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,tarfile.TarError) as exc:
            failed.append(name)
            print('·',str(exc) if isinstance(exc,Wait) else '未完成，请检查应用版本和网络后重试')
    if failed:
        sys.exit('待处理 · '+'、'.join(failed)+'。完成授权后可再次运行。')
    if apply:
        try:
            optional_metrics()
        except (Wait,OSError,ValueError,subprocess.SubprocessError):
            print('未能配置可选监控，不影响工作台接入。')
    print('接入检查通过。请打开 EasyFleet，在智能对话中核对执行工具，再选择项目。')


if __name__=='__main__':
    main()
