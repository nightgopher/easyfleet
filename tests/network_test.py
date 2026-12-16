from pathlib import Path
import runpy
import tempfile
import unittest

net=runpy.run_path(str(Path(__file__).parents[1]/'web/easyfleet-network.py'))


class Network(unittest.TestCase):
    def test_preserves_user_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'profiles').mkdir()
            script=root/'profiles/Script.js'
            prefs=root/'verge.yaml'
            orig='function main(config) { config.test = 123; return config; }'
            script.write_text(orig)
            prefs.write_text('enable_system_proxy: false\nsystem_proxy_bypass: example.com,*.example.com\n')
            for _ in range(2):
                net['install'](root,net['DOMAINS'][:2])
            self.assertEqual(script.read_text().count(net['BEGIN']),1)
            self.assertIn(orig,script.read_text())
            self.assertEqual(len(list(root.glob('before-*'))),1)
            self.assertIn('enable_system_proxy: false',prefs.read_text())
            self.assertIn('example.com,*.example.com,easyfleet.',prefs.read_text())
            self.assertNotIn('magpie.',prefs.read_text())

    def test_skip_if_no_dns(self):
        self.assertEqual(net['bypass']('system_proxy_bypass: null',[]),'system_proxy_bypass: null')
        with self.assertRaises(ValueError):
            net['script']('unexpected script')

    def test_gateway_download(self):
        import re
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'nginx.conf'
            src.write_text(''.join(
                f'listen mini:{port} ssl;\n    server_name {host};\n    location / {{}}\n'
                for host,port in [('ui',443),('api',443),('api',17443)]))
            gateway=Path(__file__).parents[1]/'deploy/gateway.py'
            result=subprocess.check_output([sys.executable,gateway,src,'ui','api','mini'],text=True)
            pattern=result.split('location ~ ')[1].split()[0]
            self.assertRegex('/easyfleet-network.py',pattern)
            self.assertIsNone(re.match(pattern,'/other.py'))
            self.assertIsNone(re.match(pattern,'/easyfleet-networkXpy'))
