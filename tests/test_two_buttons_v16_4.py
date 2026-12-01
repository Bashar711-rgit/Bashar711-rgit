"""ضمان الزرين «مراسلة» + «قروب» على كل تنبيه — v16.4.0 (MTProto أولاً).

الجذر (مقاييس الإنتاج قبل الإصلاح):
  مرسل بلا username → زر المرسل tg://user?id → Bot API يرفض الحمولة
  (BUTTON_USER_INVALID — البوت لم يرَ المرسل قط) → التنبيه يُعاد بلا زر
  «مراسلة» (T2/B4) — 65 من 68 تنبيه وصلت بزر «قروب» فقط.

الحل:
  عميل البوت الحي (MTProto بنفس توكن البوت — AlertBotClient) يُرسل أولاً
  بنفس النص والزرين؛ MTProto يخزّن keyboardButtonUrl كما هي بلا فحص
  «هل رأى البوت المرسل». النقر يحل هوية المرسل لدى من يشترك معه بمجموعة
  (المالك وكل أعضاء المجموعات المرصودة).
  فشل MTProto (عميل غير حي/رفض/استثناء) → السلّم الحالي كما هو حرفياً:
  Bot API → إعادة بلا زر المرسل (T2) → حسابات المستخدمين.

كل تفاعلات الشبكة مُزيفة — لا نداءات حقيقية إطلاقاً.
"""

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import alert_bot as ab
from alert_bot import AlertBot, _emit_alert_log, _has_tg_scheme_button

import message_context as mc
from config import CFG
from contact_target import get_contact_metrics_snapshot

SENDER_ID = 6079171409
TARGET = int(CFG.TARGET_GROUP_ID)


@pytest.fixture(autouse=True)
def _clean_tg_memory():
    mc._TG_USER_BLOCKED.clear()
    yield
    mc._TG_USER_BLOCKED.clear()


def _data(**kw) -> Dict[str, Any]:
    base = {
        "chat_id": -100111222333, "message_id": 4242, "sender_id": SENDER_ID,
        "sender_username": None, "sender_first_name": "هناء",
        "sender_last_name": "العنزي",
        "sender_access_hash": 7234567890123, "chat_access_hash": 4242,
        "chat_username": None, "chat_title": "مجموعة الطلاب",
        "text": "عندي مشروع حلو ومن يبي يدخل خاص",
        "account_name": "Account 1", "owner_account": "Account 1",
        "sender_type": "user", "sender_phone": None, "sender_usernames": None,
        "msg_date_ts": 0.0, "receive_lag_ms": 120.0,
    }
    base.update(kw)
    return base


class _FakeAlertBot(AlertBot):
    """AlertBot مع _post مزيّف — نفس نمط test_alert_bot_v10_8."""

    def __init__(self, responses=None, **kw):
        super().__init__(token="123456:TEST-TOKEN", chat_id=TARGET, **kw)
        self._responses = list(responses or [])
        self.calls: List[Dict[str, Any]] = []

    async def _post(self, method, payload):
        self.calls.append({"method": method, "payload": payload})
        if self._responses:
            status, body = self._responses.pop(0)
        else:
            status, body = 200, {"ok": True, "result": {"message_id": 777}}
        if status == 200 and body.get("ok") and method == "sendMessage":
            from contact_target import SENDER_LABEL as _SL, utf16_len as _u16
            result = body.setdefault("result", {})
            result.setdefault("entities", [
                {"type": "text_link", "offset": _u16(_SL), "length": 8,
                 "url": "https://t.me/test"}
            ])
        return status, body


class _FakeLiveClient:
    """عميل MTProto مزيّف — حي ويقبل الأزرار ويحفظ ما وصل."""

    def __init__(self, ok: bool = True):
        self.ok = ok
        self.sent: List[Dict[str, Any]] = []

    @property
    def is_alive(self) -> bool:
        return True

    async def send_buttons(self, text_html, buttons, target=None,
                           formatting_entities=None, heal_pack=None, **kw):
        self.sent.append({
            "text": text_html, "buttons": buttons,
            "entities": formatting_entities, "heal_pack": heal_pack,
        })
        return self.ok


def _buttons_of(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    kb = (payload.get("reply_markup") or {}).get("inline_keyboard") or []
    return kb[0] if kb else []


def _metric(name: str) -> int:
    return int(get_contact_metrics_snapshot().get(name, 0))


# ═════════ المسار الجديد: MTProto أولاً — الزران معاً ═════════

class TestMTProtoFirstBothButtons:
    @pytest.mark.asyncio
    async def test_no_username_alert_both_buttons_mtproto_first(self):
        """مرسل بلا username + عميل حي → التنبيه يسلّم MTProto بنفس الزرين
        (tg://user + جروب) — Bot API لا يُستدعى إطلاقاً (لا رفض مهدور)."""
        bot = _FakeAlertBot()
        client = _FakeLiveClient(ok=True)
        bot.set_client(client)
        m0, t0 = _metric("mtproto_first_delivered"), _metric("tier_T6")
        ok, method, reason = await bot.send(
            _data(chat_username="g1group"),
            msg_link="https://t.me/g1group/9",
            group_link="https://t.me/g1group",
        )
        assert ok is True and method == "mention_button" and reason == ""
        # صفر نداء Bot API — لا محاولة مهدورة ولا تلويث الذاكرة السلبية
        assert bot.calls == []
        assert bot.last_tier == "T6"
        # الزران معاً في اللوحة المسلَّمة (v16.5.0: جروب → الرسالة داخل القروب)
        assert len(client.sent) == 1
        row = client.sent[0]["buttons"][0]
        assert row == [
            # v17.2: [ عرض الرسالة ] [ مراسلة ] — مرشّح المعرّف عبر MTProto أولاً
            {"text": "عرض الرسالة", "url": "https://t.me/g1group/9"},
            {"text": "مراسلة", "url": f"tg://user?id={SENDER_ID}"},
        ]
        # كيانات جاهزة (الاسم قابل للنقر) + حزمة الإصلاح الذاتي
        assert client.sent[0]["entities"], "كيانات الاسم مطلوبة"
        assert client.sent[0]["heal_pack"] is not None
        # العدادات
        assert _metric("mtproto_first_delivered") == m0 + 1
        assert _metric("tier_T6") == t0 + 1

    @pytest.mark.asyncio
    async def test_blocked_memory_sender_still_gets_both_buttons(self):
        """مرسل في الذاكرة السلبية (رفض سابق) — MTProto أولاً يعيد زر
        «مراسلة» إليه بدل بدء التنبيه بلا زر (preheal القديم فقط للBot API)."""
        mc.mark_tg_user_blocked(SENDER_ID)
        assert mc.is_tg_user_blocked(SENDER_ID) is True
        bot = _FakeAlertBot()
        bot.set_client(_FakeLiveClient(ok=True))
        ok, method, _ = await bot.send(
            _data(chat_username="g1group"),
            msg_link="https://t.me/g1group/9", group_link="https://t.me/g1group",
        )
        assert ok is True and method == "mention_button"
        assert bot.calls == []  # لا إرسال مهدور بلا زر
        assert bot.last_tier == "T6"
        row = bot._client.sent[0]["buttons"][0]
        # v17.1: الذاكرة السلبية تسقط مرشّح tg://user?id في مسار Bot API حصراً —
        # MTProto-first الحي يسلّم الزر فعلاً (المرشّح الأول tg://user?id)
        assert {"text": "مراسلة", "url": f"tg://user?id={SENDER_ID}"} in row  # v17.2

    @pytest.mark.asyncio
    async def test_username_sender_untouched_bot_api_first(self):
        """مرسل بـ username → زر t.me يقبله Bot API — المسار الحالي كما هو
        (T1) والعميل الحي لا يُستخدم."""
        bot = _FakeAlertBot()
        client = _FakeLiveClient(ok=True)
        bot.set_client(client)
        ok, method, reason = await bot.send(
            _data(sender_username="user1", chat_username="g1group"),
            msg_link="https://t.me/g1group/9", group_link="https://t.me/g1group",
        )
        assert ok is True and method == "username" and reason == ""
        assert len(bot.calls) == 1  # Bot API أول مسار
        assert client.sent == []    # MTProto لم يُستدعَ
        assert bot.last_tier == "T1"

    @pytest.mark.asyncio
    async def test_channel_sender_no_tg_button_bot_api_path(self):
        """مرسل قناة — بلا زر مراسلة أصلاً (spec #18) → لا مسار MTProto،
        السلّم الحالي كما هو."""
        bot = _FakeAlertBot()
        client = _FakeLiveClient(ok=True)
        bot.set_client(client)
        ok, method, _ = await bot.send(
            _data(sender_type="channel", chat_username="g1group"),
            msg_link="https://t.me/g1group/9", group_link="https://t.me/g1group",
        )
        assert ok is True
        assert client.sent == []
        assert len(bot.calls) == 1


# ═════════ فشل MTProto → السلّم الحالي كما هو حرفياً ═════════

class TestMTProtoFailureUnchangedLadder:
    @pytest.mark.asyncio
    async def test_client_reject_falls_back_to_bot_api_advances(self):
        """فشل العميل الحي → Bot API يرفض tg://user?id → يتقدّم السلّم فوراً
        للمرشّح التالي (tg://openmessage) — التنبيه يُسلَّم ولا يُحذف الزر."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (200, {"ok": True}),
        ])
        bot.set_client(_FakeLiveClient(ok=False))
        ok, method, reason = await bot.send(
            _data(chat_username="g1group"),
            msg_link="https://t.me/g1group/9", group_link="https://t.me/g1group",
        )
        assert ok is True and method == "mention_button" and reason == ""
        assert len(bot.calls) == 2
        assert bot.last_tier == "T1"
        first_kb = _buttons_of(bot.calls[0]["payload"])
        assert {"text": "مراسلة", "url": f"tg://user?id={SENDER_ID}"} in first_kb  # v17.2
        second_kb = _buttons_of(bot.calls[1]["payload"])
        # المرشّح التالي tg://openmessage + زر «عرض الرسالة» يبقى
        assert {"text": "مراسلة",
                "url": f"tg://openmessage?user_id={SENDER_ID}"} in second_kb  # v17.2
        assert {"text": "عرض الرسالة", "url": "https://t.me/g1group/9"} in second_kb

    @pytest.mark.asyncio
    async def test_no_client_ladder_advances_candidate(self):
        """بلا عميل حي إطلاقاً → Bot API يرفض tg://user?id فيتقدّم السلّم
        للمرشّح التالي (tg://openmessage) — التنبيه يُسلَّم بالزرين (T1)."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (200, {"ok": True}),
        ])
        ok, method, _ = await bot.send(
            _data(chat_username="g1group"),
            msg_link="https://t.me/g1group/9", group_link="https://t.me/g1group",
        )
        assert ok is True and method == "mention_button"
        assert len(bot.calls) == 2 and bot.last_tier == "T1"

    @pytest.mark.asyncio
    async def test_client_exception_does_not_break_send(self):
        """استثناء من العميل الحي → بلع صادق → Bot API يسلم (لا تضيع رسالة)."""
        class _Boom:
            is_alive = True

            async def send_buttons(self, *a, **kw):
                raise RuntimeError("boom")

        bot = _FakeAlertBot()  # يستنفد الردود ثم 200 ok
        bot.set_client(_Boom())
        ok, method, reason = await bot.send(_data())
        assert ok is True and method == "mention_button"
        assert len(bot.calls) == 1


# ═════════ وحدات: الكاشف + سجل [ALERT] ═════════

class TestUnits:
    def test_has_tg_scheme_button_detection(self):
        assert _has_tg_scheme_button(
            {"buttons": [[{"text": "x", "url": "tg://user?id=1"}]]}) is True
        assert _has_tg_scheme_button(
            {"buttons": [[{"text": "x", "url": "tg://openmessage?user_id=1"}]]}) is True
        assert _has_tg_scheme_button(
            {"buttons": [[{"text": "x", "url": "https://t.me/u"}]]}) is False
        assert _has_tg_scheme_button({"buttons": []}) is False
        assert _has_tg_scheme_button({}) is False
        assert _has_tg_scheme_button(None) is False
        assert _has_tg_scheme_button({"buttons": [["garbage"]]}) is False

    def test_emit_alert_log_t6_label(self):
        built = {
            "buttons": [[{"text": "مراسلة", "url": f"tg://user?id={SENDER_ID}"}]],
            "msg_link": "https://t.me/c/111/1",
            "contact_target": None,
            "display": "",
            "group_link": "https://t.me/c/111",
        }
        line = _emit_alert_log(
            built, "mention_button", via_client=True, mtproto_first=True)
        assert "tier=T6" in line
        assert "contact=user_id" in line  # v17.1: زر tg://user?id صنف صادق خاص
        assert "buttons=1/2" in line

    def test_emit_alert_log_t5_unchanged_when_not_mtproto_first(self):
        built = {
            "buttons": [[{"text": "@u", "url": "https://t.me/u"}]],
            "msg_link": "",
            "contact_target": None,
            "display": "",
            "group_link": "",
        }
        line = _emit_alert_log(built, "username", via_client=True)
        assert "tier=T5" in line  # السلّم الاحتياطي القديم كما هو
