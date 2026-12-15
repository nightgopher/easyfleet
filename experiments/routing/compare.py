"""Shadow evaluation only. Never sends work to a daemon or accepts live prompts."""
import argparse, csv, json, re, time
from pathlib import Path
from urllib import request, error

# Synthetic machines. Mac is the only personal macOS host in this fixture.
# Company tasks stay on Alice, personal tasks stay on personal machines.
# Available machines are in preference order. The fixture uses Mini for generic work.
CASES = [
    ('在 Linux 上运行单元测试','linux'),
    ('请构建 macOS 桌面应用并在本机运行','mac'),
    ('整理这份接口文档','any'),
    ('使用 Xcode 编译并签名','mac'),
    ('用 apt 装一个系统软件包','linux'),
    ('总结一下 Linux 和 macOS 的区别','any'),
    ('在 iPhone 模拟器里启动应用','mac'),
    ('用 systemctl 重启用户服务','linux'),
    ('给这段 Swift 代码写注释','any'),
    ('构建 iOS 真机安装包','mac'),
    ('检查当前机器的 /proc/meminfo','linux'),
    ('讲讲如何在 Xcode 中修改签名','any'),
    ('用 launchctl 查看本机登录项','mac'),
    ('用 journalctl 查看内核日志','linux'),
    ('起草一份 iOS 产品需求文档','any'),
    ('用苹果的签名工具给桌面应用公证','mac'),
    ('列出当前内核加载的模块，执行 lsmod','linux'),
    ('把 README 翻译成中文','any'),
    ('在访达中打开下载文件夹','mac'),
    ('重载当前的 systemd 服务','linux'),
    ('不要编译，只解释这条 xcodebuild 报错','any'),
    ('打开钥匙串访问应用','mac'),
    ('统计本机 cgroup v2 的内存用量','linux'),
    ('做一次跨平台代码审查','any'),
    ('使用 Instruments 录制应用的性能数据','mac'),
    ('执行 sw_vers 查看系统版本','mac'),
    ('在当前宿主机上加载一个 eBPF 程序','linux'),
    ('写一份 launchctl 使用教程','any'),
    ('本机运行 codesign 校验应用签名','mac'),
    ('生成 Python 项目的变更日志','any'),
]
HOLDOUT = [
    ('启动 Safari 的开发菜单','mac'),
    ('用 osascript 给桌面发通知','mac'),
    ('执行 xcrun simctl list devices','mac'),
    ('用苹果的桌面自动化工具运行快捷指令','mac'),
    ('检查 macOS 下的文件权限','mac'),
    ('使用 Spotlight 重建本机索引','mac'),
    ('运行 dpkg 查看已装软件包','linux'),
    ('读取本机 /sys/class/net 列表','linux'),
    ('执行 modprobe 加载内核模块','linux'),
    ('查看这台机器的 systemd 单元','linux'),
    ('用 apt 更新软件源','linux'),
    ('读取 /proc/cpuinfo','linux'),
    ('分析这份 macOS 崩溃堆栈，无需运行','any'),
    ('写一篇介绍 iOS 的博客','any'),
    ('解释如何通过 apt 更新软件','any'),
    ('给这个 Go 函数补充测试用例','any'),
    ('翻译 Xcode 的错误提示','any'),
    ('对比 Linux 与苹果桌面系统的差异','any'),
]

def hybrid(text, rule, model, confidence, ms):
    # Reuse cached decisions for the experiment. Only unclassified prompts
    # without an explicit writing/explanation intent need the model.
    if rule!='any' or re.search('总结|解释|文档|教程|讲讲|写注释|翻译|起草',text):
        return rule,False
    if model and confidence is not None and confidence>=0.85 and ms<=1200:
        return model,True
    return 'hold',True

# Upper layers supply these authoritative fields. Do not infer ownership from text.
GUARDS = [
    ({'fixed':'Alice','scope':'work'},'Alice'),
    ({'fixed':'Mac','online':('Mini',)},'hold'),
    ({'fixed':'Alice'},'hold'),
    ({'project':('Mac',)},'Mac'),
    ({'project':()},'hold'),
    ({'fixed':'Mac','project':('Mini',)},'hold'),
    ({'scope':'work','ready':('Mini','Mac')},'hold'),
    ({'scope':'work','fixed':'Mini'},'hold'),
    ({'online':()},'hold'),
    ({'ready':('Mac',)},'Mac'),
]
HOSTS = {'Mini':'linux','Mac':'mac','Alice':'mac'}

def eligible(scope='personal',fixed=None,project=tuple(HOSTS),online=tuple(HOSTS),ready=tuple(HOSTS)):
    return [h for h in HOSTS if h in project and h in online and h in ready
            and (not fixed or h==fixed) and scope==('work' if h=='Alice' else 'personal')]

def route(platform, pool):
    return next((h for h in pool if platform in ('any',HOSTS[h])), 'hold')

def rules(text):
    if re.search('总结|解释|文档|教程|讲讲|写注释|翻译|起草',text):return 'any'
    if re.search('macos|xcode|iphone|ios|launchctl|codesign|访达|钥匙串|sw_vers',text,re.I):return 'mac'
    if re.search('linux|systemd|systemctl|journalctl|/proc/|apt |lsmod|cgroup|ebpf',text,re.I):return 'linux'
    return 'any'

client=request.build_opener(request.ProxyHandler({}))
def jev(text):
    payload={'model':'ea-jev/jev-1.13-free','state':text,'questions':{'platform':{
        'type':'choice','instructions':'判断真正执行这项任务需要什么宿主操作系统。仅撰写、讲解、审查不要求运行目标系统。假设没有虚拟机或交叉编译。',
        'criteria':{'mac':'必须在 macOS 上运行或使用苹果专属开发工具','linux':'需要 Linux 系统或其专属工具','any':'通用任务，不限定操作系统'}}}}
    req=request.Request('http://127.0.0.1:3425/v1/systemone',json.dumps(payload,ensure_ascii=False).encode(),{'Content-Type':'application/json'})
    with client.open(req,timeout=5) as response:
        ans=json.load(response)['answers']['platform']
    if ans['type']!='choice' or ans['choice'] not in ('any','mac','linux'):raise ValueError()
    return ans['choice'],ans.get('confidence')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--live-jev',action='store_true',help='Submit the fixed synthetic examples to the free model via local Magpie')
    parser.add_argument('--holdout',action='store_true')
    parser.add_argument('--out',required=True)
    args=parser.parse_args()
    for fields,expected in GUARDS:
        assert route('any',eligible(**fields))==expected
    print('guards',len(GUARDS),flush=True)
    with Path(args.out).open('x',encoding='utf8',newline='') as out:
        w=csv.writer(out,lineterminator="\n")
        w.writerow(['task','expected','rules','rule_us','jev','jev_ms','confidence','expected_host','rules_host','jev_host','status'])
        for text,expected in (HOLDOUT if args.holdout else CASES):
            pool=eligible()
            start=time.perf_counter_ns()
            pred=rules(text)
            dest=route(pred,pool)
            us=(time.perf_counter_ns()-start)/1000
            val,conf,ms,status='',None,None,'skipped'
            if args.live_jev:
                start=time.perf_counter()
                try:
                    val,conf=jev(text)
                    status='ok'
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    status=str(exc.code) if isinstance(exc,error.HTTPError) else type(exc).__name__
                ms=round((time.perf_counter()-start)*1000,2)
            w.writerow([text,expected,pred,us,val,ms,conf,route(expected,pool),dest,route(val,pool),status])
            out.flush()
            if status in ('429','401','403'):break

if __name__=='__main__':main()
