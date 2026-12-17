"""Offline gateway test with a synthetic identity service, never a real account."""
from pathlib import Path
import http.server
import http.client
import importlib.util
import tempfile
import time
import subprocess
import threading
import socket
import shutil
import unittest

src=Path(__file__).resolve().parents[1]/'deploy/pair/gateway.py'
spec=importlib.util.spec_from_file_location('gateway',src)
gateway=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)

class Dummy(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path=='/_entry/check':
            self.send_response(204 if self.server.allowed else 403)
            self.send_header('X-Fleet-Enrollment','fixture')
        else:self.send_response(200)
        self.end_headers()
    def do_POST(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.headers.get('X-Fleet-Enrollment','').encode())

class TestPairGateway(unittest.TestCase):
    @unittest.skipUnless(shutil.which('nginx'),'local nginx required')
    def test_pair_redirect_and_proof(self):
        if b'http_auth_request_module' not in subprocess.run(['nginx','-V'],capture_output=True).stderr:
            self.skipTest('nginx auth_request required')
        with tempfile.TemporaryDirectory() as d,http.server.HTTPServer(('127.0.0.1',0),Dummy) as dummy:
            dummy.allowed=True
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0))
                port=probe.getsockname()[1]
            conf=gateway.render('''daemon off; master_process off;
pid nginx.pid;
error_log stderr;
events {}
http {
  access_log off;
  limit_req_zone $binary_remote_addr zone=entry:1m rate=2r/s;
  map $remote_addr $fleet_existing {default 0;}
  server {
    listen 100.64.0.1:443 ssl;
    server_name multica.test;
    location = /_entry/check {internal;proxy_pass_request_body off;proxy_set_header Content-Length "";proxy_pass http://127.0.0.1:17880;}
    location ~ ^/(api/|auth/|ws(?:/|$)) {
      proxy_pass http://127.0.0.1:17880;
    }
    location / {
      proxy_pass http://127.0.0.1:17880;
    }
  }
}''')
            self.assertEqual(conf.count('location = /health {'),1)
            self.assertIn('proxy_pass http://127.0.0.1:17880;',conf.split('location = /health {')[1].split('}')[0])
            conf=conf.replace('100.64.0.1:443 ssl','127.0.0.1:'+str(port)).replace('100.64.0.0/10','127.0.0.1').replace('17880',str(dummy.server_port))
            Path(d,'site.conf').write_text(conf)
            threading.Thread(target=dummy.serve_forever,daemon=True).start()
            ng=subprocess.Popen(['nginx','-p',d,'-c','site.conf','-e','stderr'])
            try:
                def call(path,method='GET'):
                    c=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
                    try:
                        c.request(method,path,headers={'X-Fleet-Enrollment':'ignored'})
                        r=c.getresponse()
                        return r.status,r.getheader('Location'),r.read()
                    finally:c.close()
                for _ in range(60):
                    try:
                        self.assertEqual(call('/login')[0],200)
                        break
                    except ConnectionRefusedError:time.sleep(.05)
                query='?cli_callback=http%3A%2F%2Flocalhost%3A12345%2Fcallback&cli_state='+'a'*32
                status,location,_=call('/login'+query)
                self.assertEqual(status,302)
                self.assertTrue(location.endswith('/auth/fleet-device'+query))
                self.assertEqual(call('/login'+query+'&fleet_skip=1')[0],200)
                self.assertEqual(call('/auth/fleet-start','POST')[2],b'fixture')
                self.assertEqual(call('/api/example','POST')[2],b'')
                dummy.allowed=False
                self.assertEqual(call('/auth/fleet-poll','POST')[0],403)
            finally:
                ng.terminate()
                ng.wait(timeout=4)
                dummy.shutdown()

if __name__=='__main__':unittest.main()
