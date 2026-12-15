"""List visible directory names on demand. No shell, file reads or writes."""
import json
import os
import sys
import time
import urllib.request

BASE = sys.argv[1]
ROOTS = set(sys.argv[2:])
if not BASE.startswith("https://") or not ROOTS:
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

def listing(parts):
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
        with os.scandir(fd) as entries:
            names = sorted((e.name for e in entries if not e.name.startswith(".")
                            and e.is_dir(follow_symlinks=False)), key=str.casefold)
        return {"path": os.path.join(home, *parts), "names": names}
    finally:
        os.close(fd)

if __name__ == "__main__":
    delay = 1
    while True:
        try:
            job = post("next", {})
            if job:
                result = {"id": job["id"]}
                try:
                    result.update(listing(job["parts"]))
                except (OSError, ValueError, TypeError):
                    pass
                post("result", result)
            delay = 1
        except Exception:
            time.sleep(delay)
            delay = min(30, delay * 2)
