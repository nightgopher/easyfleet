"""Opt-in, per-project local helpers. No credential handling or central directory share."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


def run(*args):
    return subprocess.check_output(args, text=True, timeout=25).strip()


def map_folder(project, target, apply):
    project, target = project.resolve(strict=True), target.resolve(strict=True)
    if not target.is_dir() or project == target or target in project.parents or project in target.parents:
        raise ValueError('仅允许项目以外的独立资料目录')
    link = project / 'knowledge'
    if link.is_symlink() and link.resolve() == target:
        return '映射已存在'
    if link.exists() or link.is_symlink():
        raise ValueError('knowledge 已存在，不会覆盖')
    root = Path(run('git', '-C', project, 'rev-parse', '--show-toplevel')).resolve()
    if root != project or run('git', '-C', project, 'ls-files', '--', 'knowledge'):
        raise ValueError('请在仓库根目录运行，knowledge 不能在版本控制中')
    if not apply:
        return f'预览 · 为 {project.name}/knowledge 添加本地 Git 排除规则，链接至 {target}。确认后加 --apply'
    exclude = Path(run('git', '-C', project, 'rev-parse', '--path-format=absolute', '--git-path', 'info/exclude'))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    if exclude.is_symlink():
        raise ValueError('排除文件异常')
    with exclude.open('a') as f:
        f.write('\n/knowledge\n')
    if not run('git', '-C', project, 'check-ignore', '--', 'knowledge'):
        raise ValueError('请检查仓库的忽略规则')
    link.symlink_to(target, target_is_directory=True)
    return '已建立本机映射，未更改 Quiet 内容和云同步状态'


def address(value):
    host, port = value.rsplit(':', 1)
    ip = ipaddress.IPv4Address(host)
    ranges = ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8']
    if not any(ip in ipaddress.ip_network(v) for v in ranges) or not 1024 <= int(port) <= 65535:
        raise ValueError('仅允许局域网 IPv4 和非特权端口')
    return f'tcp://{ip}:{int(port)}'


def profile(home):
    if home.exists():
        raise ValueError('请使用新的独立实例目录')
    home.mkdir(mode=0o700, parents=True)
    run('syncthing', 'generate', '--no-port-probing', '--home', str(home))
    # Never run the generated default profile, including its default folder.
    (home / 'config.xml').rename(home / 'unused-default.xml')
    return run('syncthing', 'device-id', '--home', str(home))


def configuration(local, peers, folder, folder_id, listen):
    if not re.fullmatch('[a-zA-Z0-9_-]{2,64}', folder_id):
        raise ValueError('目录 ID 无效')
    root = ET.Element('configuration', version='37')
    share = ET.SubElement(root, 'folder', id=folder_id, label=folder_id, path=str(folder), type='sendreceive', rescanIntervalS='60')
    archive = ET.SubElement(share, 'versioning', type='simple')
    ET.SubElement(archive, 'param', key='keep', val='10')
    if not peers or local in peers:
        raise ValueError('需指定其他设备')
    for device in [local, *peers]:
        if not re.fullmatch('(?:[A-Z2-7]{7}-){7}[A-Z2-7]{7}', device):
            raise ValueError('设备 ID 格式不正确')
        ET.SubElement(share, 'device', id=device)
        node = ET.SubElement(root, 'device', id=device)
        if device in peers:
            ET.SubElement(node, 'address').text = address(peers[device])
    ET.SubElement(root, 'gui', enabled='false')
    options = ET.SubElement(root, 'options')
    for flag in ['globalAnnounceEnabled','localAnnounceEnabled','relaysEnabled','natEnabled','startBrowser','crashReportingEnabled']:
        ET.SubElement(options, flag).text = 'false'
    ET.SubElement(options, 'listenAddress').text = address(listen)
    ET.SubElement(options, 'urAccepted').text = '-1'
    ET.SubElement(options, 'autoUpgradeIntervalH').text = '0'
    return ET.tostring(root, encoding='unicode')


IGNORE = '.*\n!/*.md\n!/*.png\n!/*.jpg\n!/*.jpeg\n!/*.pdf\n*\n'


def check_share(home):
    config = home/'config.xml'
    if not (home/'unused-default.xml').is_file() or config.is_symlink() or not config.is_file():
        raise ValueError('请先完成配对')
    root = ET.parse(config).getroot()
    shares = root.findall('folder')
    if len(shares) != 1 or any(root.findtext('options/'+key) != 'false' for key in
                              ['globalAnnounceEnabled','localAnnounceEnabled','relaysEnabled','natEnabled']):
        raise ValueError('同步范围或网络设置已变化')
    for addr in root.findall('device/address') + root.findall('options/listenAddress'):
        if addr.text != 'dynamic' and address(addr.text.removeprefix('tcp://')) != addr.text:
            raise ValueError('请核对同步地址')
    folder = Path(shares[0].attrib['path'])
    rules = folder/'.stignore'
    if folder.resolve() != folder or rules.is_symlink() or not rules.is_file() or rules.read_text() != IGNORE:
        raise ValueError('同步目录或排除规则已变化，已停止')
    if any(p.is_symlink() for p in folder.iterdir()):
        raise ValueError('请勿在共享目录中放置软链接')


def pair(home, folder, folder_id, listen, peers, apply):
    if (home/'config.xml').exists() or not (home/'unused-default.xml').exists():
        raise ValueError('仅允许初始化过且未配对的新实例')
    if folder.is_symlink() or not folder.is_dir() or any(folder.iterdir()):
        raise ValueError('请新建空目录，禁止直接共享现有知识库')
    folder = folder.resolve()
    if home == folder or folder in home.parents or home in folder.parents:
        raise ValueError('配置和同步目录必须独立')
    local = run('syncthing', 'device-id', '--home', str(home))
    xml = configuration(local, peers, folder, folder_id, listen)
    if not apply:
        return f'预览 · {folder}，仅顶层 Markdown、PNG、JPEG、PDF。设备数 {len(peers)}。确认双方身份和目录后加 --apply。'
    with (folder/'.stignore').open('x') as f:
        f.write(IGNORE)
    with (home/'config.xml').open('x') as f:
        f.write(xml)
    return '已配对。核对对端配置后在两端运行 serve。不要同时开启云同步。'


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    m = sub.add_parser('map')
    m.add_argument('--project', type=Path, default=Path.cwd())
    m.add_argument('--folder', required=True)
    m.add_argument('--apply', action='store_true')
    for action in ('init','pair','serve'):
        cmd = sub.add_parser(action)
        cmd.add_argument('--home', type=Path, required=True)
        if action == 'pair':
            cmd.add_argument('--folder', type=Path, required=True)
            cmd.add_argument('--id', required=True)
            cmd.add_argument('--listen', required=True)
            cmd.add_argument('--peer', action='append', required=True, help='DEVICE_ID=IP:PORT')
            cmd.add_argument('--apply', action='store_true')
    a = parser.parse_args()
    if a.action == 'map':
        if a.folder.startswith('-') or any(not part or part.startswith('.') for part in a.folder.split('/')) or len(a.folder.split('/'))<2:
            raise ValueError('请选择 Quiet 顶层库内的项目子目录')
        print(map_folder(a.project, Path(run('quiet','path',a.folder)), a.apply))
        return
    home = a.home.resolve()
    if a.action == 'init':
        print(profile(home))
    elif a.action == 'pair':
        print(pair(home,a.folder,a.id,a.listen,dict(p.split('=',1) for p in a.peer),a.apply))
    else:
        check_share(home)
        os.execvp('syncthing',['syncthing','serve','--home',str(home),'--no-browser','--no-upgrade','--no-restart'])


if __name__ == '__main__':
    main()
