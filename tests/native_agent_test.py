"""Run real Codex, Pi and LayerFS against an unauthenticated, loopback-only fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
import uuid


class Responses(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def pi(self):
        items = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
        commands = {"ALPHA": "printf alpha > result.txt", "BETA": "printf beta > result.txt",
                    "PARTIAL": "printf partial > result.txt", "RESUME": "printf again >> result.txt"}
        prompts = []
        for item in items:
            if item["role"] == "user":
                content = item["content"]
                text = content if isinstance(content, str) else content[0]["text"]
                if text in commands:
                    prompts.append(text)
        if not prompts:
            return self.send_error(400)
        prompt = prompts[-1]
        if items[-1]["role"] == "tool":
            if prompt == "PARTIAL":
                return self.send_error(400)
            delta, reason = dict(content="done " + prompt), "stop"
        else:
            if prompt == "RESUME":
                self.server.history = prompts
            elif prompt != "PARTIAL":
                self.server.barrier.wait(timeout=20)
            fn = dict(name="bash", arguments=json.dumps(dict(command=commands[prompt])))
            delta = dict(tool_calls=[dict(index=0, id="call_"+uuid.uuid4().hex, type="function", function=fn)])
            reason = "tool_calls"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for data, finish in [(dict(role="assistant", **delta), None), ({}, reason)]:
            chunk = dict(id="chatcmpl-fixture", object="chat.completion.chunk", model="sample",
                         choices=[dict(index=0, delta=data, finish_reason=finish)])
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def do_POST(self):
        if self.path == "/v1/chat/completions":
            return self.pi()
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


@unittest.skipUnless(os.getenv("FLEET_TEST_LAYERFS_BIN"),
                     "requires LayerFS")
class NativeAgentTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("FLEET_TEST_CODEX_BIN"), "requires Codex")
    def test_codex(self):
        self.parallel("codex")

    @unittest.skipUnless(os.getenv("FLEET_TEST_PI_BIN"), "requires Pi")
    def test_pi(self):
        self.parallel("pi")

    def test_antigravity_protocol(self):
        self.parallel("antigravity")

    def parallel(self, provider):
        with tempfile.TemporaryDirectory(dir="/tmp" if os.getenv("FLEET_TEST_SERVER_BIN") else None) as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Responses) as stub:
            stub.barrier = threading.Barrier(2)
            stub.history = []
            worker = threading.Thread(target=stub.serve_forever)
            worker.start()
            try:
                self.exercise(Path(tmp).resolve(), stub, provider)
            finally:
                stub.shutdown()
                worker.join()

    def exercise(self, root, stub, provider):
        layer = os.environ["FLEET_TEST_LAYERFS_BIN"]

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
        if provider == "pi":
            pi = home / ".pi" / "agent"
            pi.mkdir(parents=True)
            fixture = dict(baseUrl=f"http://127.0.0.1:{stub.server_port}/v1", api="openai-completions",
                           apiKey="fixture", models=[dict(id="sample")])
            (pi / "models.json").write_text(json.dumps(dict(providers=dict(fixture=fixture))))
            args = ["-provider", "pi", "-pi", os.environ["FLEET_TEST_PI_BIN"], "-home", home,
                    "-model", "fixture/sample"]
        elif provider == "antigravity":
            agy = root / "agy"
            source = Path(__file__).parent / "fixtures" / "agent_agy.py"
            agy.write_text("#!/usr/bin/env python3\n" + source.read_text())
            agy.chmod(0o700)
            args = ["-provider", provider, "-agy", agy, "-home", home]
        else:
            args = ["-codex", os.environ["FLEET_TEST_CODEX_BIN"], "-codex-home", home]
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

        env = dict(HOME=str(root), PATH=os.environ["PATH"], FLEET_LAYERFS_CONFIG=str(config))
        command = [agent, *args, "-project", "p", "-timeout", "60s"]
        server = os.getenv("FLEET_TEST_SERVER_BIN")
        state = root / "state"

        def queued(jobs):
            # Start a fresh controller each batch, keeping the same queue and Store.
            controller = [server, "-dir", state]
            grants = root / "routes.json"
            grants.write_text(json.dumps({"mac": {"slots": 2, "projects": {"p": [provider]}}}))

            def control(action, *params, body=None):
                return json.loads(subprocess.check_output([*controller, action, *params], env=env, cwd=root,
                                                          input=json.dumps(body).encode()))

            svc = subprocess.Popen([*controller, "-config", grants, "serve"], cwd=root, env=env)
            try:
                until = time.monotonic() + 20
                while not (state / "device-mac.sock").exists() or not (state / "control.sock").exists():
                    self.assertIsNone(svc.poll())
                    self.assertLess(time.monotonic(), until)
                    time.sleep(0.05)
                for session, prompt in jobs.items():
                    task = dict(id=prompt, project="p", provider=provider, session=session, prompt=prompt)
                    for _ in range(2):
                        self.assertEqual(control("submit", body=task)["status"], "queued")
                workers = []
                try:
                    for _ in jobs:
                        workers.append(subprocess.Popen([*command, "-once", "-queue", state / "device-mac.sock"],
                                                        env=env, cwd=root))
                finally:
                    codes = [w.wait() for w in workers]
                self.assertEqual(codes, [0] * len(jobs))
                events = []
                for prompt in jobs.values():
                    log = control("events", prompt)
                    self.assertEqual([e["type"] for e in log[:2]], ["queued", "running"])
                    self.assertEqual(control("tasks", prompt)[0]["checkpoint"], log[-1]["checkpoint"])
                    events.extend(log[2:])
                return events
            finally:
                if svc.poll() is None:
                    svc.terminate()
                svc.wait()

        def run(**jobs):
            if server:
                all_events = queued(jobs)
            else:
                proc = subprocess.run(command, input=json.dumps([dict(session=k, prompt=v) for k,v in jobs.items()]),
                                      cwd=root, text=True, capture_output=True, env=env)
                self.assertEqual(proc.returncode == 0, "PARTIAL" not in jobs.values(), proc.stderr + proc.stdout[-1600:])
                all_events = [json.loads(line) for line in proc.stdout.splitlines()]
            if "PARTIAL" in jobs.values():
                event = all_events[-1]
                self.assertEqual(event["type"], "failed")
                self.assertEqual(event["changes"], 1)
                return event
            result = {}
            for session, prompt in jobs.items():
                events = [e for e in all_events if e["session"] == session]
                self.assertEqual(events[-1]["type"], "completed")
                self.assertTrue(all(e["provider"] == provider for e in events))
                self.assertEqual(events[-1]["changes"], 1)
                self.assertIn("done " + prompt, [e.get("text") for e in events if e["type"] == "message"])
                self.assertEqual([e.get("resumed", False) for e in events if e["type"] == "thread"],
                                 [prompt == "RESUME"])
                result[session] = events[-1]
            return result

        a, b = run(a="ALPHA", b="BETA").values()
        self.assertNotEqual(a["branch"], b["branch"])
        resumed = run(a="RESUME")["a"]
        if provider != "antigravity":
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
