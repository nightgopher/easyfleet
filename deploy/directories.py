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
if (BASE != "--once" and not BASE.startswith("https://")) or not ROOTS:
    raise SystemExit("HTTPS endpoint and allowed folders required")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def post(route, payload):
    request = urllib.request.Request(BASE + "/_directories/" + route,
        data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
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
        info = dict(kind="git", head=head, branch=branch, repo=origin)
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
        children.clear()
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


def execute(job):
    parts, op = job["parts"], job.get("op", "")
    if not isinstance(parts, list) or not 1 <= len(parts) <= 40 or parts[0] not in ROOTS or any(
            not isinstance(p, str) or not p or p.startswith(".") or "/" in p or "\0" in p for p in parts):
        raise ValueError()
    if not op:
        return listing(parts, job.get("inspect") is True)
    repo = job.get("repo", "")
    if not re.fullmatch("[0-9a-f]{64}", repo):
        raise ValueError()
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
