"""Synthetic Antigravity print process. Invoked only inside the test sandbox."""
import json
import sys
from pathlib import Path

args = sys.argv[1:]
assert "--dangerously-skip-permissions" not in args
assert {"--no-server", "--sandbox", "--disable-slash-commands"} <= set(args)
assert args[args.index("--output-format")+1] == "stream-json"
assert args[args.index("--mode")+1] == "accept-edits"
prompt = args[args.index("-p")+1]
conversation = "alpha" if prompt == "RESUME" else prompt.lower()
if prompt == "RESUME":
    assert args[args.index("--conversation")+1] == "alpha"
else:
    assert "--conversation" not in args


def emit(event, **fields):
    print(json.dumps(dict(event=event, conversation_id=conversation, **fields)), flush=True)


emit("init", init={})
for state in ["ACTIVE", "DONE"]:
    emit("step_update", step_update=dict(conversation_id=conversation, step_type="tool", state=state))
    if state == "ACTIVE":
        with Path("result.txt").open("a" if prompt == "RESUME" else "w") as f:
            f.write("again" if prompt == "RESUME" else conversation)
        try:
            Path("../outside").write_text("should be denied")
        except PermissionError:
            pass
        else:
            raise AssertionError("escaped writable branch")
emit("step_update", step_update=dict(conversation_id=conversation, step_type="agent_response",
                                     state="DONE", text_delta="done " + prompt))
emit("result", result=dict(conversation_id=conversation, status="ERROR" if prompt == "PARTIAL" else "SUCCESS",
                           response="done " + prompt))
