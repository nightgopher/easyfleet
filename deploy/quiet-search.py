"""Local-only Quiet embedding index. No note bodies or queries stored."""
import hashlib
import json
import os
from pathlib import Path
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time

os.umask(0o077)
base = Path.home()/".local/share/easyfleet/bge"
state = Path.home()/".local/state/easyfleet"
sys.path.insert(0, str(base/"lib"))
os.environ.update(OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

options = ort.SessionOptions()
options.intra_op_num_threads = 2
options.inter_op_num_threads = 1
options.add_session_config_entry("session.intra_op.allow_spinning", "0")
model = ort.InferenceSession(str(base/"model.onnx"), options, providers=["CPUExecutionProvider"])
tokenizer = Tokenizer.from_file(str(base/"tokenizer.json"))
tokenizer.enable_truncation(max_length=256)
tokenizer.enable_padding()
snapshot = None


def embed(texts):
    rows = tokenizer.encode_batch(texts)
    inputs = {key: np.array([getattr(row, attr) for row in rows], dtype=np.int64)
              for key, attr in [('input_ids','ids'), ('attention_mask','attention_mask'), ('token_type_ids','type_ids')]}
    vectors = model.run(None, inputs)[0][:, 0, :]
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


def quiet(*args):
    return json.loads(subprocess.check_output([str(Path.home()/".local/bin/quiet"), *args, "--json"],
                                             timeout=8, stderr=subprocess.DEVNULL))


def refresh(db):
    global snapshot
    status = json.loads((state/"quiet.json").read_text())
    if not status["ok"] or status["conflicts"] or not 0 <= time.time()-status["synced"] < 300:
        snapshot = None
        return
    docs = [d for d in quiet("ls","-r") if d["path"].startswith("personal-vault/")
            and d["kind"] in ("md","doc") and d.get("available",True)]
    docs.sort(key=lambda d: "/knowledge/work/" not in d["path"])
    ids, vectors, valid = [], [], set()
    for doc in docs:
        path, uid = doc["path"], doc.get("id") or doc.get("key")
        if not uid:
            continue
        ident = "q-"+hashlib.sha256((path+"\0"+uid).encode()).hexdigest()[:32]
        modified = doc.get("modified","")
        valid.add(ident)
        cached = db.execute("SELECT modified, vectors FROM docs WHERE id=?", (ident,)).fetchone()
        if cached and modified and cached[0] == modified and modified >= time.strftime("%Y-%m-%d %H:%M",time.localtime(time.time()-180)):
            cached = None  # Quiet lists minute precision
        if cached and modified and cached[0] == modified:
            matrix = np.frombuffer(cached[1], np.float32).reshape(-1,512)
        else:
            try:
                data = quiet("read",uid)
                if data["path"] != path:
                    continue
                title = doc.get("title") or Path(path).stem
                text = data["text"][:3600]
                chunks = [title]+[title[:44]+"\n"+text[i:i+200] for i in range(0,len(text),180)]
                matrix = np.vstack([embed(chunks[i:i+4]) for i in range(0,len(chunks),4)])
                with db:
                    db.execute("INSERT OR REPLACE INTO docs VALUES(?,?,?)",(ident,modified,matrix.tobytes()))
            except (ValueError, KeyError, subprocess.SubprocessError):
                continue
        ids.extend([(ident,modified)]*len(matrix))
        vectors.append(matrix)
        if snapshot is None and len(vectors)>=10 or len(vectors)%50==0:
            snapshot = (ids.copy(), np.vstack(vectors), time.time())
    with db:
        db.executemany("DELETE FROM docs WHERE id=?", [(k,) for k, in db.execute("SELECT id FROM docs") if k not in valid])
    snapshot = (ids,np.vstack(vectors),time.time()) if vectors else None
    print("Indexed",len(vectors),"of",len(docs),flush=True)


def update():
    db = sqlite3.connect(state/"bge-zh-v1.sqlite")
    db.execute("CREATE TABLE IF NOT EXISTS docs(id TEXT PRIMARY KEY, modified TEXT, vectors BLOB)")
    while True:
        try:
            refresh(db)
        except Exception as exc:
            print("Refresh failed",type(exc).__name__,flush=True)
        time.sleep(120)


class Search(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        query = json.loads(self.rfile.readline(4096))
        current = snapshot
        if not current or time.time()-current[2]>600 or not isinstance(query,str) or len(query)>512:
            return
        ids, matrix, _ = current
        scores = matrix @ embed(["为这个句子生成表示以用于检索相关文章："+query])[0]
        found = {}
        for i in np.argsort(-scores):
            if scores[i]<0.52 or len(found)>=20:
                break
            found.setdefault(ids[i][0], [ids[i][1],round(float(scores[i]),5)])
        self.wfile.write(json.dumps(found).encode())


if __name__ == "__main__":
    sock = state/"bge.sock"
    sock.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(sock), Search) as server:
        threading.Thread(target=update,daemon=True).start()
        server.serve_forever()
