"""Browse authorized roots, match checkouts and provision new copies on request."""
import hashlib
import json
import re
import subprocess
import urllib.parse
import os
import sys
import time
import urllib.request

BASE = sys.argv[1]
ROOTS = set(sys.argv[2:])
if (BASE not in ("--once","--quiet") and not BASE.startswith("https://")) or not ROOTS:
    raise SystemExit("HTTPS endpoint and allowed folders required")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def post(route, payload):
    request = urllib.request.Request(BASE + "/_directories/" + route,
        data=json.dumps(payload, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    with opener.open(request, timeout=40) as response:
        if response.status != 204:
            return json.loads(response.read(65536))

def fingerprint(remote):
    # Only network remotes identify a repository.
    remote = re.sub(r"^(?:[^/@:]+@)?([a-zA-Z0-9.-]+):(?=[^/])", r"ssh://\1/", remote)
    url = urllib.parse.urlsplit(remote)
    if url.scheme not in ("https", "ssh", "git", "http") or not url.hostname:
        return ""
    path = re.sub(r"\.git$", "", url.path.rstrip("/"))
    if not path:
        return ""
    port = ":" + str(url.port) if url.port else ""
    return hashlib.sha256((url.hostname.lower() + port + path).encode()).hexdigest()


def inspect_checkout(fd, path):
    try:
        # Only normal checkout roots. Never follow a worktree pointer outside the allowed tree.
        try:
            gitfd = os.open(".git", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            return {"kind": "folder"}
        os.close(gitfd)
        env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
               "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"}
        def git(*args, optional=False):
            result = subprocess.run(["/usr/bin/git", "-c", "core.fsmonitor=false",
                "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false", *args],
                cwd=path, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=3)
            if optional and result.returncode == 1:
                return ""
            result.check_returncode()
            return result.stdout.decode("utf-8", "replace").strip()
        if not os.path.samestat(os.fstat(fd), os.stat(path)) or not os.path.samefile(git("rev-parse", "--show-toplevel"), path):
            return {"kind": "unknown"}
        head = git("rev-parse", "--verify", "HEAD")
        branch = git("symbolic-ref", "--short", "-q", "HEAD", optional=True)
        origin = fingerprint(git("config", "--local", "--no-includes", "--get", "remote.origin.url", optional=True))
        info = dict(kind="git", head=head, branch=branch, repo=origin, handoff=True)
        if git("config", "--name-only", "--get-regexp", "^filter[.]", optional=True):
            return info
        info["dirty"] = bool(git("status", "--porcelain=v1", "--untracked-files=normal", "--ignore-submodules=dirty"))
        return info
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"kind": "unknown"}


def listing(parts, inspect=False):
    if not isinstance(parts, list) or not 1 <= len(parts) <= 40 or parts[0] not in ROOTS:
        raise ValueError()
    home = os.path.expanduser("~")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(home, flags)
    try:
        for part in parts:
            if not part or part.startswith(".") or "/" in part:
                raise ValueError()
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if inspect:
            path = os.path.join(home, *parts)
            return {"path": path, "names": [], "git": inspect_checkout(fd, path)}
        with os.scandir(fd) as entries:
            names = sorted((e.name for e in entries if not e.name.startswith(".")
                            and e.is_dir(follow_symlinks=False)), key=str.casefold)
        return {"path": os.path.join(home, *parts), "names": names}
    finally:
        os.close(fd)

# Only expose a canonical HTTPS path for approved hosts on explicit origin lookup.
# No local path transport, userinfo, ports, redirects or recursive submodules.
HOSTS = {"github.com", "gitlab.com"}
try:
    with open(os.path.expanduser("~/.config/easyfleet/git-hosts"), encoding="utf-8") as config:
        HOSTS.update(line.strip().lower() for line in config
                     if re.fullmatch(r"[A-Za-z0-9.-]+", line.strip()))
except FileNotFoundError:
    pass

def clone_url(remote):
    remote = re.sub(r"^git@([A-Za-z0-9.-]+):", r"https://\1/", remote)
    remote = re.sub(r"^ssh://git@", "https://", remote)
    match = re.fullmatch(r"https://([A-Za-z0-9.-]+)/((?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)+[A-Za-z0-9_-][A-Za-z0-9_.-]*)/?", remote)
    if not match or match[1].lower() not in HOSTS:
        return ""
    return "https://" + match[1].lower() + "/" + re.sub(r"\.git$", "", match[2]) + ".git"


def find_repos(parts, repo):
    base = os.path.join(os.path.expanduser("~"), *parts)
    listing(parts, True)
    matches, partial = [], False
    deadline = time.monotonic() + 7
    def skipped(_):
        nonlocal partial
        partial = True
    for path, children, files, fd in os.fwalk(base, onerror=skipped, follow_symlinks=False):
        if time.monotonic() > deadline:
            partial = True
            break
        children[:] = [n for n in children if not n.startswith(".") and n not in
                       ("node_modules", "vendor", "venv", "__pycache__", "target", "dist", "build")]
        if ".git" in files:
            children.clear()
            continue
        try:
            config = os.open(".git", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            continue
        except OSError:
            partial = True
            continue
        # A normal checkout may contain independent repositories. Keep walking
        # visible children, still pruning .git metadata and worktree pointers.
        try:
            raw = os.open("config", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=config)
            with os.fdopen(raw, "rb") as stream:
                # A cheap prefilter. The full checkout is independently inspected before binding.
                content = stream.read(262145)
                if len(content) > 262144:
                    partial = True
                    continue
                urls = re.findall(rb'(?im)^\s*url\s*=\s*"?([^"\s]+)', content)
                if any(fingerprint(url.decode("utf-8", "replace")) == repo for url in urls):
                    relative = os.path.relpath(path, base)
                    candidate = parts + ([] if relative == "." else relative.split(os.sep))
                    if listing(candidate, True)["git"].get("repo") == repo:
                        matches.append(candidate)
                        if len(matches) >= 2:
                            break
        except (ValueError, OSError):
            partial = True
        finally:
            os.close(config)
    return dict(path=base, names=[], matches=matches, status="partial" if partial else "searched")


def staged_bundle(repo, head):
    # Optional one-shot import, provisioned outside the browser by the device owner.
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
        return None
    item = os.path.expanduser("~/.local/share/easyfleet/inbox/") + repo + "-" + head + ".bundle"
    if os.path.isfile(item) and not os.path.islink(item) and os.stat(item).st_uid == os.getuid():
        return item
    return None


def clone_repo(parts, url, repo, bundle=None, head=""):
    if not url or clone_url(url) != url or fingerprint(url) != repo or len(parts) < 2:
        raise ValueError()
    # Reserve a new directory exclusively. Never pull, reset or delete an existing copy.
    path = os.path.join(os.path.expanduser("~"), *parts)
    listing(parts[:1], True)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(os.path.expanduser("~"), flags)
    def outcome(code):
        return dict(path=path, names=[], status=code)
    try:
        for i, name in enumerate(parts):
            if i:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    if i == len(parts)-1:
                        return outcome("occupied")
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if not os.path.samestat(os.fstat(fd), os.stat(path)):
            raise ValueError()
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https",
                   GIT_LFS_SKIP_SMUDGE="1")  # preserve system credential helpers for HTTPS
        if bundle:
            env["GIT_ALLOW_PROTOCOL"] = "file"
        try:
            run = subprocess.run(["/usr/bin/git", "-c", "core.hooksPath=/dev/null",
                "-c", "http.followRedirects=false", "clone", "--quiet", "--no-recurse-submodules",
                "--", bundle or url, "."], cwd=path, env=env, timeout=32, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if run.returncode == 0:
                if bundle:
                    actual = subprocess.check_output(["/usr/bin/git", "rev-parse", "HEAD"],
                        cwd=path, env=env, timeout=3).decode().strip()
                    if actual != head:
                        return outcome("unverified")
                    subprocess.run(["/usr/bin/git", "remote", "set-url", "origin", url],
                        cwd=path, env=env, timeout=3, check=True)
                result = listing(parts, True)
                result["status"] = "cloned" if result["git"].get("repo") == repo else "unverified"
                if bundle and result["status"] == "cloned":
                    try:
                        os.unlink(bundle)
                    except OSError:
                        pass
                return result
            error = "auth" if re.search(b"Username|authentication|403|denied|not found", run.stderr, re.I) else "failed"
        except subprocess.TimeoutExpired:
            error = "timeout"
        try:
            if os.path.samestat(os.fstat(fd), os.stat(path)):
                os.rmdir(path)  # only the empty leaf created by this attempt
        except OSError:
            pass
        return outcome(error)
    finally:
        os.close(fd)


# Only Quiet resolves documents. Never turn a browser value into a filesystem path.
def quiet(*args, markdown=None):
    from pathlib import Path
    return json.loads(subprocess.check_output(
        [str(Path.home()/".local/bin/quiet"), *args, "--json"],
        input=markdown, timeout=4, stderr=subprocess.DEVNULL, text=True))


def quiet_catalog(sources):
    legacy = {v["note"]: k for k, v in sources.items() if not v.get("start") and not v.get("end")}
    catalog = {}
    for item in quiet("ls", "-r"):
        path, kind = item["path"], item["kind"]
        if BASE=="--quiet" and not (path=="personal-vault" or path.startswith("personal-vault/")):
            continue
        if kind not in ("folder", "md", "doc") or item.get("available") is False:
            continue
        uid = item.get("id") or item.get("key")
        if not uid:
            continue
        ident = "q-" + hashlib.sha256((path+"\0"+uid).encode()).hexdigest()[:32]
        if kind != "folder":
            ident = legacy.get(path, ident)
        catalog[ident] = dict(note=path, title=item.get("title") or path.rsplit("/",1)[-1],
                              uid=uid, modified=item.get("modified", ""), folder=kind=="folder")
    return catalog


def browse_quiet(req, catalog):
    parent = req.get("folder")
    if parent and not catalog.get(parent, {}).get("folder"):
        return dict(error="目录已变化，请重新打开 Quiet")
    prefix = catalog[parent]["note"] + "/" if parent else ""
    query = req.get("query","").strip().casefold()
    rows = []
    for ident, item in catalog.items():
        name = item["note"].removeprefix(prefix)
        if not item["note"].startswith(prefix) or ("/" in name and not query) or query not in name.casefold():
            continue
        row = dict(id=ident, name=name, folder=item["folder"])
        if item["folder"]:
            children = [k for k,v in catalog.items() if not v["folder"] and v["note"].startswith(item["note"]+"/")]
            row.update(count=len(children), items=children if len(children)<=6 else [])
        rows.append(row)
    rows.sort(key=lambda r:(not r["folder"],r["name"].casefold()))
    start = max(0, req.get("offset",0))
    return dict(rows=rows[start:start+30], total=len(rows))


# Short-lived previews belong to this helper instance. Restarting invalidates them.
_previews = {}


def decision_action(req, selected, catalog):
    import secrets
    now = time.monotonic()
    for key in list(_previews):
        if _previews[key][0] < now:
            del _previews[key]
    project = req["project"]
    commit = req["action"] == "commit"
    if commit:
        saved = _previews.get(req.get("ticket"))
        if not saved or len(saved)!=8 or saved[1] != project:
            return dict(error="预览已失效，请核对文档后重新预览")
        _, _, ident, uid, path, rev, markdown, marker = saved
    else:
        ident = req.get("destination")
    item = catalog.get(ident)
    if ident not in selected or not item or item["folder"]:
        return dict(error="请先在 Agent 配置中保存目标文档")
    if commit and (item["uid"],item["note"]) != (uid,path):
        return dict(error="目标已变化，请重新预览")
    uid, path = item["uid"], item["note"]
    quiet("outline",uid)
    current = quiet("read",uid)
    if current["path"] != path:
        return dict(error="文档位置已变化，请重新选择")
    if not commit:
        text = req.get("decision","").strip()
        meeting = req["action"]=="meeting-preview"
        if not text or len(text)>(4000 if meeting else 1600) or "\0" in text:
            return dict(error="请填写 1 至 4000 字的纪要" if meeting else "请填写 1 至 1600 字的决策内容")
        rev = current["rev"]
        marker = "EF-" + hashlib.sha256((project+("meeting" if meeting else "")+"\0"+text).encode()).hexdigest()[:16]
        markdown = ("## 会议纪要 · " if meeting else "## 已确认决策 · ")+time.strftime("%Y-%m-%d")+" · "+marker+"\n\n"+text
    if marker in current["text"]:
        return dict(written=True, existing=True, path=path)
    if commit and rev != current["rev"]:
        return dict(error="原文已更新，未写入。请核对最新内容后重新预览")
    args = ["insert",uid,"--end","--expect-rev",rev,"--md","-"]
    if not commit:
        dry = quiet(*args,"--dry-run",markdown=markdown)
        if dry.get("committed") is not False or dry["path"] != path:
            return dict(error="Quiet 未能预览追加内容")
        ticket = secrets.token_urlsafe(32)
        if len(_previews)>=64:
            del _previews[next(iter(_previews))]
        _previews[ticket] = (now+300,project,ident,uid,path,rev,markdown,marker)
        return dict(ticket=ticket, path=path, markdown=markdown, tail=current["text"][-450:])
    try:
        quiet(*args,markdown=markdown)
        after = quiet("read",uid)
        if after["path"] == path and marker in after["text"] and rev != after["rev"]:
            return dict(written=True,path=path)
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return dict(error="未能核实写入结果，请重新预览核对原文。相同内容会自动去重")


def publish_document(req, catalog):
    """Create only. The server rechecks the private project's binding on both calls."""
    import secrets
    project, folder = req["project"], req.get("folder","")
    if "/" not in folder or not any(x["folder"] and x["note"]==folder for x in catalog.values()):
        return dict(error="请先关联此设备上可访问的 Quiet 项目子目录")
    key, now = req.get("ticket",""), time.monotonic()
    if key:
        saved = _previews.get(key)
        if not saved or len(saved)!=6 or saved[0]<now or saved[1:3] not in ((project,folder),[project,folder]):
            return dict(error="预览已失效，请重新预览")
        _,_,_,name,text,path = saved
    else:
        name, text = req.get("destination","").strip(), req.get("decision","").strip()
        if not re.fullmatch(r'[^.\-\s/\\:\x00-\x1f][^/\\:\x00-\x1f]{0,89}',name) or len(name.encode())>225:
            return dict(error="请填写简短的文档标题，不要包含路径")
        if not text or len(text.encode())>13500 or "\0" in text:
            return dict(error="请填写正文或精简至 13.5 KB 以内")
        path = folder+"/"+name+".md"
    if any(x["note"].casefold()==path.casefold() for x in catalog.values()):
        return dict(error="同名文档已存在，请先在 Quiet 核对，不会覆盖或生成副本")
    args = ["new",name,"--kind","md","--in",folder,"--md","-"]
    dry = quiet(*args,"--dry-run",markdown=text)
    if dry.get("committed") is not False or not dry.get("new") or dry["path"]!=path:
        return dict(error="预览位置已变化，未写入")
    if not key:
        ticket = secrets.token_urlsafe(32)
        if len(_previews)>=64:
            del _previews[next(iter(_previews))]
        _previews[ticket]=(now+300,project,folder,name,text,path)
        return dict(ticket=ticket,path=path,markdown=text)
    del _previews[key]
    written = quiet(*args,markdown=text)
    if written.get("committed") and written["path"]==path:
        current = quiet("read",path)
        if current["path"]==path and current["text"].strip()==text:
            return dict(written=True,path=path,revision=current["rev"])
    return dict(error="写入结果未核实，请检查 Quiet 后再操作")


def message_source(request):
    """Opt in on the reading Mac. A project can see only explicitly assigned group ids."""
    from pathlib import Path
    config = Path.home()/".config/easyfleet/product"/(request["project"]+".groups.json")
    if not config.is_file() or config.is_symlink():
        return dict(error="本机未为此项目启用微信群。请先在管理 Mac 指定允许的群。")
    groups = json.loads(config.read_text())
    if not isinstance(groups, dict) or not all(isinstance(v,str) and re.fullmatch(r"[0-9]+@chatroom",v)
            and 1<=len(k)<=64 for k,v in groups.items()):
        return dict(error="请核对项目群映射")
    if request["action"]=="wx-groups":
        return dict(groups=list(groups))
    group = groups.get(request.get("destination"))
    if not group or len(request.get("query",""))>80:
        return dict(error="请选择已授权的微信群")
    args = {"chat":group,"limit":20,"since":int(time.time())-7*86400}
    if request.get("query"):
        args["keyword"]=request["query"]
    batch = [
        dict(id=1,method="initialize",params={"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"EasyFleet","version":"1"}}),
        dict(method="notifications/initialized"),
        dict(id=2,method="tools/call",params={"name":"wechat_history","arguments":args})]
    try:
        out=subprocess.check_output([str(Path.home()/".local/bin/wx4-mcp")],text=True,timeout=8,
            input="".join(json.dumps(dict(jsonrpc="2.0",**v))+"\n" for v in batch),stderr=subprocess.DEVNULL)
        result=next(x["result"] for x in map(json.loads,out.splitlines()) if x.get("id")==2)
        if result.get("isError"):
            raise ValueError()
        items=json.loads(result["content"][0]["text"])["messages"]
        return dict(messages=[dict(time=m.get("created_at_iso",""), text=m["text"][:480])
                              for m in items[:20] if m.get("chat")==group and m.get("kind")=="text"
                              and m.get("created_at",0)>=args["since"] and m.get("text")])
    except (KeyError,IndexError,TypeError,ValueError,StopIteration,OSError,subprocess.SubprocessError):
        return dict(error="微信只读 MCP 暂不可用，请在目标 Mac 核对工具和快照")


def product_settings(request):
    """Resolve saved excerpts and user-selected Quiet documents. Never accept paths from the UI."""
    import tempfile
    from pathlib import Path
    key = request["project"]
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,80}", key):
        raise ValueError()
    root = Path.home() / ".config/easyfleet/product"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    allow = root / (key + ".sources.json")
    prefs = root / (key + ".json")
    sources = json.loads(allow.read_text()) if allow.exists() else {}
    save = request.get("save")
    settings = save if save is not None else (json.loads(prefs.read_text()) if prefs.exists()
                                             else dict(notes="", sources=[], model=""))
    action = request.get("action","")
    if action in ("wx-groups","wx-history") and BASE not in ("--once","--quiet"):
        return message_source(request)
    if action and (save is not None or action not in ("browse","preview","targets","prepare","meeting-preview","commit","publish")):
        raise ValueError()
    selected = request.get("items",[]) if action=="preview" else settings["sources"]
    if (not isinstance(selected, list) or len(selected) > 6 or len(set(selected)) != len(selected)
            or not isinstance(settings["notes"], str) or len(settings["notes"]) > 1000
            or not isinstance(settings["model"], str) or len(settings["model"]) > 200):
        raise ValueError()
    legacy = list(sources)
    if action or any(i.startswith("q-") for i in selected):
        catalog = quiet_catalog(sources)
        if action=="publish":
            return publish_document(request,catalog)
        if action=="browse":
            return browse_quiet(request,catalog)
        if action=="targets":
            targets = [dict(id=k,path=catalog[k]["note"]) for k in selected
                       if k in catalog and not catalog[k]["folder"]]
            return dict(targets=targets)
        if action in ("prepare","meeting-preview","commit"):
            return decision_action(request,selected,catalog)
        sources.update({k:v for k,v in catalog.items() if not v["folder"] and k in selected})
    if save is not None:
        if not set(selected).issubset(sources):
            raise ValueError()
        with tempfile.NamedTemporaryFile(dir=root, mode="w", delete=False) as tmp:
            json.dump(settings, tmp)
        os.replace(tmp.name, prefs)
    result = []
    for ident in dict.fromkeys(selected + legacy):
        if (request.get("activeOnly") or action=="preview") and ident not in selected:
            continue
        doc = sources.get(ident, {})
        row = dict(id=ident, title=doc.get("title", "来源已移除"))
        result.append(row)
        if doc and not (doc.get("start") or doc.get("end")):
            row.update(writable=True, path=doc["note"])
        if not doc or save is not None:
            continue
        try:
            if doc.get("uid"):
                read = quiet("read",doc["uid"])
                if read["path"] != doc["note"]:
                    raise ValueError()
                body = read["text"]
            else:
                body = subprocess.check_output([str(Path.home()/".local/bin/quiet"), "read", doc["note"]],
                                               timeout=3, stderr=subprocess.DEVNULL, text=True)
            if row.get("writable") and not body.strip():
                row["empty"] = True
            if row.get("writable") and len(body.strip()) > 2400:
                body = "（仅引用文末 2400 字）\n" + body.strip()[-2400:]
                row["partial"] = True
            if doc.get("start"):
                body = body.split(doc["start"], 1)[1]
            if doc.get("end"):
                if doc["end"] not in body:
                    raise ValueError()
                body = body.split(doc["end"], 1)[0]
            if 0 < len(body.strip()) <= 2600:
                row["text"] = body.strip()
                row["revision"] = hashlib.sha256(row["text"].encode()).hexdigest()[:10]
        except (OSError, IndexError, ValueError, subprocess.SubprocessError):
            pass
    return dict(settings=settings, docs=result)


def apply_grant(grant):
    """Local service configuration only. Never put credentials in a project or job result."""
    from pathlib import Path
    import shlex
    import tempfile
    import fcntl
    project, revision = grant["project"], grant["revision"]
    if not re.fullmatch("[a-zA-Z0-9-]{1,80}", project) or type(revision) != int or revision < 1:
        raise ValueError()
    root = Path.home() / ".config/easyfleet/project-models"
    dest = root / (project + ".env")
    if grant.get("check"):
        if dest.exists() and dest.read_text().splitlines()[:1] == ["# revision " + str(revision)]:
            return {"grantStatus":"configured" if grant["enabled"] else "cleared"}
        return {"grantStatus":"pending"}
    lines = ["# revision " + str(revision)]
    if grant["enabled"]:
        if not re.fullmatch(r"[!-~]{16,4096}", grant["secret"]) or not re.fullmatch(
                r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", grant["model"]):
            raise ValueError()
        endpoint = "https://magpie.hwj123hwj.asia" + (":17443" if grant["bound"] else "") + "/v1"
        lines += ["export ENABLE_MAGPIE=1", "export MAGPIE_BASE_URL=" + endpoint,
                  "export MAGPIE_LLM=" + grant["model"],
                  "export MAGPIE_API_KEY=" + shlex.quote(grant["secret"])]
    else:
        lines += ["export ENABLE_MAGPIE=0", "unset MAGPIE_API_KEY MAGPIE_LLM"]
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dest.exists() and int(dest.read_text().splitlines()[0].split()[-1]) > revision:
            raise ValueError()
        with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as f:
            try:
                f.write("\n".join(lines)+"\n")
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, dest)
            finally:
                Path(f.name).unlink(missing_ok=True)
        # An operator can explicitly register a single local LaunchAgent per project.
        service = root / (project + ".launchagent")
        if service.exists():
            label = service.read_text().strip()
            if not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", label):
                raise ValueError()
            subprocess.run(["/bin/launchctl", "kickstart", "-k", "gui/%d/%s" % (os.getuid(), label)],
                           check=True, timeout=6, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"grantStatus":"restarted"}
    return {"grantStatus":"configured" if grant["enabled"] else "cleared"}


def review_checkout(parts, job):
    info = listing(parts, True)
    path, state = info["path"], info["git"]
    if not state.get("repo") or state["repo"] != job.get("repo") or state.get("head") != job.get("head"):
        raise ValueError()
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https",
               GIT_NO_LAZY_FETCH="1", GIT_LFS_SKIP_SMUDGE="1", GIT_ASKPASS="/usr/bin/false")
    def git(*args, timeout=4):
        return subprocess.check_output(["/usr/bin/git", "-c", "core.hooksPath=/dev/null",
            "-c", "core.fsmonitor=false", "-c", "http.followRedirects=false",
            "-c", "submodule.recurse=false", *args], cwd=path, env=env,
            timeout=timeout, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL).decode().strip()

    branch = state.get("branch")
    review = dict(trees=[], tools=[], remote="", status="offline")
    state["review"] = review
    # Only report registered sibling worktrees inside the same authorized parent.
    for block in git("worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(line.partition(" ")[::2] for line in block.split("\0"))
        other = fields.get("worktree", "")
        name = os.path.basename(other)
        if len(parts)<2 or not name or name.startswith(".") or other == path or os.path.dirname(other) != os.path.dirname(path):
            continue
        marker = os.path.join(other, ".git")
        if os.path.realpath(other) != other or os.path.islink(marker) or not os.path.isfile(marker):
            continue
        with open(marker, encoding="utf8") as f:
            pointer = f.readline(4096).strip()
        base = os.path.join(path, ".git", "worktrees")
        if not pointer.startswith("gitdir: ") or os.path.dirname(os.path.realpath(pointer[8:])) != base:
            continue
        tree = dict(name=name, head=fields.get("HEAD",""), branch=fields.get("branch","").replace("refs/heads/",""))
        # Check the provider's backlink as well, without changing the selected checkout.
        admin = os.path.realpath(pointer[8:])
        try:
            with open(os.path.join(admin, "gitdir"), encoding="utf8") as backlink:
                if backlink.readline(4096).strip() != marker:
                    continue
            if "dirty" in state:
                args = ["--git-dir="+admin, "--work-tree="+other]
                if git(*args, "rev-parse", "HEAD") == tree["head"]:
                    tree["dirty"] = bool(git(*args, "status", "--porcelain=v1", "--untracked-files=normal",
                                             "--ignore-submodules=none", timeout=2))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        review["trees"].append(tree)
        if len(review["trees"]) >= 12:
            break
    import shutil
    search = os.pathsep.join([os.environ.get("PATH",""), "/opt/homebrew/bin", "/usr/local/bin", os.path.expanduser("~/.local/bin")])
    for manifest, tool in [("package.json","node"), ("go.mod","go"), ("knowledge/go.mod","go"),
                           ("pyproject.toml","python3"), ("Cargo.toml","cargo")]:
        if os.path.isfile(os.path.join(path,manifest)) and tool not in review["tools"]:
            review["tools"].append(tool)
    review["missing"] = [t for t in review["tools"] if not shutil.which(t, path=search)]
    review["writable"] = os.access(path, os.W_OK)
    sync = job.get("op") == "fast-forward"
    if not branch or (sync and (branch != job.get("branch") or state.get("dirty") is not False)):
        review["status"]="blocked"
        return info
    ref = "refs/heads/"+branch
    url = git("config","--local","--no-includes","--get","remote.origin.url")
    if not url.startswith("https://") or not clone_url(url) or git("remote","get-url","origin") != url:
        review["status"]="unsupported"
        return info
    try:
        line = git("ls-remote","--exit-code","--refs",url,ref,timeout=7)
        tip, actual = line.split()
        if actual != ref or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?",tip):
            raise ValueError()
        review["remote"]=tip
        if tip == state["head"]:
            review["status"]="current"
            return info
        review["status"]="different"
        if not sync:
            return info
        if tip != job.get("next"):
            review["status"]="changed"
            return info
        git("fetch","--quiet","--no-tags","--no-recurse-submodules","--no-write-fetch-head",url,ref+":refs/remotes/origin/"+branch,timeout=21)
        if git("rev-parse","refs/remotes/origin/"+branch) != tip:
            raise ValueError()
        git("merge-base","--is-ancestor",state["head"],tip)
        if listing(parts,True)["git"] != {k:v for k,v in state.items() if k!="review"}:
            raise ValueError()
        if any(os.path.exists(os.path.join(path,".git",n)) for n in
               ("MERGE_HEAD","rebase-apply","rebase-merge","CHERRY_PICK_HEAD","REVERT_HEAD","BISECT_START","sequencer","index.lock")):
            raise ValueError()
        if git("status","--porcelain=v1","--untracked-files=normal","--ignore-submodules=none"):
            raise ValueError()
        git("merge","--ff-only","--no-overwrite-ignore","--no-autostash","--no-edit",tip,timeout=7)
        result=listing(parts,True)
        result["status"]="synced" if result["git"].get("head")==tip and result["git"].get("dirty") is False else "changed"
        return result
    except (ValueError, OSError, subprocess.SubprocessError):
        if sync:
            info["status"]="blocked"
        return info


def library_images(note, text):
    """Only embed small local raster attachments referenced by this document."""
    from pathlib import Path
    import base64
    root = (Path.home()/".local/share/easyfleet-quiet/libraries/personal-vault").resolve()
    parent = root/Path(note).relative_to("personal-vault").parent
    images = {}
    remaining = 3*1024*1024
    refs = re.finditer(r"!\[[^\]\n]*\]\(([^()\s]{1,512})\)", text)
    for index,match in enumerate(refs):
        if index >= 64 or remaining <= 0:
            break
        src = match[1]
        if src in images or ":" in src or src.startswith("/"):
            continue
        try:
            target = (parent/urllib.parse.unquote(src)).resolve(strict=True)
            kind = target.suffix.lower().lstrip(".")
            if kind not in ("png","jpg","jpeg","webp","gif") or not target.is_relative_to(root):
                continue
            if not target.is_file() or target.stat().st_size > remaining:
                continue
            with target.open("rb") as stream:
                data = stream.read(remaining+1)
            if len(data)>remaining:
                continue
            remaining -= len(data)
            mime = "jpeg" if kind=="jpg" else kind
            images[src] = "data:image/"+mime+";base64,"+base64.b64encode(data).decode()
        except (OSError, ValueError, RuntimeError):
            continue
    return images


def local_vectors(query):
    import socket
    from pathlib import Path
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(0.8)
            client.connect(str(Path.home()/".local/state/easyfleet/bge.sock"))
            client.sendall((json.dumps(query)+"\n").encode())
            with client.makefile("rb") as stream:
                return json.loads(stream.read(16384))
    except (OSError,ValueError):
        return None


def ranked_library(catalog, query, by_path):
    import unicodedata
    def compact(text):
        return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",text).casefold())

    vectors = local_vectors(query)
    needle = compact(query)
    pairs = {needle[i:i+2] for i in range(len(needle)-1)}
    ranked = []
    for key, doc in catalog.items():
        path = doc["note"]
        title = compact(re.sub(r"\.md$","",doc["title"],flags=re.I))
        score = 0
        if needle and needle == title:
            score = 10
        elif needle and needle in title:
            score = 5
        elif all(word.casefold() in path.casefold() for word in query.split()):
            score = 2
        elif len(pairs)>=3:
            fraction = sum(pair in title for pair in pairs)/len(pairs)
            if fraction >= 0.4:
                score = fraction
        snippet = (by_path.get(path) or [{}])[0].get("text","")[:210]
        if path in by_path:
            score += 1
        stamp, similarity = (vectors or {}).get(key, (None,0))
        if stamp == doc["modified"] and similarity>=0.52:
            score += 0.35 + 4*(similarity-0.52)
        if score:
            ranked.append((score,key,snippet))
    ranked.sort(key=lambda row:-row[0])
    return dict(matches={key:text for _,key,text in ranked},
                results=[dict(id=k,title=catalog[k]["title"],path=catalog[k]["note"],snippet=text)
                         for _,k,text in ranked[:20]], hybrid=vectors is not None)


def library(req):
    catalog = {k:v for k,v in quiet_catalog({}).items() if not v["folder"]}
    uid = req.get("destination")
    query = req.get("query","").strip()
    if uid:
        doc = catalog.get(uid)
        if not doc:
            return dict(error="文档已移动或不可用，请刷新目录")
        data = quiet("read",doc["uid"])
        if data["path"] != doc["note"] or len(data["text"]) > 1000000:
            return dict(error="文档已移动或过大，请在 Quiet 中打开")
        return dict(text=data["text"],rev=data["rev"],images=library_images(doc["note"],data["text"]))
    if query:
        words = query.split()
        if len(words)>16 or any(w.startswith("-") for w in words):
            return dict(error="请使用不以短横线开头的关键词，最多 16 个")
        hits = quiet("find",*words,"--in","personal-vault","--limit","1000")
        by_path = {row["path"]:row.get("hits") or [] for row in hits["results"]}
        return ranked_library(catalog,query,by_path)
    return dict(rows=[dict(id=k,title=v["title"],path=v["note"],modified=v["modified"])
                      for k,v in catalog.items()])


def local_quiet(req):
    # One process per request. Only short-lived previews cross requests.
    import fcntl
    from pathlib import Path
    state = Path.home()/".local/state/easyfleet"
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/"+str(os.getuid())))/"easyfleet-quiet"
    runtime.mkdir(mode=0o700, exist_ok=True)
    with (state/"quiet.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        health = json.loads((state/"quiet.json").read_text())
        if not health["ok"] or health["conflicts"] or not 0 <= time.time()-health["synced"] < 300:
            return dict(error="Mini 的 Quiet 同步已过期或存在冲突，请先检查同步")
        if req.get("action")=="library":
            return library(req)
        for path in runtime.glob("*.preview"):
            if time.time()-path.stat().st_mtime > 300:
                path.unlink(missing_ok=True)
        if req.get("action")=="commit" or (req.get("action")=="publish" and req.get("ticket")):
            ticket = req.get("ticket","")
            if not re.fullmatch("[a-zA-Z0-9_-]{43}",ticket):
                raise ValueError()
            path = runtime/(ticket+".preview")
            if path.is_file():
                _previews[ticket]=json.loads(path.read_text())
        result = product_settings(req)
        if result.get("ticket"):
            ticket = result["ticket"]
            previews=sorted(runtime.glob("*.preview"),key=lambda p:p.stat().st_mtime)
            for stale in previews[:-63]:
                stale.unlink(missing_ok=True)
            with (runtime/(ticket+".preview")).open("x") as f:
                json.dump(_previews[ticket],f)
        return result


def execute(job):
    if "grant" in job:
        return apply_grant(job["grant"])
    if job.get("product") and BASE != "--once":
        try:
            return {"product": product_settings(job["product"])}
        except (OSError, subprocess.SubprocessError):
            return {"product": dict(error="Quiet 暂不可用，请检查设备连接或重新读取")}
    parts, op = job["parts"], job.get("op", "")
    if not isinstance(parts, list) or not 1 <= len(parts) <= 40 or parts[0] not in ROOTS or any(
            not isinstance(p, str) or not p or p.startswith(".") or "/" in p or "\0" in p for p in parts):
        raise ValueError()
    if not op:
        return listing(parts, job.get("inspect") is True)
    repo = job.get("repo", "")
    if not re.fullmatch("[0-9a-f]{64}", repo):
        raise ValueError()
    if op in ("handoff","fast-forward"):
        return review_checkout(parts,job)
    if op == "find" and len(parts) == 1:
        result = find_repos(parts, repo)
        if staged_bundle(repo, job.get("head", "")):
            result["staged"] = True
        return result
    if op == "import":
        head = job["head"]
        bundle = staged_bundle(repo, head)
        if not bundle:
            raise ValueError()
        return clone_repo(parts, job["url"], repo, bundle, head)
    if op == "clone":
        return clone_repo(parts, job["url"], repo)
    if op == "origin":
        info = listing(parts, True)
        if info["git"].get("repo") != repo:
            raise ValueError()
        raw = subprocess.check_output(["/usr/bin/git", "config", "--local", "--no-includes",
            "--get", "remote.origin.url"], cwd=info["path"], timeout=3, stderr=subprocess.DEVNULL)
        url = clone_url(raw.decode().strip())
        if url and fingerprint(url) == repo:
            info["url"] = url
        info["status"] = "origin"
        return info
    raise ValueError()


if __name__ == "__main__":
    if BASE == "--quiet":
        print(json.dumps({"product": local_quiet(json.load(sys.stdin))}))
        sys.exit(0)
    if BASE == "--once":
        job = json.load(sys.stdin)
        print(json.dumps(dict(execute(job),
                              parts=job["parts"], root="可访问的位置")))
        sys.exit(0)
    delay = 1
    while True:
        try:
            job = post("next", {})
            if job:
                result = {"id": job["id"]}
                try:
                    result.update(execute(job))
                except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                    pass
                post("result", result)
            delay = 1
        except Exception:
            time.sleep(delay)
            delay = min(30, delay * 2)
