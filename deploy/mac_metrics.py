"""Report macOS aggregate metrics only. No process, file or session inventory."""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def run(*args):
    return subprocess.check_output(args, text=True, timeout=8, env={"LC_ALL":"C"})

def sample():
    top = run("/usr/bin/top", "-l", "2", "-n", "0", "-s", "1")
    idle = float(re.findall(r"([\d.]+)% idle", top)[-1])
    vm = run("/usr/bin/vm_stat")
    page = int(re.search(r"page size of (\d+)", vm)[1])
    pages = sum(int(re.search(r"Pages " + name + r":\s+(\d+)", vm)[1])
                for name in ("active", "wired down", "occupied by compressor"))
    total = int(run("/usr/sbin/sysctl", "-n", "hw.memsize"))
    disk = os.statvfs("/System/Volumes/Data")
    boot = int(re.search(r"sec = (\d+)", run("/usr/sbin/sysctl", "-n", "kern.boottime"))[1])
    return dict(CPU=round(100-idle, 2), Load=os.getloadavg(), Uptime=int(time.time())-boot,
                Memory=dict(Used=pages*page, Total=total),
                Disk=dict(Used=(disk.f_blocks-disk.f_bavail)*disk.f_frsize,
                          Total=disk.f_blocks*disk.f_frsize))

if __name__ == "__main__":
    if sys.argv[1] == "--check":
        print(json.dumps(sample()))
        sys.exit()
    if not sys.argv[1].startswith("https://"):
        sys.exit("HTTPS required")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    while True:
        start = time.monotonic()
        try:
            request = urllib.request.Request(sys.argv[1] + "/_directories/metrics",
                data=json.dumps(sample()).encode(), headers={"Content-Type":"application/json"})
            with opener.open(request, timeout=10) as response:
                if response.status != 204:
                    raise ValueError("unexpected status")
        except Exception as exc:
            print(type(exc).__name__, file=sys.stderr)
        time.sleep(max(1, 30-(time.monotonic()-start)))
