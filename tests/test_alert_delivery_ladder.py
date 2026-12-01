#!/usr/bin/env python3
"""v17.5 — test_alert_delivery_ladder.py (مواصفة §11)

محرك التسليم (الحزمة ج): الميزانيات المنفصلة، سياسات الأصناف، الإمهال،
ذاكرة رفض tg://user?id، إيصال AlertBotClient (truthiness متوافق)،
والسطر الموحد [DELIVERY].
"""

import asyncio
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from alert_delivery import (  # noqa: E402
    deliver_alert, DeliveryReceipt,
    STATE_DELIVERED_FULL, STATE_HELD_NO_BOT, STATE_FAILED_FINAL,
    mark_tg_user_blocked, tg_user_is_blocked,
)
from alert_plan import AlertSpec, ChatSpec, SenderSpec  # noqa: E402
from alert_ui import SendReceipt  # noqa: E402


def _spec(h="j"):
    return AlertSpec(
        message_hash=h,
        chat=ChatSpec(id=-100123, username="g", link_quality="public"),
        sender=SenderSpec(id=5, usernames=("u1",), type="user"),
        message_id=9,
    )


class _OkBot:
    enabled = True
    last_tier = "T6"
    last_alert_message_id = 321
    last_delivered_keyboard = '[[{"text":"m","url":"https://t.me/u1"}]]'

    async def send(self, data, analysis, **kw):
        data["_alert_message_id"] = 321
        return (True, "username", "")


class _NotMemberBot:
    enabled = True
    last_tier = "T1"

    async def _notify_membership_lost(self):
        self.healed = True

    async def send(self, data, analysis, **kw):
        return (False, None, "Bad Request: bot is not a member of the target chat")


class _PermBot:
    enabled = True
    last_tier = "T1"

    async def send(self, data, analysis, **kw):
        return (False, None, "Bad Request: chat administrator rights required")


class _UserButtonBot:
    enabled = True
    last_tier = "T1"

    async def send(self, data, analysis, **kw):
        return (False, None, "Bad Request: BUTTON_USER_INVALID")


def test_success_receipt_full_keyboard():
    async def run():
        data = {}
        r = await deliver_alert(_spec("ok"), alert_bot=_OkBot(), data=data,
                                analysis={}, account_name="t")
        assert r.ok and r.state == STATE_DELIVERED_FULL
        assert r.bot_message_id == 321
        assert r.buttons_delivered == 1  # من delivered_keyboard الفعلية
        assert r.transport == "bot_api" and r.tier == "T6"
        assert "[DELIVERY]" in r.to_log_line("ok") and "state=FULL" in r.to_log_line("ok")
    asyncio.get_event_loop().run_until_complete(run())


def test_not_member_triggers_heal_and_hold():
    async def run():
        bot = _NotMemberBot()
        r = await deliver_alert(_spec("nm"), alert_bot=bot, data={},
                                analysis={}, account_name="t")
        assert r.state == STATE_HELD_NO_BOT and r.degraded
        assert r.error_class == "NOT_MEMBER"
        assert r.hold_ms > 0
        assert getattr(bot, "healed", False)  # الإصلاح الذاتي أُطلق
    asyncio.get_event_loop().run_until_complete(run())


def test_permanent_is_final_logged_failure():
    async def run():
        r = await deliver_alert(_spec("perm"), alert_bot=_PermBot(), data={},
                                analysis={}, account_name="t")
        assert r.state == STATE_FAILED_FINAL and r.error_class == "PERMANENT"
        assert not r.ok
    asyncio.get_event_loop().run_until_complete(run())


def test_user_button_marks_rejection_memory():
    async def run():
        r = await deliver_alert(_spec("ub"), alert_bot=_UserButtonBot(), data={},
                                analysis={}, account_name="t")
        assert r.state == STATE_FAILED_FINAL and r.error_class == "USER_BUTTON"
        # ذاكرة الرفض سُجّلت (خصوصية → TTL طويل)
        assert tg_user_is_blocked(5)
    asyncio.get_event_loop().run_until_complete(run())


def test_tg_user_block_memory_ttl_classes():
    mark_tg_user_blocked(424242, "TRANSIENT")  # عابر → TTL قصير
    assert tg_user_is_blocked(424242)
    assert not tg_user_is_blocked(999999)  # لم يُسجل


def test_no_bot_transport_holds():
    async def run():
        r = await deliver_alert(_spec("nb"), alert_bot=None, data={},
                                analysis={}, account_name="t")
        assert r.state == STATE_HELD_NO_BOT
        assert r.degraded_reason == "no_bot_transport"
    asyncio.get_event_loop().run_until_complete(run())


def test_send_buttons_receipt_truthiness_compatible():
    """مواصفة §5.9: SendReceipt truthiness مطابق للـbool القديم —
    كل مستدعاء قائم يقارن بالصدق يعمل كما كان."""
    r_ok = SendReceipt(ok=True, message_id=7, markup_json="[[1]]")
    r_bad = SendReceipt(ok=False)
    assert bool(r_ok) is True and bool(r_bad) is False
    assert r_ok.message_id == 7 and "1" in r_ok.markup_json


def test_receipt_budget_fields_isolated():
    """عيب P7: لا عدّاد مشترك — حقول الميزانيات منفصلة في الإيصال."""
    r = DeliveryReceipt()
    assert r.rate_limit_waits == 0 and r.transient_retries == 0
    r.rate_limit_waits = 2
    r.transient_retries = 1
    assert r.rate_limit_waits != r.transient_retries
