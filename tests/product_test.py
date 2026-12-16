import json
from pathlib import Path
import subprocess
import tempfile
import unittest

WRAPPER = Path(__file__).resolve().parents[1] / 'deploy/fleet-product'


class ProductRole(unittest.TestCase):
    def test_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            role = home / '.local/share/easyfleet/product/AGENTS.md'
            role.parent.mkdir(parents=True)
            role.write_text('role')
            pi = home / 'pi'
            pi.write_text('#!/usr/bin/env python3\nimport json, os, sys\nprint(json.dumps([sys.argv[1:], os.getenv("HTTPS_PROXY")]))\n')
            pi.chmod(0o700)
            env = dict(HOME=tmp, PATH=tmp + ':/usr/bin:/bin', HTTPS_PROXY='example',
                       FLEET_PRODUCT_MODEL='magpie/test')

            def launch(*args):
                return json.loads(subprocess.check_output([WRAPPER, '--mode', 'json', *args], env=env))

            args, proxy = launch('--session', 'one')
            self.assertIsNone(proxy)
            for flag in ('--no-tools', '--no-extensions', '--no-context-files', '--no-skills'):
                self.assertIn(flag, args)
            self.assertEqual(args[args.index('--append-system-prompt') + 1], str(role))
            self.assertEqual(args[-2:], ['--session', 'one'])
            args, proxy = launch('--model', 'other/test')
            self.assertEqual(proxy, 'example')
            self.assertEqual(args.count('--model'), 1)
            self.assertEqual(args[-1], 'other/test')
            role.unlink()
            with self.assertRaises(subprocess.CalledProcessError):
                launch()


class QuietSources(unittest.TestCase):
    def test_project_allowlist_and_reread(self):
        import runpy
        import sys
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', HOME=tmp), patch.object(sys, 'argv', ['script','--once','Projects']):
            get = runpy.run_path(str(WRAPPER.parent / 'directories.py'))['product_settings']
            config = Path(tmp)/'.config/easyfleet/product'
            config.mkdir(parents=True)
            (config/'first.sources.json').write_text(json.dumps({'a':dict(note='note',title='test',start='BEGIN',end='END')}))
            save = dict(model='',sources=['a'],notes='ok')
            get(dict(project='first',save=save))
            with self.assertRaises(ValueError):
                get(dict(project='second',save=save))
            with patch('subprocess.check_output',side_effect=['BEGINoneENDother','BEGINtwoENDother','BEGINwrong']):
                def docs():
                    return get(dict(project='first',activeOnly=True))['docs']
                self.assertEqual(docs()[0]['text'],'one')
                self.assertEqual(docs()[0]['text'],'two')
                self.assertNotIn('text',docs()[0])
            self.assertFalse(get(dict(project='second'))['docs'])

    def test_catalog_and_confirmed_append(self):
        import runpy
        import sys
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', HOME=tmp), patch.object(sys, 'argv', ['script','--once','Projects']):
            get = runpy.run_path(str(WRAPPER.parent/'directories.py'))['product_settings']
            page = dict(path='Vault/A.md', text='original', rev='1')
            writes = []

            def cli(*args,markdown=None):
                if args[0]=='ls':
                    return [dict(path='Vault',kind='folder',key='v'),
                            dict(path=page['path'],kind='md',id='id',title='A')]
                self.assertEqual(args[1],'id')
                if args[0]=='read':
                    return page
                if args[0]=='insert':
                    self.assertEqual(args[args.index('--expect-rev')+1],page['rev'])
                    if '--dry-run' in args:
                        return dict(committed=False,path=page['path'])
                    page.update(text=page['text']+'\n'+markdown, rev=str(int(page['rev'])+1))
                    writes.append(markdown)

            get.__globals__['quiet']=cli
            def act(action='',project='one',**opts):
                return get(dict(project=project,action=action,**opts))

            folder=act('browse')['rows'][0]
            item=folder['items'][0]
            self.assertEqual(act('browse',folder=folder['id'])['rows'][0]['id'],item)
            self.assertEqual(act('preview',items=[item])['docs'][0]['text'],'original')
            self.assertFalse(act()['docs'])
            draft=dict(destination=item,decision='决策')
            self.assertIn('error',act('prepare',**draft))
            save=dict(sources=[item],notes='',model='')
            act(save=save)
            self.assertEqual(act('targets')['targets'],[dict(id=item,path='Vault/A.md')])
            first=act('prepare',**draft)
            self.assertIn('error',act('commit',project='two',ticket=first['ticket']))
            page['rev']='2'
            self.assertIn('error',act('commit',ticket=first['ticket']))
            second=act('prepare',**draft)
            act(save=dict(save,sources=[]))
            self.assertIn('error',act('commit',ticket=second['ticket']))
            self.assertEqual(writes,[])
            act(save=save)
            third=act('prepare',**draft)
            self.assertTrue(act('commit',ticket=third['ticket'],decision='changed')['written'])
            self.assertTrue(act('commit',ticket=third['ticket'])['existing'])
            self.assertTrue(act('prepare',**draft)['existing'])
            note=act('meeting-preview',destination=item,decision='会议讨论')
            self.assertIn('会议纪要',note['markdown'])
            self.assertNotIn('已确认决策',note['markdown'])
            self.assertTrue(act('commit',ticket=note['ticket'])['written'])
            self.assertEqual(writes,[third['markdown'],note['markdown']])
            self.assertIn('决策',act(activeOnly=True)['docs'][0]['text'])
