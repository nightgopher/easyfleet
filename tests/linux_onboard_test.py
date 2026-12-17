import runpy
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch, Mock

mod = runpy.run_path(str(Path(__file__).resolve().parents[1]/'web/easyfleet-linux.py'))
onboard = mod['onboard']

class Join(unittest.TestCase):
    def test_scripts(self):
        for x in ['PREFLIGHT','INSTALL','JOIN','SERVICE']:
            subprocess.run(['bash','-n'],input=mod[x].encode(),check=True)
        compile(mod['AGENT'],'agent','exec')

    def test_validation(self):
        with patch.dict(onboard.__globals__,ssh=Mock(side_effect=AssertionError)):
            for host,name in [('-option','ok'),('x;echo','ok'),('ok','../x'),('ok','x\ny')]:
                with self.assertRaises(SystemExit):
                    onboard(host,name)

    def test_resume(self):
        call=Mock(side_effect=[b'resume',b'[]',b'Running',b'active'])
        with patch.dict(onboard.__globals__,ssh=call):
            onboard('root@example','demo')
        self.assertEqual(call.call_count,4)
        self.assertFalse(any('preauthkeys' in str(c) for c in call.call_args_list))

    def test_duplicate(self):
        call=Mock(side_effect=[b'new',b'[{"name":"demo"}]'])
        with patch.dict(onboard.__globals__,ssh=call),self.assertRaises(SystemExit):
            onboard('server','demo')
        self.assertEqual(call.call_count,2)

class Access(unittest.TestCase):
    def setUp(self):
        self.nodes=[dict(id=i,name=str(i),tags=[mod['TAG']] if i==10 else [],ip_addresses=['100.64.0.'+str(i)]) for i in (1,2,10)]
        self.base=mod['resolve'](self.nodes,'10',[],[])
        self.all=mod['resolve'](self.nodes,'10',['2','2'],['magpie','multica'])
        self.gateway=''.join('    listen 100.64.0.1:17443 ssl;\n    server_name '+s+mod['DOMAIN']+';\n    allow 100.64.0.7;\n    deny all;\n    location ~ ^/'+loc+' {\n    }\n  }\n' for s,loc in [('magpie','v1/(models|chat/completions|embeddings|audio/transcriptions)$'),('multica','(api/|auth/|ws(?:/|$))')])

    def test_scopes(self):
        for i in ('1','10','2;whoami','20'):
            with self.assertRaises(ValueError):
                mod['resolve'](self.nodes,'10',[i],[])
        self.assertEqual(self.all['addresses'],['100.64.0.2'])
        for key,text in [('policy','  "acls": [\n  ]\n'),('gateway',self.gateway),('hosts','127.0.0.1 localhost\n')]:
            fn=mod[key]
            updated=fn(text,self.all)
            self.assertNotEqual(text,updated)
            self.assertEqual(fn(updated,self.all),updated)
            self.assertEqual(fn(updated,self.base),text)
        only=mod['gateway'](self.gateway,dict(self.base,services=['magpie']))
        self.assertEqual(only.count('easyfleet-node-10'),1)
        other=mod['gateway'](only,dict(self.all,id='11',ip='100.64.0.11'))
        self.assertEqual(mod['gateway'](other,dict(self.base,id='11')),only)
        with self.assertRaises(ValueError):
            mod['hosts']('127.0.0.1 magpie'+mod['DOMAIN'],self.all)

    def test_failure_rolls_back(self):
        import base64,json
        writes=[]
        def fake(host,cmd,data=b''):
            if 'tailscale status' in cmd:return json.dumps(dict(Self=dict(ID=10,HostName='10',Tags=[mod['TAG']],TailscaleIPs=[self.all['ip']]))).encode()
            if 'nodes list' in cmd:return json.dumps(self.nodes).encode()
            if 'linux/name' in cmd:return b'10'
            if 'SSH_CONNECTION' in cmd:return b'192.168.1.1 33000 192.168.1.2 22'
            if 'debug prefs' in cmd:return b'True'
            if 'base64 -w0' in cmd:return base64.b64encode(('  "acls": [\n' if 'acl.hujson' in cmd else self.gateway if 'nginx.conf' in cmd else 'localhost\n').encode())
            if 'curl ' in cmd:return b'403'
            if 'import os,sys,hashlib' in cmd:writes.append(cmd.split()[-2])
            return b''
        with patch.dict(onboard.__globals__,ssh=fake),patch('builtins.input',return_value=self.all['ip']),self.assertRaisesRegex(ValueError,'Mini'):
            mod['configure']('server','10',['2'],['magpie'])
        self.assertEqual(writes,['gateway','policy','hosts','hosts','policy','gateway'])
