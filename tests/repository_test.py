import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'deploy/directories.py'
URL = 'https://git.example.org/demo/test.git'
REPO = hashlib.sha256(b'git.example.org/demo/test').hexdigest()


class Checkout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        hosts = self.home / '.config/easyfleet/git-hosts'
        hosts.parent.mkdir(parents=True)
        hosts.write_text('git.example.org\n')
        self.projects = self.home / 'Projects'
        self.projects.mkdir()
        self.src = self.home / 'source'
        self.src.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM='1')
        self.git('init', '-q', '-b', 'main')
        self.git('-c', 'user.name=test', '-c', 'user.email=test@example.org',
                 'commit', '--allow-empty', '-qm', 'init')
        self.git('remote', 'add', 'origin', URL)
        self.head = self.git('rev-parse', 'HEAD')

    def git(self,*args):
        return subprocess.check_output(['git', *args], cwd=self.src, env=self.env, text=True).strip()

    def job(self, op, *parts, **extras):
        data = dict(parts=['Projects', *parts], op=op, repo=REPO, head=self.head, **extras)
        return json.loads(subprocess.check_output(['/usr/bin/python3','-IB',str(SCRIPT),'--once','Projects'],
                           input=json.dumps(data), text=True, env=self.env, stderr=subprocess.DEVNULL))

    def test_nested_checkouts(self):
        outer = self.projects / 'outer'
        self.git('init', '-q', str(outer))
        self.src.rename(outer / 'inner')
        self.src = outer / 'inner'
        (self.src / 'draft').write_text('keep')
        (outer / 'alias').symlink_to(self.src, target_is_directory=True)
        found = self.job('find')
        self.assertEqual('searched', found['status'])
        self.assertEqual([['Projects', 'outer', 'inner']], found['matches'])
        self.assertEqual('keep', (self.src / 'draft').read_text())
        self.git('clone', '-q', '.', 'nested')
        self.git('-C', 'nested', 'remote', 'set-url', 'origin', URL)
        self.assertEqual(2, len(self.job('find')['matches']))

    def test_find_and_import(self):
        self.assertFalse(self.job('find')['matches'])
        bundle = self.home / '.local/share/easyfleet/inbox' / (REPO+'-'+self.head+'.bundle')
        bundle.parent.mkdir(parents=True)
        self.git('bundle','create',str(bundle),'main','HEAD')
        self.assertTrue(self.job('find')['staged'])
        res = self.job('import','nested','renamed',url=URL)
        self.assertEqual('cloned', res['status'])
        self.assertEqual(res['git']['head'],self.head)
        self.assertFalse(bundle.exists())
        self.assertEqual([['Projects','nested','renamed']],self.job('find')['matches'])
        self.assertEqual(URL,self.job('origin','nested','renamed')['url'])
        marker = self.projects/'nested/renamed/uncommitted'
        marker.write_text('keep')
        self.assertEqual('occupied',self.job('clone','nested','renamed',url=URL)['status'])
        self.assertEqual('keep',marker.read_text())
        self.src.rename(self.projects/'second')
        self.assertEqual(2,len(self.job('find')['matches']))

    def test_review_and_sync(self):
        import runpy
        from unittest.mock import patch
        self.src.rename(self.projects/'test')
        self.src = self.projects/'test'
        (self.src/'.gitignore').write_text('notes\n')
        self.git('add','.gitignore')
        def commit():
            self.git('-c','user.name=test','-c','user.email=test@example.org','commit','-qm','update')
            return self.git('rev-parse','HEAD')
        base = commit()
        self.git('switch','-qc','demo')
        (self.src/'notes').write_text('remote')
        self.git('add','-f','notes')
        tip = commit()
        self.git('switch','-q','main')
        self.git('worktree','add','-q','../showcase','demo')
        remote = str(self.home/'remote.git')
        self.git('clone','-q','--bare','.',remote)
        self.git('--git-dir='+remote,'update-ref','refs/heads/main',tip)
        check = subprocess.check_output
        def local(args, **kwargs):
            if URL in args:
                args = [remote if x == URL else x for x in args]
                kwargs['env']['GIT_ALLOW_PROTOCOL']='file'
            return check(args, **kwargs)
        job = dict(parts=['Projects','test'],repo=REPO,head=base,branch='main')
        with patch.dict(os.environ,self.env), patch('sys.argv',['helper','--once','Projects']), patch('subprocess.check_output',local):
            run = runpy.run_path(str(SCRIPT))['execute']
            review = run(dict(job,op='handoff'))['git']['review']
            self.assertEqual(tip,review['remote'])
            self.assertEqual('showcase',review['trees'][0]['name'])
            def sync(next_tip=tip):
                return run(dict(job,op='fast-forward',next=next_tip))
            self.assertEqual('changed',sync(base)['git']['review']['status'])
            extra=self.src/'extra'
            extra.write_text('local')
            self.assertEqual('blocked',sync()['git']['review']['status'])
            extra.unlink()
            ignored=self.src/'notes'
            ignored.write_text('keep')
            self.assertEqual('blocked',sync().get('status'))
            self.assertEqual('keep',ignored.read_text())
            ignored.unlink()
            self.assertEqual('synced',sync()['status'])
            self.assertEqual(tip,self.git('rev-parse','HEAD'))

    def test_boundaries(self):
        (self.projects/'alias').symlink_to(self.src)
        self.assertFalse(self.job('find')['matches'])
        for parts,url in [(('alias','x'),URL),(('..','x'),URL),(('x',),'file:///tmp/x'),
                          (('x',),'https://other.example/demo/test.git'),(('x',),URL+'?x')]:
            with self.assertRaises(subprocess.CalledProcessError):
                self.job('clone',*parts,url=url)
        self.assertFalse((self.src/'x').exists())
        self.assertFalse((self.projects/'x').exists())

if __name__=='__main__':
    unittest.main()
