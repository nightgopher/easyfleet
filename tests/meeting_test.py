import argparse
import io
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch, Mock

api = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'deploy/fleet-meeting'))
env = api['main'].__globals__


def event(text='样本', mid='901'):
    return dict(event_type='transcript_received', payload=dict(meeting=dict(id=mid),
        transcript_received_items=[dict(sentence_id='123', start_time_ms='1797393484000',
        end_time_ms='2026-12-16T03:58:06Z', speaker=dict(user_name='A'), text=text)]))


class MeetingTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        home = patch.dict(os.environ, HOME=root.name)
        home.start()
        self.addCleanup(home.stop)
        self.folder = Path(root.name) / '.local/share/easyfleet/meetings/901'
        self.join = dict(meeting=dict(id='901', meeting_no='123456789'))
        self.data = dict(meeting=dict(id='901', status='ended'), has_more=False,
                         events=[event(), event('修订'), event('错场', '902'), dict(event_type='chat')])

    def test_input(self):
        self.assertEqual(api['number']('123 456 789'), '123456789')
        for bad in ('https://other.test/j/123456789', '../123456789', '123', '123456789?x'):
            with self.assertRaises(argparse.ArgumentTypeError):
                api['number'](bad)

    def invoke(self, responses):
        call = Mock(side_effect=responses)
        with patch.dict(env, call=call), patch('sys.argv', ['m','--join','https://vc.feishu.cn/j/123456789']):
            api['main']()
        return call

    def test_capture(self):
        call = self.invoke([self.join, self.data])
        self.assertEqual(call.call_count, 2)
        path = self.folder / 'captions.json'
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        rows = json.loads(path.read_text())
        self.assertEqual(list(rows), ['123'])
        self.assertEqual(rows['123']['text'], '修订')
        self.assertEqual(rows['123']['start'][11:19], '11:58:04')
        with patch('sys.stdout', new_callable=io.StringIO) as out:
            api['lookup']('901', '11:58')
            self.assertIn('修订', out.getvalue())
        with patch('subprocess.run', return_value=Mock(returncode=0, stdout='草稿 [11:58:04]')) as pi:
            api['review']('901', 'example/model')
            args = pi.call_args.args[0]
            for flag in ['--no-session','--no-context-files','--no-tools','--no-extensions']:
                self.assertIn(flag, args)
            self.assertEqual(pi.call_args.kwargs['input'], '2026-12-16 [11:58:04] 修订')
            self.assertEqual((self.folder/'draft.md').read_text(), '草稿 [11:58:04]')

    def test_citations(self):
        rows = [{'start': '2026-12-16T11:58:04+08:00'}]
        for bad in ('暂无引用', '[11:58:04] [11:58:03]'):
            with self.assertRaises(ValueError):
                api['check_citations'](bad, rows)

    def test_incomplete(self):
        for bad in (dict(self.data, has_more=True), dict(self.data, meeting=dict(id='902'))):
            with self.assertRaises(ValueError):
                api['merge']({}, bad, '901')

    def test_interrupt(self):
        call = Mock(side_effect=[self.join, KeyboardInterrupt(), {}])
        with patch.dict(env, call=call), patch('sys.argv', ['m','--join','123456789']):
            with self.assertRaises(KeyboardInterrupt):
                api['main']()
        call.assert_called_with('leave', '--meeting-id', '901')

    def test_bot(self):
        reply = Mock(returncode=0, stdout=b'{"ok":true,"data":{"id":"901"}}')
        with patch('subprocess.run', return_value=reply) as proc:
            self.assertEqual(api['call']('join'), {'id':'901'})
            self.assertIn('bot', proc.call_args.args[0])
            reply.returncode = 1
            with self.assertRaises(RuntimeError):
                api['call']('join')
            self.assertEqual(proc.call_count, 2)


if __name__ == '__main__':
    unittest.main()
