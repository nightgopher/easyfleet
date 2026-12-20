import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock,patch

api=runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/meeting_service.py'))
env=api['request'].__globals__
request=api['request']
join=dict(action='join',invite='会议 ID：123 456 789 https://vc.feishu.cn/j/123456789',minutes=30,auto=True)
meeting=dict(id='1000',meeting_no='123456789',topic='合成测试')
item=dict(sentence_id='1',start_time_ms='1797393484000',end_time_ms='1797393485000',text='测试')
data=dict(meeting=dict(meeting,status='ended'),events=[dict(event_type='transcript_received',
          payload=dict(meeting=meeting,transcript_received_items=[item]))])

class Worker(unittest.TestCase):
    def setUp(self):
        home=tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.call=Mock(side_effect=[dict(meeting=meeting),data])
        self.start=Mock()
        cfg=patch.dict(env,HOME=Path(home.name),jobs={},ready=lambda:True,launch=self.start,
                       call=self.call,generate=lambda j,q:'测试 [11:58:04]')
        cfg.start()
        self.addCleanup(cfg.stop)

    def test_complete_and_ask(self):
        j=request('u',join)
        self.assertIn('error',request('u',join))
        env['listen'](env['jobs'][j['id']])
        get=dict(id=j['id'],action='detail')
        self.assertIn('error',request('other',get))
        self.assertEqual(request('other',{})['jobs'],[])
        self.assertEqual(request('u',get)['draft'],'测试 [11:58:04]')
        self.assertEqual(self.call.call_count,2)
        request('u',dict(get,action='review',question='什么时间'))
        env['review'](env['jobs'][j['id']])
        self.assertEqual(request('u',get)['answers'][0]['question'],'什么时间')

    def test_poll_recovery_and_correction(self):
        key=request('u',dict(join,auto=False))['id']
        end=json.loads(json.dumps(data))
        end['events'][0]['payload']['transcript_received_items'][0]['text']='修正'
        self.call.side_effect=[dict(meeting=meeting),dict(data,meeting=meeting),TimeoutError(),end]
        with patch('time.sleep') as sleep,patch('time.monotonic',side_effect=[0,1,3,6]):
            env['listen'](env['jobs'][key])
        self.assertEqual(sum(c.args[0] for c in sleep.call_args_list),5)
        out=request('u',dict(action='detail',id=key))
        self.assertFalse(out['delayed'])
        self.assertEqual(out['captionVersion'],2)
        self.assertEqual(out['captions'],[['11:58:04','修正']])

    def test_stop(self):
        key=request('u',dict(join,auto=False))['id']
        request('u',dict(action='stop',id=key))
        self.call.side_effect=[dict(meeting=meeting),dict(data,meeting=meeting),{}]
        env['listen'](env['jobs'][key])
        self.call.assert_called_with('leave','--meeting-id','1000')
        self.assertEqual(request('u',dict(action='detail',id=key))['phase'],'saved')

    def test_wrong_profile_or_ambiguous(self):
        with patch.dict(env,ready=lambda:False):
            self.assertIn('error',request('u',join))
        self.assertIn('error',request('u',dict(join,invite=join['invite']+' 会议号 123456788')))
        self.start.assert_not_called()

    def test_join_diagnostic(self):
        key=request('u',join)['id']
        self.call.side_effect=env['lib']['MeetingError'](dict(code=121003,message='private text',log_id='unsafe example'))
        env['listen'](env['jobs'][key])
        out=request('u',dict(action='detail',id=key))
        self.assertEqual(out['phase'],'join_failed')
        self.assertIn('121003',out['joinError'])
        self.assertNotIn('private text',out['joinError'])
        self.assertNotIn('unsafe example',out['joinError'])
        self.assertIn('error',request('u',dict(join,invite='1234567890')))

    def test_model_failure(self):
        key=request('u',join)['id']
        with patch.dict(env,generate=Mock(side_effect=RuntimeError())):
            env['listen'](env['jobs'][key])
        out=request('u',dict(action='detail',id=key))
        self.assertEqual(out['phase'],'review_failed')
        self.assertEqual(out['count'],1)
