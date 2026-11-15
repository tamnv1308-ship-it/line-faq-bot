import ast
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from co_flow import PRIVATE_CO_OWNER as OWNER
import telegram_faq
from bao_tri.kiem_thu import test_telegram_bridge as transport_tests
ENV = transport_tests.ENV
from bao_tri.kiem_thu.test_forward_drafts import form


class FAQTests(TestCase):
    def setUp(self):
        self.sheet = Mock()
        self.sheet.load_sheet.return_value = {'demo': 'Demo from sheet', 'de': 'Short key', 'co': 'CO guide', '298': 'Numeric guide'}
        self.sheet.reload.return_value = self.sheet.load_sheet.return_value
        self.reply = Mock()
        self.handle = telegram_faq.install(self.reply, self.sheet, owner=OWNER, admins=['admin'], username='test_tao_bot')

    def event(self, text, user=OWNER):
        return SimpleNamespace(platform='telegram', message=SimpleNamespace(text=text), source=SimpleNamespace(user_id=user), reply_token='tgr:1:1')

    def test_bang_slash_numeric_case_and_targeted_commands(self):
        for command in ['!demo', '/demo', '/DEMO@test_tao_bot', '!demo@test_tao_bot', '!298', '/298@test_tao_bot']:
            self.assertTrue(self.handle(self.event(command)))
            self.assertIn('guide' if '298' in command else 'Demo from sheet', self.reply.call_args.args[1])

    def test_reserved_actions_and_other_bots_never_use_sheets(self):
        for command in ['!co 2026CO123', '/bot off', '!gom', '/taoco '+form(), 'XACNHAN 0123456789', form(), '/demo@other_bot', '!demo@other_bot', '/298@other_bot', '!say bot | text']:
            self.assertFalse(self.handle(self.event(command)), command)
        self.sheet.load_sheet.assert_not_called()
        self.reply.assert_not_called()

    def test_explicit_faq_resolves_reserved_sheet_key_without_co_action(self):
        self.assertTrue(self.handle(self.event('/faq co')))
        self.assertEqual(self.reply.call_args.args[1], '✅ Em tìm được thông tin:\n\nCO guide')

    def test_list_and_reload_require_existing_admin_identity(self):
        for command in ['!list', '/reload']:
            self.handle(self.event(command, 'telegram:99'))
            self.assertIn('ADM', self.reply.call_args.args[1])
        self.sheet.load_sheet.assert_not_called(); self.sheet.reload.assert_not_called()
        self.handle(self.event('/reload', 'admin')); self.sheet.reload.assert_called_once()
        self.handle(self.event('!list')); self.assertIn('demo', self.reply.call_args.args[1])

    def test_sheet_failure_is_clear_and_does_not_leak_error_details(self):
        self.sheet.load_sheet.side_effect = RuntimeError('secret-token-and-private-sheet-url')
        self.assertTrue(self.handle(self.event('!demo')))
        self.assertIn('chưa đọc được Google Sheets', self.reply.call_args.args[1])
        self.assertNotIn('secret', self.reply.call_args.args[1])

    def test_transport_error_propagates_to_existing_retry_ledger(self):
        self.reply.side_effect = RuntimeError('delivery failed')
        with self.assertRaises(RuntimeError): self.handle(self.event('!demo'))

    def test_new_sheet_values_are_used_and_unknown_is_not_guessed(self):
        self.handle(self.event('!demo'))
        self.sheet.load_sheet.return_value = {'demo': 'Updated'}
        self.handle(self.event('!demo')); self.assertIn('Updated', self.reply.call_args.args[1])
        self.handle(self.event('!doesnotexist')); self.assertIn('Chưa có từ khóa', self.reply.call_args.args[1])

    def test_line_dispatch_and_help_do_not_read_google(self):
        event = self.event('!demo'); event.platform = 'line'; self.assertFalse(self.handle(event))
        self.handle(self.event('/faq')); self.assertIn('/demo@test_tao_bot', self.reply.call_args.args[1])
        self.sheet.load_sheet.assert_not_called()


class FAQTransportTests(TestCase):
    link = transport_tests.TelegramTests.link
    update = transport_tests.TelegramTests.update
    jobs = transport_tests.TelegramTests.jobs

    def setUp(self):
        transport_tests.TelegramTests.setUp(self)
        self.sheet = Mock(); self.sheet.load_sheet.return_value = {'demo': 'Source answer', '298': 'Numeric answer', 'co': 'FAQ CO'}
        self.faq = telegram_faq.install(self.bridge.reply, self.sheet, owner=OWNER, username=ENV['TELEGRAM_BOT_USERNAME'])
        self.handlers = (self.faq, self.handle)

    def test_actual_bridge_routes_faq_without_creating_jobs(self):
        for text in ['!demo', '/demo@test_tao_bot', '/298@test_tao_bot', '/faq co']:
            self.bridge.process(self.update(text,uid=99),self.handlers)
        self.assertEqual(len(self.api.calls),4); self.assertEqual(self.jobs(),[])
        self.assertIn('Source answer',self.api.calls[0][1]['text'])

    def test_existing_access_gate_precedes_sheet_access(self):
        for kwargs in [dict(uid=99,group=None), dict(uid=99,group=-999)]:
            self.bridge.process(self.update('/demo',**kwargs),self.handlers)
        self.sheet.load_sheet.assert_not_called()
        self.bridge.process(self.update('!demo',uid=1,group=None),self.handlers)
        self.sheet.load_sheet.assert_called_once()

    def test_webhook_redelivery_sends_faq_once_and_preserves_jobs(self):
        update=self.update('!demo',uid=99); headers={'X-Telegram-Bot-Api-Secret-Token':ENV['TELEGRAM_WEBHOOK_SECRET']}
        for _ in range(2):self.assertEqual(self.http.post('/telegram/webhook',json=update,headers=headers).status_code,200)
        for _ in range(2):self.bridge.drain(self.handlers,logging.getLogger(__name__))
        self.assertEqual(len(self.api.calls),1);self.assertEqual(self.jobs(),[])

    def test_co_form_and_lookup_remain_on_original_dispatcher(self):
        self.bridge.process(self.update('/co 2026CO123',uid=99),self.handlers)
        self.sheet.load_sheet.assert_not_called()
        self.bridge.process(self.update('/taoco '+form(),uid=99),self.handlers)
        self.assertEqual(len(self.jobs()),1);self.sheet.load_sheet.assert_not_called()

    def test_faq_works_while_owner_gather_draft_is_open(self):
        self.bridge.process(self.update('/gom',uid=1,group=None),self.handlers)
        before=len(self.api.calls)
        self.bridge.process(self.update('/demo',uid=1,group=None),self.handlers)
        self.assertEqual(len(self.api.calls),before+1)
        self.assertIn('Source answer',self.api.calls[-1][1]['text']);self.assertEqual(self.jobs(),[])

    def test_production_scheduler_includes_faq_before_co(self):
        tree=ast.parse(Path('app.py').read_text())
        drains=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='drain' and isinstance(n.func.value,ast.Name) and n.func.value.id=='telegram']
        self.assertEqual(len(drains),1)
        self.assertEqual([n.id for n in drains[0].args[0].elts],['handle_summary','handle_faq','handle_co'])
