"""Read only two designated notes for the opted-in owner's Meter role."""
from datetime import datetime
import fcntl
import json
from pathlib import Path
import re
import subprocess
import time
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('Asia/Shanghai')
PROGRESS = re.compile(r'开发进[度展]|开发.{0,8}(?:情况|咋样|怎样|怎么样|到哪|如何)|'
                      r'进度|进展|最近.{0,8}(?:改|更新|合[并入])|改了什么|代码.{0,6}(?:变化|更新)|'
                      r'(?:项目|现在|目前|最近|meter).{0,6}(?:咋样|怎么样|什么情况|啥情况|到哪了)|'
                      r'上线了|发布了|测过|验收了吗|开发得|开发的怎么样|主线|合入', re.I)
DELIVERY = re.compile(r'上线|发布了|验收了|测过|测完|测试通过|部署了|客户.{0,4}(用上|能用)')
STATUS = re.compile(r'(?:现在|最近|目前|最新).{0,10}(?:问题|风险|故障|异常)|怎么推进|项目现状')
DETAIL = re.compile(r'为什么|为啥|怎么做|如何|建议|方案|风险|问题|异常|故障|谁|原因|反馈|排查|解释|怎么推进|对账|帮我写|拟稿')
FILES = {'qa':'personal-vault/projects/Meter 答疑要点.md',
         'progress':'personal-vault/projects/Meter 开发进度.md'}


def read_note(kind, sensitive, now):
    state = Path.home()/'.local/state/easyfleet'
    with (state/'quiet.lock').open('r') as lock:
        # Let a normal sync finish, but never wait for a full slow sync.
        for attempt in range(21):
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if attempt == 20:
                    raise
                time.sleep(.2)
        now = max(now, time.time())
        health = json.loads((state/'quiet.json').read_text())
        if (health['ok'] is not True or health['conflicts'] != 0
                or not 0 <= now-health['synced'] < 300):
            raise ValueError()
        path = FILES[kind]
        note = json.loads(subprocess.check_output(
            [str(Path.home()/'.local/bin/quiet'), 'read', path, '--json'],
            timeout=3, stderr=subprocess.DEVNULL, text=True))
    text = note['text'].strip()
    if (note['path'] != path or not 1 <= len(text) <= 1600 or sensitive.search(text)
            or re.search(r'\x00|https?://|\[\[|<at\b|\x60\x60\x60', text, re.I)):
        raise ValueError()
    return text


def progress(text, now, scope_only=False):
    match = re.fullmatch(r'## 核对时间\s+(\d{4}-\d\d-\d\d \d\d:\d\d) 北京时间\s+'
                         r'## 已合入主线\s+([^#]{1,700}?)\s+## 核对范围\s+([^#]{1,240})', text)
    if not match:
        raise ValueError()
    stamp, changes, scope = match.groups()
    checked = datetime.strptime(stamp, '%Y-%m-%d %H:%M').replace(tzinfo=ZONE)
    age = now - checked.timestamp()
    if age < 0:
        raise ValueError()
    prefix = '上次核对到 ' if age >= 86400 else '截至 '
    if scope_only:
        return prefix + stamp + '（北京时间）。\n' + scope.strip()
    return (prefix + stamp + '（北京时间），以下改动已合入主线。\n' +
            '\n'.join('· '+line.strip() for line in changes.splitlines() if line.strip()) +
            '\n' + scope.strip() + ('\n此后有没有新变化，还没有更新记录。' if age >= 86400 else ''))


def enrolled(bot_path, role):
    try:
        gate = bot_path.with_suffix('.meter-vault')
        if (role.get('name') != 'Meter 项目专家' or role.get('runtime') not in ('mini','alice-pi','mac-pi')
                or not gate.is_file() or gate.is_symlink() or gate.stat().st_mode & 0o077
                or not role.get('id') or gate.read_text().strip() != role['id']
                or bot_path.with_suffix('.meter').read_text().strip() != role['id']):
            return False
    except (OSError, UnicodeError):
        return False
    return True


def source_question(text):
    # Restrict implicit references to a whole utterance. Named chats, other
    # subjects, inbox commands and quoted drafts retain their own routes.
    q = re.sub(r'[\s，。！？、,.!?…～~]', '', text).lower()
    q = re.sub(r'^(?:不是|不对吧?|等一下|所以|那|但是|我问的是)[啊呀吧呢]*', '', q) or q
    q = re.sub(r'^(?:你|刚才|刚|上面|上条|上一条|这个结论|这个|这|到底|具体|是)+', '', q)
    q = q.rstrip('呀啊哦呢吗吧嘛哇哈')
    if re.fullmatch(r'(?:搞错了|不对|错了|答非所问|看错了|看的是哪一份)', q):
        return True
    return bool(re.fullmatch(
        r'(?:看|查|读|参考|引用|根据|依据|用|基于)(?:了|到|的|是|过)*'
        r'(?:啥|什么|哪[些个份条里儿]?)(?:的)?'
        r'(?:资料|数据|文档|记录|信息|代码|仓库|版本|来源|内容|时间|得出的)?|'
        r'(?:看的|看过|看了|查了|读了|读的|用的)(?:是)?(?:代码|仓库|文档|知识库|git|飞书消息|收件箱)(?:还是(?:代码|仓库|文档|知识库|git|飞书消息|收件箱))?|'
        r'(?:数据|信息|内容|结论|结果|资料)?(?:来源|出处|依据)(?:是什么|是啥|在哪[里儿]?|是什么时候的)?|'
        r'(?:数据|信息|内容|资料)?(?:是)?从哪[里儿]?(?:来|看|查|读|找|拿)(?:到|来)?的?|'
        r'(?:数据|资料|记录)?(?:什么时间|什么时候|哪天|哪一天|几号)(?:更新|核对|查|看)?的?', q))


def provenance(source, evidence):
    # Preserve the actual inputs of the turn, never re-read a changed document.
    if not source:
        answer = '上条回答参考了 Meter 专家保存的项目摘要。'
    else:
        label, note, direct = source
        title = 'Meter ' + label.removesuffix('暂不可用')
        if label.endswith('暂不可用'):
            answer = '上次没读到共享知识库里的《'+title+'》。'
            if not direct:
                answer += '回答用的是专家原有的项目摘要。'
        else:
            answer = '我看的是共享知识库里的《'+title+'》。'
            if label == '开发进度':
                stamp = re.search(r'\d{4}-\d\d-\d\d \d\d:\d\d', note)
                if stamp:
                    answer += '这份记录核对到北京时间 '+stamp[0]+'。'
    if evidence:
        answer += f'还参考了 {evidence} 条提到 Meter 的来信，内容有待核实。'
    return answer + '当时没有直接查代码仓库或客户现场。'


def lookup(bot_path, role, question, sensitive):
    """None means not enrolled. An enrolled but unavailable source is explicit."""
    if not enrolled(bot_path, role):
        return
    delivery = bool(DELIVERY.search(question))
    current = delivery or bool(PROGRESS.search(question) or STATUS.search(question))
    direct = current and not (DETAIL.search(question) or STATUS.search(question))
    now = time.time()
    try:
        if current:
            scope_only = delivery and direct and not re.search('进度|进展|改了|更新|开发', question)
            result = progress(read_note('progress', sensitive, now), now, scope_only)
            return ('开发进度', result, direct)
        return ('答疑要点', read_note('qa', sensitive, now), False)
    except (OSError, ValueError, KeyError, AttributeError, TypeError, subprocess.SubprocessError):
        if current:
            return ('开发进度暂不可用', '这次没读到共享库里的开发进度，暂时无法确认最新改动或上线情况。', True)
        return ('答疑要点暂不可用', '', False)
