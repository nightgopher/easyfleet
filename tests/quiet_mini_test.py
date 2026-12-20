import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

DEPLOY=Path(__file__).resolve().parents[1]/"deploy"

class QuietMini(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.env=dict(os.environ, HOME=tmp.name, XDG_RUNTIME_DIR=tmp.name, QUIET_LIBRARY="wanted")
        cli=self.home/".local/bin/quiet"
        cli.parent.mkdir(parents=True)
        cli.write_text("""#!/usr/bin/env python3
import json,os,sys,pathlib
a=sys.argv[1:]
home=pathlib.Path.home()
if a[:2]==['sync','status']:
    print(json.dumps(dict(account=dict(state='signed_in'),folders=[dict(name='personal-vault',library='wanted',conflicts=int(os.getenv('CONFLICT','0')),state=dict(state='synced'))])))
elif a==['sync','now','personal-vault']:
    (home/'ran').touch()
elif a[0]=='ls':
    print(json.dumps([dict(path=p,kind='folder',key=p) for p in ('personal-vault','other')]+[dict(path='personal-vault/test.md',kind='md',id='uid')]))
elif a[0]=='find':
    assert a[1:4]==['example','--in','personal-vault']
    print(json.dumps(dict(results=[dict(path=p,hits=[dict(text='example')]) for p in ['personal-vault/test.md','other/secret.md']])))
elif a[0]=='outline':print('{}')
elif a[0]=='read':
    print(json.dumps(dict(path='personal-vault/test.md',text='example',rev='v1')))
elif a[0]=='insert':
    print(json.dumps(dict(committed=False,path='personal-vault/test.md')))
else:sys.exit(2)
""")
        cli.chmod(0o700)

    def sync(self):
        return subprocess.run(["python3","-I",DEPLOY/"quiet_sync.py"],env=self.env).returncode

    def req(self,**kw):
        p=subprocess.check_output(["python3","-I",DEPLOY/"directories.py","--quiet","Projects"],env=self.env,input=json.dumps(dict(project="test",**kw)),text=True)
        return json.loads(p)["product"]

    def test_library(self):
        self.assertEqual(self.sync(),0)
        rows=self.req(action="library")["rows"]
        self.assertEqual(len(rows),1)
        doc=rows[0]["id"]
        self.assertNotIn("text",rows[0])
        self.assertEqual(self.req(action="library",query="example")["matches"],{doc:"example"})
        self.assertEqual(self.req(action="library",destination=doc),dict(text="example",rev="v1",images={}))
        self.assertIn("error",self.req(action="library",destination="../other"))
        self.assertIn("error",self.req(action="library",query="--help"))
        self.env["CONFLICT"]="1"
        self.sync()
        self.assertIn("error",self.req(action="library"))

    def test_ranked_search(self):
        from unittest.mock import patch
        import runpy
        import sys
        with patch.object(sys, "argv", ["directories.py","--quiet","Projects"]):
            rank=runpy.run_path(str(DEPLOY/"directories.py"))["ranked_library"]
        catalog={key:dict(note=title+".md",title=title,modified="now") for key,title in
                 [("near","用户界面约定"),("exact","Easy 系列前端设计规范"),("old","过期")]}
        query="EASY系列前端设计规范"
        vectors={"near":["now",0.75],"old":["then",0.98],"removed":["now",1]}
        with patch.dict(rank.__globals__,local_vectors=lambda q:vectors):
            result=rank(catalog,query,{})
            self.assertTrue(result["hybrid"])
            self.assertEqual(list(result["matches"]),["exact","near"])
        with patch.dict(rank.__globals__,local_vectors=lambda q:None):
            result=rank(catalog,"Easy前端规范",{})
            self.assertFalse(result["hybrid"])
            self.assertEqual(list(result["matches"]),["exact"])

    def test_images(self):
        self.assertEqual(self.sync(),0)
        root=self.home/".local/share/easyfleet-quiet/libraries/personal-vault"
        root.mkdir(parents=True)
        (root/"local.png").write_bytes(b"image")
        (root.parent/"other.png").write_bytes(b"outside")
        (root/"link.png").symlink_to(root.parent/"other.png")
        cli=self.home/".local/bin/quiet"
        cli.write_text(cli.read_text().replace("text='example',rev=", "text='![a](local.png) ![b](../other.png) ![c](link.png)',rev="))
        doc=self.req(action="library")["rows"][0]["id"]
        images=self.req(action="library",destination=doc)["images"]
        self.assertEqual(images,{"local.png":"data:image/png;base64,aW1hZ2U="})

    def test_identity(self):
        self.env["QUIET_LIBRARY"]="other"
        self.assertEqual(self.sync(),1)
        self.assertFalse((self.home/"ran").exists())

    def test_scope(self):
        self.assertEqual(self.sync(),0)
        self.assertTrue((self.home/"ran").exists())
        rows=self.req(action="browse")["rows"]
        self.assertEqual([r["name"] for r in rows],["personal-vault"])
        src=rows[0]["items"][0]
        self.req(save=dict(model="",notes="",sources=[src]))
        self.assertEqual(self.req(activeOnly=True)["docs"][0]["text"],"example")
        ticket=self.req(action="prepare",destination=src,decision="test")["ticket"]
        self.assertIn("未能核实",self.req(action="commit",ticket=ticket)["error"])
        self.assertIn("失效",self.req(action="commit",ticket="a"*43)["error"])
        self.env["CONFLICT"]="1"
        self.assertEqual(self.sync(),1)
        self.assertIn("error",self.req(action="browse"))
