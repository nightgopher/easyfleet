import json
from pathlib import Path
import re
import runpy
import tempfile
import time
import threading
import unittest
from unittest.mock import Mock,patch

mod=runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/expert_bots.py'))


class Bots(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        parent=self.parent=Mock(home=Path(temp.name),cfg={'owner':'u','app':'cli_main'},warnings={})
        parent.path=parent.home/'parent.json'
        parent.save=lambda path,text:path.write_text(text)
        parent.dispatch.native=runpy.run_path(str(Path(__file__).resolve().parents[1]/'deploy/native_experts.py'))['native']
        parent.dispatch.business={k:'role-'+k for k in mod['PROFILES']}
        parent.dispatch.roles.return_value={k:dict(id=v,rev=1,name=k) for k,v in parent.dispatch.business.items()}
        parent.dispatch.work={'SENSITIVE':re.compile('password')}
        parent.dispatch.consult.return_value='ok'
        parent.web_meter.return_value='meter'
        self.rows={k:dict(app='cli_'+k,self='ou_'+k,role=v) for k,v in parent.dispatch.business.items()}
        self.path=parent.path.with_suffix('.expert-bots')
        self.path.write_text(json.dumps(self.rows))
        self.path.chmod(0o600)
        self.event=dict(type=mod['EVENT'],chat_type='p2p',sender_type='user',sender_id='ou_skills',
                        message_id='om_123',create_time=int(time.time()*1000),content='hello',message_type='text')
        def identity(args,**kw):
            profile=args[args.index('--profile')+1]
            lane=next(k for k,v in mod['PROFILES'].items() if v==profile)
            return Mock(stdout=json.dumps(dict(appId='cli_'+lane,profile=profile,identity='bot')))
        self.cli=patch('subprocess.run',side_effect=identity)
        self.cli.start()
        self.addCleanup(self.cli.stop)

    def bot(self,k='skills'):
        return mod['Direct'](self.parent,k,self.rows[k],Mock(),lambda a,i:('text',{'text':a}))

    def test_direct_native_has_no_legacy_ttl_or_wrapper(self):
        direct=self.bot()
        role=self.parent.dispatch.roles()['skills']
        role['runtime']='00000000-0000-4000-8000-000000000001'
        self.parent.dispatch.sessions.ask.return_value='原生回复'
        for text in ('在吗','读 https://github.com/demo/repo','现在可以测试了吧','/clear'):
            self.assertEqual(direct.analyze(text),'原生回复')
            self.parent.dispatch.sessions.ask.assert_called_with(role,text,'direct-cli_skills-ou_skills')
        self.parent.dispatch.consult.assert_not_called()
        self.assertFalse(direct.history)

    def test_only_own_private_chat_and_durable_dedup(self):
        bot=self.bot()
        for change in [dict(sender_id='ou_other'),dict(sender_type='bot'),dict(chat_type='group'),
                       dict(create_time=0),dict(message_id='bad')]:
            bot.receive(dict(self.event,**change))
        bot.api.cli.assert_not_called()
        bot.receive(self.event)
        bot.receive(self.event)
        self.assertEqual(bot.incoming.qsize(),1)
        bot.reply_one()
        sends=[c for c in bot.api.cli.call_args_list if c.args[1]=='+messages-send']
        self.assertEqual(len(sends),1)
        self.assertIn('ou_skills',sends[0].args)
        self.assertEqual(sends[0].kwargs['role'],'bot')
        other=self.bot()
        other.receive(self.event)
        other.api.cli.assert_not_called()
        self.parent.dispatch.consult.assert_called_once()

    def test_private_link_is_current_turn_only(self):
        bot=self.bot()
        self.assertIn('GitHub',bot.analyze('在吗'))
        self.parent.dispatch.consult.assert_not_called()
        msg='帮我上架一下https://github.com/demo/test 这个技能吧'
        bot.receive(dict(self.event,content=msg))
        bot.reply_one()
        self.assertEqual(self.parent.dispatch.consult.call_args.kwargs['owner_text'],msg)
        bot.analyze('现在怎么样')
        self.assertEqual(self.parent.dispatch.consult.call_args.kwargs['owner_text'],'现在怎么样')

    def test_separate_context_and_meter(self):
        skills=self.bot()
        skills.receive(self.event)
        skills.reply_one()
        presales=self.bot('presales')
        presales.receive(dict(self.event,sender_id='ou_presales',content='SOR'))
        presales.reply_one()
        self.assertEqual(self.parent.dispatch.consult.call_args.args[1],'SOR')
        delivery=self.bot('delivery')
        delivery.receive(dict(self.event,sender_id='ou_delivery',content='Router'))
        delivery.reply_one()
        self.parent.web_meter.assert_called_once()
        self.assertEqual(self.parent.web_meter.call_args.args[1],[dict(text='Router')])
        self.parent.send.assert_not_called()
        self.parent.answer.assert_not_called()

    def test_app_drift_and_duplicate_bindings(self):
        bot=self.bot()
        with patch('subprocess.run',return_value=Mock(stdout='{}')):
            with self.assertRaises(ValueError):bot.receive(self.event)
        for app in ['cli_main','cli_presales']:
            self.rows['skills']['app']=app
            self.path.write_text(json.dumps(self.rows))
            with self.assertRaises(ValueError):bot.receive(self.event)
        bot.api.cli.assert_not_called()

    def test_react_before_analysis_and_cleanup_after_failure(self):
        for lane in mod['PROFILES']:
            bot=self.bot(lane)
            calls=[]
            added=threading.Event()
            removed=threading.Event()
            def cli(*args,**kw):
                calls.append((args,kw))
                if args[1]=='+messages-send':
                    raise TimeoutError()
                if args[2]=='create':
                    added.set()
                    return {'reaction_id':'rid'}
                removed.set()
            bot.api.cli.side_effect=cli
            bot.receive(dict(self.event,sender_id='ou_'+lane))
            self.assertTrue(added.wait(2))
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0][0][4],'om_123')
            self.assertEqual(json.loads(calls[0][1]['stdin'])['reaction_type']['emoji_type'],'Typing')
            with self.assertRaises(TimeoutError):
                bot.reply_one()
            self.assertTrue(removed.wait(2))
            self.assertEqual(calls[-1][0][2:7],('delete','--message-id','om_123','--reaction-id','rid'))
            self.assertTrue(all(c[1]['role']=='bot' for c in calls))
            self.assertFalse(bot.pending)
            for _ in range(100):
                with bot.typing_lock:
                    if not bot.reactions:break
                time.sleep(.01)
            self.assertFalse(bot.reactions)
        self.parent.api.cli.assert_not_called()

    def test_queued_typing_and_late_response(self):
        bot=self.bot()
        added={k:threading.Event() for k in ('om_123','om_next')}
        deleted={k:threading.Event() for k in added}
        release=threading.Event()
        def cli(*args,**kw):
            if args[1]=='+messages-send':
                return {}
            mid=args[4]
            if args[2]=='create':
                added[mid].set()
                if mid=='om_123':
                    release.wait(2)
                return dict(reaction_id=mid+'rid')
            deleted[mid].set()
        bot.api.cli.side_effect=cli
        for mid in added:
            bot.receive(dict(self.event,message_id=mid))
        self.assertTrue(all(e.wait(2) for e in added.values()))
        self.parent.dispatch.consult.assert_not_called()
        bot.reply_one()
        release.set()
        self.assertTrue(deleted['om_123'].wait(2))
        self.assertFalse(deleted['om_next'].is_set())
        bot.reply_one()
        self.assertTrue(deleted['om_next'].wait(2))
        for _ in range(100):
            with bot.typing_lock:
                if not bot.reactions:break
            time.sleep(.01)
        self.assertEqual(json.loads(bot.typing_path.read_text()),{})

    def test_no_reaction_on_backfill_and_permission_failure(self):
        bot=self.bot()
        bot.receive(dict(self.event,create_time=int((time.time()-150)*1000)))
        bot.reply_one()
        bot.api.cli.assert_called_once()
        self.assertEqual(bot.api.cli.call_args.args[1],'+messages-send')
        bot.api.cli.side_effect=PermissionError()
        bot.typing('om_a',threading.Event())
        self.assertIn('expert-skills-typing',self.parent.warnings)

    def test_expired_context_and_sensitive(self):
        bot=self.bot()
        bot.analyze('abc')
        for m in bot.history:m['at']-=700
        bot.analyze('xyz')
        self.assertNotIn('abc',self.parent.dispatch.consult.call_args.args[1])
        bot.analyze('/clear')
        self.assertFalse(bot.history)
        self.assertIn('敏感',bot.analyze('password=private'))
        self.assertEqual(self.parent.dispatch.consult.call_count,2)

    def test_repository_version_survives_restart_but_not_clear_or_role_change(self):
        self.parent.epoch=1
        bot=self.bot()
        def consult(role,prompt,owner_text,repository):
            repository['data']=dict(repository='example/repo',commit='2'*40,body='private body')
            return 'ok'
        self.parent.dispatch.consult.side_effect=consult
        bot.analyze('message contents https://github.com/example/repo')
        saved=bot.pin_path.read_text()
        self.assertNotIn('message contents',saved)
        self.assertNotIn('private body',saved)
        other=self.bot()
        self.parent.dispatch.consult.side_effect=None
        other.analyze('现在你可以测试下技能了吧')
        self.assertEqual(other.repository['pin'],('example/repo','2'*40))
        self.assertFalse(self.bot('presales').pin_path.exists())
        other.analyze('/clear')
        self.assertFalse(other.pin_path.exists())
        self.assertFalse(other.repository)
        other.pin_path.write_text(saved)
        self.parent.dispatch.roles.return_value['skills']['rev']=2
        self.bot().analyze('技能')
        self.assertFalse(other.pin_path.exists())
        self.parent.dispatch.roles.return_value['skills']['rev']=1
        pin=json.loads(saved)
        pin['until']=time.time()-10
        other.pin_path.write_text(json.dumps(pin))
        self.bot().analyze('继续')
        self.assertFalse(other.pin_path.exists())
