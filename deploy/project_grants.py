"""Private Mini adapter for Magpie's local gateway-key CLI. No key on the web API."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

MODELS = ("auto/glm-5.3-flash", "auto/glm-5.3-flashx", "ea-easycode/deepseek-flash")
ROOT = Path.home() / ".local/share/ea-magpie"
STORE = Path.home() / ".config/easyfleet/model-grants"


def command(*args):
    return subprocess.check_output([ROOT / "bin/magpie", "gateway-key", *args],
        cwd=ROOT, env=dict(os.environ, HOME=str(ROOT)), text=True,
        stderr=subprocess.DEVNULL, timeout=6).strip()


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        try:
            json.dump(data, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def manage(req, run=command):
    owner, project, action = req["owner"], req["project"], req["action"]
    if not all(re.fullmatch("[a-zA-Z0-9-]{1,80}", s) for s in (owner, project)):
        raise ValueError()
    label = "FleetProject-" + hashlib.sha256((owner+"\0"+project).encode()).hexdigest()[:24]
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STORE / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = STORE / (label + ".json")
        state = json.loads(path.read_text()) if path.exists() else {"revision": 0}

        def find():
            lines = run("list").splitlines()
            if not lines or lines[0].split()[:2] != ["ID", "NAME"]:
                raise ValueError()
            keys = [x.split() for x in lines if x.split()[1:2] == [label]]
            if len(keys) > 1:
                raise ValueError()
            return keys[0] if keys else []

        row = find()
        if action != "status" and req.get("revision") != state["revision"]:
            return {"conflict": True}
        if action == "revoke":
            if row:
                if state.get("id", row[0]) != row[0]:
                    raise ValueError()
                run("remove", row[0])
                if find():
                    raise ValueError()
            state = {"revision": state["revision"]+1}
            save(path, state)
            row = []
        elif action == "enable":
            model, tokens = req["model"], req["daily"]
            if row or state.get("id") or model not in MODELS or type(tokens) != int or not 1 <= tokens <= 20000000:
                raise ValueError()
            try:
                secret = run("add", label)
                row = find()
                if not row or not re.fullmatch(r"[!-~]{16,4096}", secret):
                    raise ValueError()
                key = row[0]
                for name, value in (("admin","off"), ("issuer","off"), ("mcp","none"),
                                    ("memory","off"), ("quotas","off"), ("models",model)):
                    run(name, key, value)
                run("limit", key, "add", "day", "--tokens", str(tokens), "--cache-reads")
                state = dict(id=key, secret=secret, model=model, daily=tokens,
                             revision=state["revision"]+1)
                save(path, state)
            except Exception:
                row = find()
                if row:
                    run("remove", row[0])
                raise
        elif action not in ("status","sync"):
            raise ValueError()
        result = dict(revision=state["revision"], enabled=False, models=MODELS)
        if not row and not state.get("id"):
            return result
        if not row or state.get("id") != row[0] or row[2] != "enabled" or state.get("model") not in MODELS:
            return dict(result, drift=True)
        budget = run("limit", row[0], "list")
        usage = re.search(r"^Tokens +([0-9,]+) used of ([0-9,]+),", budget, re.M)
        if (not usage or int(usage[2].replace(",", "")) != state["daily"]
                or "Window  this day," not in budget or "cache reads)" not in budget
                or run("models", row[0]) != label + ": only " + state["model"]):
            return dict(result, drift=True)
        result.update(enabled=True, daily=state["daily"], model=state["model"],
                      used=int(usage[1].replace(",", "")))
        if action in ("enable","sync"):
            result["secret"] = state["secret"]
        return result


if __name__ == "__main__":
    if sys.stdout.isatty():
        sys.exit(2)
    try:
        print(json.dumps(manage(json.load(sys.stdin))))
    except Exception:
        sys.exit(1)
