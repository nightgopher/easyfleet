"""Build a private LayerFS review branch from exact EasyFleet checkpoints."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys


def review(project_id, refs):
    pattern = r"ef-[a-f0-9]{32}@[a-f0-9]{66}"
    if not 1 <= len(refs) <= 6 or not all(re.fullmatch(pattern, r) for r in refs):
        raise ValueError("需要 1 到 6 个完整的 EasyFleet 分支名@检查点")
    sources = dict(r.split("@") for r in refs)
    if len(sources) != len(refs):
        raise ValueError("同一分支只能选一个检查点")
    config = json.loads(Path(os.environ["FLEET_LAYERFS_CONFIG"]).read_text())
    binary, root = config["binary"], config["root"]
    project = config["projects"][project_id]["project"]
    if (not Path(binary).is_absolute() or str(Path(root).resolve(strict=True)) != root
            or root == "/" or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}/[a-z0-9][a-z0-9_-]{0,62}", project)):
        raise ValueError("请检查设备端 LayerFS 配置")
    env = dict(HOME=os.environ["HOME"], PATH="/usr/bin:/bin:/usr/sbin:/sbin",
               LAYERFS_ROOT=root, LAYERFS_CALLER="easyfleet")

    def call(family, action, *args):
        proc = subprocess.run([binary, family, action, project, *args, "--json"],
                              capture_output=True, cwd=root, env=env, timeout=60)
        data = json.loads(proc.stderr if proc.returncode else proc.stdout)
        if proc.returncode or data.get("error") or data.get("overwritten"):
            paths = data.get("conflicts") or data.get("overwritten") or []
            raise ValueError(f"{family} {action} {data.get('error', '存在覆盖')} {json.dumps(paths, ensure_ascii=False)}")
        return data

    for branch, checkpoint in sources.items():
        if call("branch", "get", branch)["commit"] != checkpoint:
            raise ValueError(f"{branch} 已变化，请重新选择检查点")
    name = "review-" + secrets.token_hex(10)
    base = head = call("branch", "fork", name, "main")["commit"]
    print(f"审查分支 {name} · 基线 {base}", file=sys.stderr)
    # LayerFS 2.0.2 merge takes branch names. Pin the reviewed revisions
    # with private forks so later writes to a conversation cannot enter.
    for index, (branch, checkpoint) in enumerate(sources.items()):
        pinned = f"{name}-source-{index}"
        if call("branch", "fork", pinned, branch, "--at", checkpoint)["commit"] != checkpoint:
            raise ValueError("试合并源版本不一致")
        head = call("branch", "merge", name, pinned, "--expected", head)["commit"]
    page = call("commit", "diff", head, "--from", base)
    changes = page["items"]
    while page.get("next_cursor"):
        page = call("commit", "diff", head, "--cursor", page["next_cursor"])
        changes.extend(page["items"])
    if call("branch", "get", "main")["commit"] != base:
        raise ValueError("main 已变化，请重新试合并")
    cli = ["env", "LAYERFS_ROOT="+root, "LAYERFS_CALLER=easyfleet", binary]
    return dict(branch=name, base=base, checkpoint=head, sources=sources, changes=changes,
                inspect=shlex.join(cli + ["commit", "diff", project, head, "--from", base, "--with", "patch"]),
                publish_after_review=shlex.join(cli + ["branch", "publish", project, name,
                                                       "--at", head, "--expected", base]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_id")
    parser.add_argument("refs", nargs="+", metavar="BRANCH@CHECKPOINT")
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.project_id, args.refs), ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(f"试合并中止，未发布。{error}")
