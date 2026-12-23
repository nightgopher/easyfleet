import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch, Mock

root=Path(__file__).resolve().parents[1]/'deploy'
worker=runpy.run_path(str(root/'meter_mac_worker.py'))
model='zcode/GLM-5.3-Flash'


class FactoryMac(unittest.TestCase):
    def test_reject_tool_or_model_injection(self):
        for extra in [dict(model='auto'),dict(fetch='meter_code'),dict(question='x'*7201)]:
            with self.assertRaises(ValueError):
                worker['factory'](dict({'instruction':'test','question':'example'},**extra))

    def test_only_zcode_no_tools_no_saved_session(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(Path,'home',return_value=Path(temp)):
            p=Path(temp)/'.pi/agent/models.json'
            p.parent.mkdir(parents=True)
            def configure(models):
                provider=dict(apiKey='fixture',models=[dict(id=m) for m in models])
                p.write_text(json.dumps(dict(providers=dict(magpie=provider))))
            def run(args,**kw):
                self.assertIn('--no-session',args)
                self.assertIn('--no-tools',args)
                self.assertIn('--no-extensions',args)
                self.assertEqual(args[args.index('--model')+1],'magpie/'+model)
                self.assertNotIn('example',args)
                self.assertEqual(kw['input'],'example')
                path=Path(kw['env']['PI_CODING_AGENT_DIR'])
                self.assertEqual(path,Path(kw['cwd']))
                catalog=(path/'models.json').read_text()
                self.assertNotIn('fixture',catalog)
                self.assertEqual(json.loads(catalog)['providers']['magpie']['models'],[dict(id=model)])
                return Mock(stdout='ok')
            data=dict(instruction='read only',question='example')
            with patch('subprocess.run',side_effect=run) as call:
                configure(['auto/glm-5.3-flash'])
                with self.assertRaises(ValueError):
                    worker['factory'](data)
                call.assert_not_called()
                configure(['auto/glm-5.3-flash',model])
                self.assertEqual(worker['factory'](data),dict(answer='ok'))
                self.assertFalse(Path(call.call_args.kwargs['cwd']).exists())
