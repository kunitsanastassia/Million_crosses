"""Offline regression tests: python -m unittest discover -s tests -v."""
import asyncio
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

# Keep tests runnable without secrets, VK access, or installed dependencies.
if importlib.util.find_spec('requests') is None:
    requests=ModuleType('requests')
    exceptions=ModuleType('requests.exceptions')
    exceptions.RequestException=type('RequestException',(Exception,),{})
    requests.exceptions=exceptions
    requests.post=Mock()
    sys.modules.update({'requests':requests,'requests.exceptions':exceptions})
if importlib.util.find_spec('dotenv') is None:
    dotenv=ModuleType('dotenv')
    dotenv.load_dotenv=lambda:None
    sys.modules['dotenv']=dotenv
if importlib.util.find_spec('vk_api') is None:
    module=ModuleType('vk_api')
    longpoll=ModuleType('vk_api.bot_longpoll')
    longpoll.VkBotEventType=SimpleNamespace(MESSAGE_NEW='message_new')
    longpoll.VkBotLongPoll=Mock()
    module.exceptions=SimpleNamespace(ApiHttpError=type('ApiHttpError',(Exception,),{}),
                                     ApiError=type('ApiError',(Exception,),{}))
    module.VkApi=Mock()
    sys.modules.update({'vk_api':module,'vk_api.bot_longpoll':longpoll})
import bot


class MilestoneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.state=self.root/'state.json'
        self.patcher=patch.object(bot,'STATE_FILE',self.state)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.vk=MagicMock()
        self.peer=2000000042
        self.admins={11}

    def old_state(self,total):
        self.state.write_text(json.dumps({'total':total}),encoding='utf-8')

    async def command(self,text,uid=12,peer=None):
        await bot.process(self.vk,{'from_id':uid,'peer_id':peer or self.peer,'text':text},self.admins)

    def pending(self):
        return bot.read_state()['pending_milestones']

    async def test_threshold_exact_and_sent_in_same_chat(self):
        self.old_state(49999)
        await self.command('/add 1')
        self.assertEqual(bot.load_total(),50000)
        self.assertEqual(len(self.pending()),1)
        self.assertEqual(self.pending()[0]['threshold'],50000)
        self.assertEqual(self.pending()[0]['peer'],self.peer)
        self.vk.messages.send.assert_called_once()
        with patch.object(bot,'upload_milestone',return_value='photo-7_1') as upload:
            self.assertTrue(bot.deliver_next_milestone(self.vk))
            upload.assert_called_once_with(self.vk,50000,self.peer)
        call=self.vk.messages.send.call_args.kwargs
        self.assertEqual(call['peer_id'],self.peer)
        self.assertEqual(call['attachment'],'photo-7_1')
        self.assertFalse(bot.deliver_next_milestone(self.vk))
        self.assertEqual(bot.load_total(),50000)

    async def test_all_11_thresholds_crossed_in_order(self):
        await self.command('/add 1200000')
        expected=[50000]+list(range(100000,1000001,100000))
        self.assertEqual([x['threshold'] for x in self.pending()],expected)
        with patch.object(bot,'upload_milestone',return_value='photo-7_1') as upload:
            for n in expected:
                self.assertTrue(bot.deliver_next_milestone(self.vk))
                self.assertEqual(upload.call_args.args[1],n)
            self.assertFalse(bot.deliver_next_milestone(self.vk))
        self.assertIn('МИЛЛИОН КРЕСТИКОВ СОБРАН',self.vk.messages.send.call_args.kwargs['message'])
        self.assertEqual(bot.load_total(),1200000)

    async def test_legacy_state_does_not_repeat_old_thresholds(self):
        self.old_state(150000)
        await self.command('/add 50000')
        self.assertEqual([x['threshold'] for x in self.pending()],[200000])

    async def test_below_threshold_no_postcard(self):
        await self.command('/add 123')
        self.assertEqual(bot.load_total(),123)
        self.assertEqual(self.pending(),[])

    async def test_reduction_and_recross_do_not_duplicate(self):
        self.old_state(49999)
        await self.command('/add 1')
        with patch.object(bot,'upload_milestone',return_value='photo-7_1'):
            bot.deliver_next_milestone(self.vk)
        await self.command('/sub 500',uid=11)
        await self.command('/add 500')
        self.assertEqual(bot.load_total(),50000)
        self.assertFalse(bot.deliver_next_milestone(self.vk))

    async def test_set_does_not_create_manual_postcards(self):
        await self.command('/set 299999',uid=11)
        self.assertEqual(self.pending(),[])
        await self.command('/add 1')
        self.assertEqual([x['threshold'] for x in self.pending()],[300000])

    async def test_non_admin_commands_and_invalid_add(self):
        await self.command('/set 50000')
        await self.command('/sub 5')
        await self.command('/progress')
        await self.command('/help')
        for bad in ('/add 0','/add -5','/add 1.5','/add nonsense'):
            await self.command(bad)
        self.assertEqual(bot.load_total(),0)
        self.assertEqual(self.pending(),[])

    async def test_global_counter_but_origin_chat_per_postcard(self):
        self.old_state(49990)
        await self.command('/add 5',peer=2000000042)
        await self.command('/add 5',peer=2000000043)
        await self.command('/add 50000',peer=2000000042)
        self.assertEqual(bot.load_total(),100000)
        self.assertEqual([x['peer'] for x in self.pending()],[2000000043,2000000042])

    async def test_failed_upload_does_not_block_counter_or_lose_notification(self):
        await self.command('/add 50000')
        with patch.object(bot,'upload_milestone',side_effect=TimeoutError):
            with self.assertRaises(TimeoutError): bot.deliver_next_milestone(self.vk)
        self.assertEqual(bot.load_total(),50000)
        await self.command('/add 30')
        self.assertEqual(bot.load_total(),50030)
        with patch.object(bot,'upload_milestone',return_value='photo-7_1'):
            self.assertTrue(bot.deliver_next_milestone(self.vk))
        self.assertEqual(self.pending(),[])

    async def test_restart_after_uncertain_send_reuses_attachment_and_random_id(self):
        await self.command('/add 50000')
        rid=self.pending()[0]['random_id']
        self.vk.messages.send.side_effect=TimeoutError
        with patch.object(bot,'upload_milestone',return_value='photo-7_1') as upload:
            with self.assertRaises(TimeoutError): bot.deliver_next_milestone(self.vk)
            first=self.vk.messages.send.call_args.kwargs.copy()
            self.assertEqual(first['random_id'],rid)
            self.assertEqual(self.pending()[0]['attachment'],'photo-7_1')
            self.vk.messages.send.side_effect=None
            self.assertTrue(bot.deliver_next_milestone(self.vk))
            self.assertEqual(self.vk.messages.send.call_args.kwargs,first)
            upload.assert_called_once()
        self.assertEqual(bot.load_total(),50000)
        self.assertEqual(self.pending(),[])

    async def test_normal_reply_failure_still_persists_threshold(self):
        self.vk.messages.send.side_effect=TimeoutError
        with self.assertRaises(TimeoutError): await self.command('/add 50000')
        self.assertEqual(bot.load_total(),50000)
        self.assertEqual(len(self.pending()),1)
        self.vk.messages.send.side_effect=None
        with patch.object(bot,'upload_milestone',return_value='photo-7_1'):
            bot.deliver_next_milestone(self.vk)
        self.assertEqual(bot.load_total(),50000)

    async def test_worker_retries_pending_without_new_messages(self):
        await self.command('/add 50000')
        with patch.object(bot,'upload_milestone',side_effect=[TimeoutError(), 'photo-7_1']) as upload, patch.object(bot,'MILESTONE_RETRY_SECONDS',0.01):
            task=asyncio.create_task(bot.worker(asyncio.Queue(),self.vk,self.admins))
            try:
                for _ in range(60):
                    if not self.pending(): break
                    await asyncio.sleep(.05)
                self.assertEqual(self.pending(),[])
                self.assertEqual(upload.call_count,2)
                self.assertEqual(bot.load_total(),50000)
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)

    async def test_actual_upload_flow_mocked(self):
        (self.root/'50000.jpg').write_bytes(b'fake jpg only for unit test')
        self.vk.photos.getMessagesUploadServer.return_value={'upload_url':'https://example.invalid/upload'}
        self.vk.photos.saveMessagesPhoto.return_value=[{'owner_id':-7,'id':88,'access_key':'key'}]
        response=MagicMock()
        response.json.return_value={'photo':'uploaded','server':123,'hash':'hash'}
        with patch.object(bot,'MILESTONE_DIR',self.root), patch.object(bot.requests,'post',return_value=response) as post:
            self.assertEqual(bot.upload_milestone(self.vk,50000,self.peer),'photo-7_88_key')
            post.assert_called_once()
            self.assertEqual(post.call_args.kwargs['timeout'],(5,20))
        self.vk.photos.getMessagesUploadServer.assert_called_once_with(peer_id=self.peer)
        self.vk.photos.saveMessagesPhoto.assert_called_once_with(photo='uploaded',server=123,hash='hash')


if __name__=='__main__':
    unittest.main()
