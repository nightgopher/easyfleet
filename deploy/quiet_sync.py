"""Sync only the enrolled personal vault. Never log CLI output or note contents."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

def sync():
    state = Path.home()/".local/state/easyfleet"
    state.mkdir(mode=0o700,parents=True,exist_ok=True)
    quiet = Path.home()/".local/bin/quiet"
    def run(*args):
        return subprocess.check_output([quiet,"sync",*args],stderr=subprocess.DEVNULL,timeout=80)
    def folder():
        status=json.loads(run("status","--json"))
        matches=[f for f in status["folders"] if f["name"]=="personal-vault"]
        if (status["account"]["state"]!="signed_in" or len(matches)!=1
                or matches[0]["library"]!=os.environ["QUIET_LIBRARY"]):
            raise ValueError()
        return matches[0]
    with (state/"quiet.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        report=dict(ok=False,synced=0,conflicts=0)
        try:
            f=folder()
            run("now",f["name"])
            f=folder()
            report["conflicts"]=f["conflicts"]
            if f["state"]["state"]=="synced" and not report["conflicts"]:
                report.update(ok=True,synced=int(time.time()))
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
            pass
        with tempfile.NamedTemporaryFile(mode="w",dir=state,delete=False) as tmp:
            json.dump(report,tmp)
        os.replace(tmp.name,state/"quiet.json")
        return report["ok"]

if __name__=="__main__":
    raise SystemExit(0 if sync() else 1)
