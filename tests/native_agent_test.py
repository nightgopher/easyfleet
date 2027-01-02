"""Run real Codex and LayerFS against an unauthenticated, loopback-only fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
import uuid


class Responses(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            return self.send_error(404)
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        items = request["input"]
        commands = {"ALPHA": "printf alpha > result.txt", "BETA": "printf beta > result.txt",
                    "PARTIAL": "printf partial > result.txt", "RESUME": "printf again >> result.txt"}
        prompts = [part.get("text") for i in items if i.get("role") == "user"
                   for part in i["content"] if part.get("text") in commands]
        if not prompts:
            return self.send_error(400)
        prompt = prompts[-1]
        rid = uuid.uuid4().hex
        if items[-1]["type"] == "function_call_output":
            item = dict(type="message", id="msg_"+rid, role="assistant", phase="final_answer",
                        content=[dict(type="output_text", text="done " + prompt)])
        else:
            if prompt == "RESUME":
                self.server.history = prompts
            elif prompt != "PARTIAL":
                # Both tasks must reach the provider before either can write.
                self.server.barrier.wait(timeout=20)
            tools = {t.get("name") for t in request["tools"]}
            name, key = ("exec_command", "cmd") if "exec_command" in tools else ("shell_command", "command")
            item = dict(type="function_call", id="fc_"+rid, call_id="call_"+rid,
                        name=name, arguments=json.dumps({key: commands[prompt]}))

        def event(kind, **data):
            return f"event: {kind}\ndata: {json.dumps(dict(type=kind, **data))}\n\n"

        reply = event("response.created", response=dict(id="resp_"+rid, status="in_progress"))
        reply += event("response.output_item.done", output_index=0, item=item)
        reply += event("response.completed", response=dict(id="resp_"+rid, status="completed", output=[item],
                                                           usage=dict(input_tokens=10, output_tokens=3, total_tokens=13)))
        if prompt == "PARTIAL" and item["type"] == "message":
            reply = event("response.failed", response=dict(id="resp_"+rid, status="failed",
                          error=dict(code="invalid_prompt", message="fixture interruption")))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(reply.encode())


@unittest.skipUnless(os.getenv("FLEET_TEST_LAYERFS_BIN") and os.getenv("FLEET_TEST_CODEX_BIN"),
                     "requires explicit LayerFS and Codex executables")
class NativeAgentTest(unittest.TestCase):
    def test_parallel_checkpoint_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Responses) as stub:
            stub.barrier = threading.Barrier(2)
            stub.history = []
            worker = threading.Thread(target=stub.serve_forever)
            worker.start()
            try:
                self.exercise(Path(tmp).resolve(), stub)
            finally:
                stub.shutdown()
                worker.join()

    def exercise(self, root, stub):
        layer = os.environ["FLEET_TEST_LAYERFS_BIN"]
        codex = os.environ["FLEET_TEST_CODEX_BIN"]
        agent = root / "easyfleet-agent"
        subprocess.run(["go", "build", "-o", agent, "./cmd/easyfleet-agent"],
                       cwd=Path(__file__).resolve().parents[1], check=True)
        store, seed, home = root / "store", root / "seed", root / "home"
        for path in (store, seed, home):
            path.mkdir(mode=0o700)
        (seed / "result.txt").write_text("original")
        (home / "config.toml").write_text(f'''model="gpt-5.2"
model_provider="fixture"
[model_providers.fixture]
name="Fixture"
base_url="http://127.0.0.1:{stub.server_port}/v1"
wire_api="responses"
requires_openai_auth=false
stream_max_retries=0
request_max_retries=0
''')
        project = "fleet/demo"
        config = root / "config"
        config.write_text(json.dumps(dict(mode="export", root=str(store), binary=layer,
                                          projects={"p": dict(project=project, path=str(seed))})))

        def call(*args):
            data = subprocess.check_output([layer, *args, "--json"], cwd=root, env=dict(
                PATH="/usr/bin:/bin", HOME=str(root), LAYERFS_ROOT=str(store), LAYERFS_CALLER="easyfleet"))
            return json.loads(data)

        call("home", "init")
        call("store", "create", "fleet")
        call("project", "init", project, str(seed))
        base = call("branch", "get", project, "main")["commit"]

        def run(**jobs):
            proc = subprocess.run([agent, "-codex", codex, "-codex-home", home, "-project", "p", "-timeout", "35s"],
                                  input=json.dumps([dict(session=k, prompt=v) for k, v in jobs.items()]),
                                  cwd=root, text=True, capture_output=True, env=dict(
                                      HOME=str(root), PATH=os.environ["PATH"], FLEET_LAYERFS_CONFIG=str(config)))
            if "PARTIAL" in jobs.values():
                self.assertNotEqual(proc.returncode, 0)
                event = json.loads(proc.stdout.splitlines()[-1])
                self.assertEqual(event["type"], "failed")
                self.assertEqual(event["changes"], 1)
                return event
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout[-1600:])
            result = {}
            for session, prompt in jobs.items():
                events = [e for e in map(json.loads, proc.stdout.splitlines()) if e["session"] == session]
                self.assertEqual(events[-1]["type"], "completed")
                self.assertEqual(events[-1]["changes"], 1)
                self.assertIn("done " + prompt, [e.get("text") for e in events if e["type"] == "message"])
                self.assertEqual([e.get("resumed", False) for e in events if e["type"] == "thread"],
                                 [prompt == "RESUME"])
                result[session] = events[-1]
            return result

        a, b = run(a="ALPHA", b="BETA").values()
        self.assertNotEqual(a["branch"], b["branch"])
        resumed = run(a="RESUME")["a"]
        self.assertEqual(stub.history, ["ALPHA", "RESUME"])
        self.assertEqual(a["branch"], resumed["branch"])
        self.assertNotEqual(a["checkpoint"], resumed["checkpoint"])
        partial = run(c="PARTIAL")
        for event, content in [(a, "alpha"), (b, "beta"), (resumed, "alphaagain"), (partial, "partial")]:
            dest = root / content
            dest.mkdir()
            call("project", "export", project, str(dest), "--branch", event["branch"], "--at", event["checkpoint"])
            self.assertEqual((dest / "result.txt").read_text(), content)
        self.assertEqual(call("branch", "get", project, "main")["commit"], base)
        self.assertEqual((seed / "result.txt").read_text(), "original")
        self.assertFalse(list(store.glob("run-*")))


if __name__ == "__main__":
    unittest.main()
