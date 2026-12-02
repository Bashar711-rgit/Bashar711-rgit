"""مواصفة v17.0.0 — توحيد بناء روابط الأزرار في تنبيهات Telegram_BR7.

المواصفة (طلب المالك):
  الخطوة 1 — مصدر واحد للحقيقة: message_context.contact_candidates /
             message_context.build_group_urls — لا ملف آخر يبني رابطاً يدوياً.
  الخطوة 2 — زر «مراسلة» (v17.1 — تحديث المالك): username نشط صالح
             (^[A-Za-z][A-Za-z0-9_]{4,31}$ بعد إزالة @/المسافات؛ usernames
             النشطة لا username وحده) → t.me/{u}؛ sender_id>0 → tg://user?id={sid}
             (عبر مسار MTProto-first القائم — لا Bot API وحده)؛ ثم
             tg://openmessage?user_id={sid}؛ محذوف/مخفي/sid<=0 → [] — سلّم
             BUTTON_USER_* يتقدم بين المرشحين ثم يحذف زر المراسلة فقط ثم
             callback.
  الخطوة 3 — زر «جروب»/رابط الرسالة: عام → t.me/{u}/{mid} (fallback
             tg://resolve?domain={u}&post={mid})؛ خاص -100 → t.me/c/{inner}/{mid}
             (fallback tg://privatepost?channel={inner}&post={mid})؛ topics →
             topic قبل msg (General=1 لا يُضاف)؛ قروب قديم/بلا msg → (None, None).
             v17.1: زر «جروب» عند غياب msg_id يرجع لجذر القروب بدل الحذف،
             ويُحذف فقط إن لم يوجد أي رابط (group_link=root). الرابط لا يُبنى
             من عنوان القروب أبداً.
  الخطوة 4 — الإرسال الآمن: BUTTON_USER_*/BUTTON_URL_INVALID → إعادة فورية
             بالـ fallback؛ فشل → إرسال بلا أزرار معطوبة؛ لا استثناء يوقف
             التنبيه. الرابط في الزر = الرابط في سطر «رابط الرساله» بالنص.
             رد callback «مراسلة»: answer(alert=True) منبثق، وإن زاد عن
             ~200 حرف فرسالة خاصة لمن ضغط، وإن تعذر فنسخة مختصرة في القناة.
             اللوغ: contact=username|user_id|openmessage|callback|none و
             group_link=public|private|topic|root|fallback|none.

كل التفاعلات شبكية مُزيفة — لا اتصال بالشبكة إطلاقاً.
"""

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest
from contact_target import strip_alert_direction_marks as _strip_rtl  # v17.8 RTL compat

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import alert_bot as ab
import message_context as mc
from alert_bot import (
    AlertBot,
    build_alert_buttons,
    build_alert_html,
    build_group_link,
    build_message_link,
    _emit_alert_log,
)
from message_context import (
    build_contact_action,
    build_group_root_url,
    build_group_urls,
    contact_candidates,
    fallback_for_link,
    inject_topic,
    is_active_username,
    parse_tme_message_link,
    reset_tg_user_blocked,
)
from unified_alerts.card import is_safe_button_url, sanitize_alert_buttons

SID = 6079171409
INNER = 111222333


@pytest.fixture(autouse=True)
def _clean_tg_memory():
    reset_tg_user_blocked()
    yield
    reset_tg_user_blocked()


def _data(**kw) -> Dict[str, Any]:
    base = {
        "chat_id": -100111222333, "message_id": 4242, "sender_id": SID,
        "sender_username": None, "sender_first_name": "هناء",
        "sender_last_name": "العنزي", "chat_username": None,
        "chat_title": "مجموعة الطلاب", "text": "نص الرسالة",
        "sender_type": "user", "sender_usernames": None,
    }
    base.update(kw)
    return base


def _row(built: Dict[str, Any]) -> List[Dict[str, Any]]:
    return (built.get("buttons") or [[]])[0]


# ═══════════════════ الخطوة 2: مرشّحو زر «مراسلة» ═══════════════════

class TestContactCandidates:
    def test_username_only(self):
        # v17.1: السلّم username ← tg://user?id ← tg://openmessage
        assert contact_candidates(SID, ["Lara507"], False) == [
            "https://t.me/Lara507", f"tg://user?id={SID}",
            f"tg://openmessage?user_id={SID}"]

    def test_id_only(self):
        assert contact_candidates(SID, None, False) == [
            f"tg://user?id={SID}", f"tg://openmessage?user_id={SID}"]

    def test_both_username_wins_first(self):
        """أول عنصر يُستخدم — اليوزرنيم النشط الصالح يتقدم على المعرّف."""
        c = contact_candidates(SID, ["@Lara507"], False)
        assert c[0] == "https://t.me/Lara507"
        assert c[1] == f"tg://user?id={SID}"
        assert c[-1] == f"tg://openmessage?user_id={SID}"

    def test_invalid_username_skipped(self):
        """يوزرنيم غير صالح (فاسد الشكل) لا يُبنى منه رابط — المرشّح التالي."""
        c = contact_candidates(SID, ["bad name", "x", "99bad"], False)
        assert c == [f"tg://user?id={SID}",
                     f"tg://openmessage?user_id={SID}"]

    def test_multiple_usernames_in_order(self):
        """اعتمد usernames النشطة كاملة لا username وحده — بالترتيب."""
        c = contact_candidates(SID, ["second_u", "@first_u"], False)
        assert c == ["https://t.me/second_u", "https://t.me/first_u",
                     f"tg://user?id={SID}",
                     f"tg://openmessage?user_id={SID}"]

    def test_hidden_sender_no_candidates(self):
        """مرسل مخفي (هوية قناة) → لا رابط إطلاقاً (المواصفة 2-3)."""
        assert contact_candidates(SID, ["Lara507"], False, sender_type="channel") == []

    def test_deleted_no_candidates(self):
        assert contact_candidates(SID, ["Lara507"], True) == []
        assert contact_candidates(SID, None, True) == []

    def test_zero_sender_no_candidates(self):
        """v17.2 (الميزة الإلزامية): يوزرنيم صالح بلا معرف → رابط t.me
        (الحالة 1)؛ وبلا يوزرنيم صالح → [] (الحالة 3 — لا رابط وهمي)."""
        assert contact_candidates(0, ["Lara507"], False) == ["https://t.me/Lara507"]
        assert contact_candidates(0, None, False) == []

    def test_tg_user_id_is_official_candidate(self):
        """v17.1: tg://user?id مرشّح رسمي بعد اليوزرنيمات — يُسلّم عبر مسار
        MTProto-first القائم (لا Bot API وحده) قبل tg://openmessage."""
        c = contact_candidates(SID, None, False)
        assert f"tg://user?id={SID}" in c
        assert c.index(f"tg://user?id={SID}") < c.index(
            f"tg://openmessage?user_id={SID}")

    def test_username_shape_regex_spec(self):
        """Regex المواصفة: ^[A-Za-z][A-Za-z0-9_]{4,31}$ بعد إزالة @/المسافات."""
        assert is_active_username("@Good_User1") is True
        assert is_active_username("  Good_User1 ") is True
        assert is_active_username("u1") is False            # أقصر من 5
        assert is_active_username("1abcd") is False         # لا يبدأ بحرف
        assert is_active_username("a" * 33) is False        # أطول من 32
        assert is_active_username(None) is False
        # ثوابت الحالة (UNAVAILABLE) تُرشَّح قبل الفحص الشكلي — ليست يوزرنيم
        assert is_active_username("UNAVAILABLE") is False


# ═══════════════════ الخطوة 3: زر «جروب» ورابط الرسالة ═══════════════════

class TestBuildGroupUrls:
    def test_public_group(self):
        primary, fb = build_group_urls({"chat_username": "mygroup"}, None,
                                       {"message_id": 4242})
        assert primary == "https://t.me/mygroup/4242"
        assert fb == "tg://resolve?domain=mygroup&post=4242"

    def test_private_group(self):
        primary, fb = build_group_urls({}, -100111222333, {"message_id": 4242})
        assert primary == f"https://t.me/c/{INNER}/4242"
        assert fb == f"tg://privatepost?channel={INNER}&post=4242"

    def test_topic_added_before_msg(self):
        primary, fb = build_group_urls({"chat_username": "mygroup", "topic_id": 7},
                                       None, {"message_id": 4242})
        assert primary == "https://t.me/mygroup/7/4242"
        assert fb == "tg://resolve?domain=mygroup&post=4242&topic=7"

    def test_private_topic(self):
        primary, fb = build_group_urls({"topic_id": 9}, -100111222333,
                                       {"message_id": 4242})
        assert primary == f"https://t.me/c/{INNER}/9/4242"
        assert fb == f"tg://privatepost?channel={INNER}&post=4242&topic=9"

    def test_general_topic_not_added(self):
        """الموضوع العام General (1) لا يحتاج topic فلا يُضاف."""
        primary, fb = build_group_urls({"chat_username": "mygroup", "topic_id": 1},
                                       None, {"message_id": 4242})
        assert primary == "https://t.me/mygroup/4242"
        assert fb == "tg://resolve?domain=mygroup&post=4242"

    def test_old_regular_group_no_link(self):
        """قروب عادي قديم (بدون -100) وبلا يوزرنيم → (None, None) — الزر يُحذف."""
        assert build_group_urls({}, -444333, {"message_id": 4242}) == (None, None)

    def test_msg_id_zero_invalid(self):
        """v17.6 (تحديث المالك): بلا msg_id صالح مع وجود رابط للقروب
        → جذر القروب بدل الحذف (group_link=root — التحديث المالك v17.1
        مكتمل المصدر عبر build_group_urls نفسها)؛ الحذف فقط إن لم يوجد
        أي رابط إطلاقاً (قروب قديم بلا -100 وبلا يوزرنيم)."""
        # عام: يوزرنيم صالح + بلا msg_id → جذر عام
        assert build_group_urls({"chat_username": "mygroup"}, None,
                                {"message_id": 0}) == ("https://t.me/mygroup", None)
        # خاص -100 بلا يوزرنيم وبلا msg_id → جذر خاص
        assert build_group_urls({}, -100111222333, {"message_id": None}) == (
            "https://t.me/c/111222333", None)
        # قروب قديم (بلا -100 وبلا يوزرنيم) → لا رابط إطلاقاً
        assert build_group_urls({}, -5551234, {"message_id": 0}) == (None, None)

    def test_invalid_username_falls_to_private(self):
        """يوزرنيم فاسد الشكل ≠ قروب عام — يسقط للمسار الخاص."""
        assert build_group_urls({"chat_username": "bad name"}, -100111222333,
                                {"message_id": 4242})[0] == f"https://t.me/c/{INNER}/4242"

    def test_never_from_title(self):
        """عنوان القروب لا يُبنى منه رابط أبداً — username/ids حصراً."""
        primary, _ = build_group_urls({"chat_title": "مجموعة الطلاب"},
                                      -100111222333, {"message_id": 4242})
        assert primary == f"https://t.me/c/{INNER}/4242"
        assert "الطلاب" not in (primary or "")

    def test_context_sentinels_not_usernames(self):
        """ثوابت الحالة (UNAVAILABLE) ليست يوزرنيم — قاعدة الدقة."""
        primary, _ = build_group_urls({"chat_username": "UNAVAILABLE",
                                       "topic_id": "UNAVAILABLE"},
                                      -100111222333, {"message_id": 4242})
        assert primary == f"https://t.me/c/{INNER}/4242"

    def test_parse_and_fallback_roundtrip(self):
        p = parse_tme_message_link("https://t.me/mygroup/7/4242")
        assert p == {"kind": "public", "username": "mygroup", "topic": 7, "mid": 4242}
        assert fallback_for_link("https://t.me/mygroup/7/4242") == \
            "tg://resolve?domain=mygroup&post=4242&topic=7"
        assert fallback_for_link(f"https://t.me/c/{INNER}/9/4242") == \
            f"tg://privatepost?channel={INNER}&post=4242&topic=9"
        assert fallback_for_link("https://t.me/c/-123/4242") is None
        assert inject_topic("https://t.me/mygroup/4242", 1) == "https://t.me/mygroup/4242"

    def test_group_root_url(self):
        assert build_group_root_url({"chat_username": "mygroup"}, None) == "https://t.me/mygroup"
        assert build_group_root_url({}, -100111222333) == f"https://t.me/c/{INNER}"
        assert build_group_root_url({}, -444333) is None


# ═══════════════════ الخطوة 2+3: بناء الأزرار المركزي ═══════════════════

class TestBuildAlertButtonsV17:
    def test_user_id_button_first_candidate_without_username(self):
        """v17.1: بلا username — مرشّح tg://user?id يصير الزر (يُسلّم عبر
        مسار MTProto-first؛ رفض Bot API يتقدّم للمرشّح التالي)."""
        kb = build_alert_buttons(sender_id=SID)
        assert kb == [[{"text": "مراسلة", "url": f"tg://user?id={SID}"}]]

    def test_username_button_first_candidate(self):
        kb = build_alert_buttons(sender_id=SID, sender_username="Lara507",
                                 msg_link="https://t.me/mygroup/4242")
        # v17.2: [ عرض الرسالة ] [ مراسلة ] — تسمية «مراسلة» ثابتة
        assert kb == [[{"text": "عرض الرسالة", "url": "https://t.me/mygroup/4242"},
                       {"text": "مراسلة", "url": "https://t.me/Lara507"}]]

    def test_invalid_username_falls_to_user_id_candidate(self):
        """v17.1: يوزرنيم فاسد → المرشّح التالي tg://user?id."""
        kb = build_alert_buttons(sender_id=SID, sender_username="bad name")
        assert kb[0][0] == {"text": "مراسلة",
                            "url": f"tg://user?id={SID}"}

    def test_candidate_index_advances(self):
        """سلّم إعادة الإرسال: المرشّح التالي عند رفض الزر (المواصفة 4)."""
        kb = build_alert_buttons(
            sender_id=SID, sender_username="Lara507",
            contact_candidates=["https://t.me/Lara507",
                                f"tg://openmessage?user_id={SID}"],
            contact_candidate_index=1)
        assert kb[0][0]["url"] == f"tg://openmessage?user_id={SID}"
        # التسمية الصادقة: المرشّح المتقدم ليس اليوزرنيم → لا @username مختلق
        assert kb[0][0]["text"] == "مراسلة"

    def test_deleted_gets_callback_backup_button(self):
        """حساب محذوف: لا رابط — زر callback الاحتياطي «مراسلة» (الخطوة 4)."""
        kb = build_alert_buttons(sender_id=SID, sender_type="deleted",
                                 contact_candidates=[])
        assert kb == [[{"text": "مراسلة", "callback_data": f"contactinfo_{SID}"}]]

    def test_hidden_channel_no_button_at_all(self):
        """مرسل مخفي (هوية قناة): الزر يُحذف كلياً — لا رابط ولا callback
        (مواصفة 2-3: معرّفه ليس معرّف مستخدم قابل للمراسلة)."""
        kb = build_alert_buttons(sender_id=SID, sender_type="channel",
                                 contact_candidates=[])
        assert kb == []

    def test_zero_sender_no_contact_button(self):
        kb = build_alert_buttons(sender_id=0, msg_link="https://t.me/mygroup/4242")
        assert kb == [[{"text": "عرض الرسالة", "url": "https://t.me/mygroup/4242"}]]

    def test_group_button_root_without_msg_link(self):
        """v17.1 (تحديث المالك): غياب msg_id → الزر يرجع لجذر القروب بدل
        الحذف (group_link=root)؛ ويُحذف فقط إن لم يوجد أي رابط إطلاقاً."""
        kb = build_alert_buttons(sender_id=SID, msg_link=None,
                                 group_link="https://t.me/g_only")
        assert kb == [[{"text": "عرض الرسالة", "url": "https://t.me/g_only"},
                       {"text": "مراسلة", "url": f"tg://user?id={SID}"}]]

    def test_group_button_deleted_only_without_any_link(self):
        """لا msg_link ولا جذر → لا زر جروب — الحذف الأخير فقط."""
        kb = build_alert_buttons(sender_id=SID, msg_link=None, group_link=None,
                                 contact_candidates=[f"tg://user?id={SID}"])
        assert kb == [[{"text": "مراسلة", "url": f"tg://user?id={SID}"}]]

    def test_button_link_equals_text_link(self):
        """الخطوة 4 (v17.4): رابط زر «عرض الرسالة» في الخلفية (msg_link)
        والزر هو الوجهة — لا سطر رابط ظاهر في النص."""
        built = build_alert_html(_data(chat_username="mygroup", topic_id=7))
        group_btn = next(b for b in _row(built) if _strip_rtl(b["text"]) == "عرض الرسالة")
        assert group_btn["url"] == "https://t.me/mygroup/7/4242"
        assert built["msg_link"] == group_btn["url"]  # الرابط في الخلفية = الزر
        assert "رابط الرساله :" not in built["text"]  # ولا يظهر نصاً

    def test_name_anchor_and_button_share_tg_user_id(self):
        """v17.4: بلا مرساة اسم في النص — زر «مراسلة» مرشّح tg://user?id
        في اللوحة (مسار MTProto-first يسلّمه) من نفس بيانات المرسل."""
        built = build_alert_html(_data())
        assert "<a " not in built["text"]
        # v17.2: تسمية «مراسلة» ثابتة — لا تعتمد على اسم المرسل الظاهر
        assert {"text": "مراسلة", "url": f"tg://user?id={SID}"} in _row(built)

    def test_wrappers_delegate_to_single_source(self):
        """الخطوة 1: أغلفة alert_bot تمر من message_context حصراً."""
        assert build_message_link({"chat_id": -100111222333, "message_id": 4242}) \
            == f"https://t.me/c/{INNER}/4242"
        assert build_message_link({"chat_username": "mygroup", "message_id": 4242}) \
            == "https://t.me/mygroup/4242"
        assert build_message_link({"chat_username": "mygroup", "message_id": 4242,
                                   "topic_id": 7}) == "https://t.me/mygroup/7/4242"
        assert build_message_link({"chat_username": "mygroup", "message_id": 4242,
                                   "topic_id": 1}) == "https://t.me/mygroup/4242"
        assert build_message_link({"chat_id": -444333, "message_id": 4242}) is None
        assert build_group_link({"chat_id": -100111222333}) == f"https://t.me/c/{INNER}"


# ═══════════════════ بوابة السلك: الأشكال الجديدة وcallback ═══════════════════

class TestWireGateV17:
    def test_fallback_schemes_accepted(self):
        assert is_safe_button_url("tg://resolve?domain=mygroup&post=4242") is True
        assert is_safe_button_url(
            "tg://resolve?domain=mygroup&post=4242&topic=7") is True
        assert is_safe_button_url(
            f"tg://privatepost?channel={INNER}&post=4242") is True

    def test_fallback_schemes_rejected(self):
        assert is_safe_button_url("tg://resolve?domain=bad name&post=4242") is False
        assert is_safe_button_url("tg://resolve?domain=g1&post=4242") is False  # قصير
        assert is_safe_button_url("tg://privatepost?channel=-5&post=4242") is False
        assert is_safe_button_url("tg://resolve?domain=mygroup&post=0") is False
        assert is_safe_button_url("tg://resolve?domain=mygroup&hack=1&post=4") is False
        assert is_safe_button_url("tg://unknown?x=1") is False

    def test_callback_button_passes_gate(self):
        clean, dropped = sanitize_alert_buttons(
            [[{"text": "مراسلة", "callback_data": "contactinfo_6079171409"}]])
        assert dropped == 0
        assert clean == [[{"text": "مراسلة", "callback_data": "contactinfo_6079171409"}]]

    def test_callback_button_bounds(self):
        long_cb = "contactinfo_" + "x" * 80
        clean, dropped = sanitize_alert_buttons([[{"text": "مراسلة", "callback_data": long_cb}]])
        assert dropped == 1 and clean == []
        clean, dropped = sanitize_alert_buttons([[{"text": "مراسلة", "callback_data": ""}]])
        assert dropped == 1 and clean == []

    def test_broken_url_still_dropped(self):
        clean, dropped = sanitize_alert_buttons(
            [[{"text": "x", "url": "https://t.me/bad name/9"}]])
        assert dropped == 1 and clean == []


# ═══════════════════ الخطوة 4: الإرسال الآمن (سلّم إعادة الإرسال) ═══════════════════

class _FakeAlertBot(AlertBot):
    """AlertBot مع _post مزيّف — نفس نمط اختبارات alert_bot القائمة."""

    def __init__(self, responses=None, **kw):
        super().__init__(token="123456:TEST-TOKEN", chat_id=-100999, **kw)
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
                 "url": "https://t.me/test"}])
        return status, body


def _buttons_of(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    return ((payload.get("reply_markup") or {}).get("inline_keyboard") or [[]])[0]


class TestSafeSendLadderV17:
    @pytest.mark.asyncio
    async def test_button_user_invalid_advances_candidates_in_order(self):
        """v17.1 سلّم BUTTON_USER_*: يتقدم بين المرشحين بالترتيب
        username ← tg://user?id ← tg://openmessage — ولا تضيع الرسالة."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (200, {"ok": True}),
        ])
        ok, method, _ = await bot.send(_data(sender_username="Lara507",
                                             chat_username="mygroup"),
                                       msg_link="https://t.me/mygroup/9",
                                       group_link="https://t.me/mygroup")
        assert ok is True and method == "username"
        assert len(bot.calls) == 3
        kb0 = _buttons_of(bot.calls[0]["payload"])
        kb1 = _buttons_of(bot.calls[1]["payload"])
        kb2 = _buttons_of(bot.calls[2]["payload"])
        # v17.2: زر «مراسلة» يُعرف بنصه الثابت (الترتيب [عرض الرسالة][مراسلة])
        _cb = lambda kb: next(b for b in kb if b.get("text") == "مراسلة")
        assert _cb(kb0)["url"] == "https://t.me/Lara507"              # المرشّح الأول
        assert _cb(kb1)["url"] == f"tg://user?id={SID}"               # المرشّح الثاني
        assert _cb(kb2)["url"] == f"tg://openmessage?user_id={SID}"   # المرشّح الثالث
        # v17.2: تسمية «مراسلة» ثابتة لا تعتمد على اسم المرسل الظاهر
        assert _cb(kb1)["text"] == "مراسلة"
        assert {"text": "عرض الرسالة", "url": "https://t.me/mygroup/9"} in kb2

    @pytest.mark.asyncio
    async def test_exhausted_candidates_fall_to_callback_button(self):
        """v17.1: نُفدت المرشّحات كلها → يُحذف زر المراسلة (URL) فقط ويحلّ
        مكانه زر callback الاحتياطي «مراسلة» — زر «جروب» يبقى والرسالة تصل."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (200, {"ok": True}),
        ], max_retries=5)  # 3 رفض + نجاح callback — داخل حد المحاولات
        ok, method, _ = await bot.send(_data(sender_username="Lara507",
                                             chat_username="mygroup"),
                                       msg_link="https://t.me/mygroup/9",
                                       group_link="https://t.me/mygroup")
        assert ok is True and method == "text_only"
        assert len(bot.calls) == 4
        kb3 = _buttons_of(bot.calls[3]["payload"])
        assert {"text": "مراسلة",
                "callback_data": f"contactinfo_{SID}"} in kb3       # callback بدل الحذف
        assert {"text": "عرض الرسالة", "url": "https://t.me/mygroup/9"} in kb3
        assert all(b.get("url") != f"tg://user?id={SID}" for b in kb3)

    @pytest.mark.asyncio
    async def test_button_url_invalid_uses_fallback_then_no_buttons(self):
        """BUTTON_URL_INVALID → إعادة فورية بالـ fallback (tg://resolve)؛
        فشل → إرسال التنبيه بدون الأزرار المعطوبة (النص بروابطه)."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}),
            (400, {"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}),
            (200, {"ok": True}),
        ])
        ok, method, _ = await bot.send(
            _data(sender_username="Lara507", chat_username="mygroup"),
            msg_link="https://t.me/mygroup/9", group_link="https://t.me/mygroup")
        assert ok is True and method == "text_only"
        assert len(bot.calls) == 3
        kb0 = _buttons_of(bot.calls[0]["payload"])
        kb1 = _buttons_of(bot.calls[1]["payload"])
        # المحاولة الثانية: نفس وجهة الرسالة بمخطط tg:// البديل
        assert {"text": "عرض الرسالة", "url": "tg://resolve?domain=mygroup&post=9"} in kb1
        assert kb0 != kb1
        # المحاولة الثالثة: بلا أزرار معطوبة — v17.4: النص الأصلي حرفياً
        kb2 = _buttons_of(bot.calls[2]["payload"])
        assert kb2 == []
        assert _strip_rtl(bot.calls[2]["payload"]["text"]) == "نص الرسالة"

    @pytest.mark.asyncio
    async def test_url_invalid_fallback_success_on_first_retry(self):
        """الـ fallback ينجح من أول إعادة — التنبيه يُسلَّم بالزرين."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}),
            (200, {"ok": True}),
        ])
        ok, method, _ = await bot.send(
            _data(sender_username="Lara507", chat_username="mygroup"),
            msg_link="https://t.me/mygroup/9", group_link="https://t.me/mygroup")
        assert ok is True and method == "username"
        assert len(bot.calls) == 2
        kb1 = _buttons_of(bot.calls[1]["payload"])
        assert {"text": "عرض الرسالة", "url": "tg://resolve?domain=mygroup&post=9"} in kb1

    @pytest.mark.asyncio
    async def test_no_exception_stops_alert(self):
        """لا استثناء يوقف التنبيه — كل الرفوض تُعالج بسلامة داخل السلّم."""
        bot = _FakeAlertBot([
            (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
            (400, {"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}),
            (400, {"ok": False, "description": "Bad Request: BUTTON_URL_INVALID"}),
            (200, {"ok": True}),
        ], max_retries=5)
        ok, method, _ = await bot.send(_data(chat_username="mygroup"),
                                       msg_link="https://t.me/mygroup/9",
                                       group_link="https://t.me/mygroup")
        assert ok is True  # وصل نصاً بلا أزرار معطوبة — لا استثناء


# ═══════════════════ الخطوة 4: اللوغ الموحد ═══════════════════

class TestAlertLogV17:
    def test_log_contact_username_and_group_public(self):
        built = {"buttons": [[{"text": "@u", "url": "https://t.me/u_group"},
                              {"text": "جروب", "url": "https://t.me/u_group/5"}]],
                 "msg_link": "https://t.me/u_group/5", "contact_target": None,
                 "display": ""}
        line = _emit_alert_log(built, "username")
        assert "contact=username" in line
        assert "group_link=public" in line

    def test_log_contact_openmessage_and_group_private(self):
        built = {"buttons": [[{"text": "سارة", "url": f"tg://openmessage?user_id={SID}"},
                              {"text": "جروب", "url": "https://t.me/c/123/9"}]],
                 "msg_link": "https://t.me/c/123/9", "contact_target": None,
                 "display": ""}
        line = _emit_alert_log(built, "mention_button")
        assert "contact=openmessage" in line
        assert "group_link=private" in line

    def test_log_contact_callback(self):
        built = {"buttons": [[{"text": "مراسلة", "callback_data": "contactinfo_7"},
                              {"text": "جروب", "url": "https://t.me/c/123/9"}]],
                 "msg_link": "https://t.me/c/123/9", "contact_target": None,
                 "display": ""}
        line = _emit_alert_log(built, "text_only")
        assert "contact=callback" in line

    def test_log_group_topic(self):
        built = {"buttons": [[{"text": "@u", "url": "https://t.me/u_group"},
                              {"text": "جروب", "url": "https://t.me/u_group/7/9"}]],
                 "msg_link": "https://t.me/u_group/7/9", "contact_target": None,
                 "display": ""}
        line = _emit_alert_log(built, "username")
        assert "group_link=topic" in line

    def test_log_group_fallback(self):
        built = {"buttons": [[{"text": "جروب", "url": "tg://privatepost?channel=123&post=9"}]],
                 "msg_link": "https://t.me/c/123/9", "contact_target": None,
                 "display": ""}
        line = _emit_alert_log(built, "text_only")
        assert "group_link=fallback" in line

    def test_log_none_states(self):
        built = {"buttons": [], "msg_link": "", "contact_target": None,
                 "display": ""}
        line = _emit_alert_log(built, "text_only")
        assert "contact=none" in line and "group_link=none" in line


# ═══════════════════ زر callback الاحتياطي — استجابة البوت ═══════════════════

class _FakeEvent:
    """حدث CallbackQuery مزيّف — البطاقة المرفقة بالزر + أدوات الرد."""

    def __init__(self, card_text: str, payload: bytes, chat_id: int,
                 private_fail: bool = False):
        self._card = card_text
        self.data = payload
        self.chat_id = chat_id
        self.sender_id = 888001                       # من ضغط الزر
        self.answered: List[Any] = []
        self.responded: List[Dict[str, Any]] = []
        self.privates: List[Dict[str, Any]] = []
        self.private_fail = private_fail
        self.message = type("M", (), {"raw_text": card_text})()
        self.client = self

    async def send_message(self, peer: Any, text: str, parse_mode: Any = None):
        if self.private_fail:
            raise RuntimeError("private send refused")
        self.privates.append({"peer": peer, "text": text,
                              "parse_mode": parse_mode})

    async def answer(self, text: Any = None, alert: bool = False):
        self.answered.append((text, alert))

    async def respond(self, text: str, parse_mode: Any = None):
        self.responded.append({"text": text, "parse_mode": parse_mode})


class TestContactInfoCallback:
    def _client(self):
        from alert_ui import AlertBotClient
        return AlertBotClient(api_id=1, api_hash="h", token="1:t",
                              db=None, target_chat_id=-100999)

    @pytest.mark.asyncio
    async def test_replies_with_alert_popup_when_short(self):
        """v17.1: النص ≤ ~200 حرف → نافذة منبثقة answer(alert=True) بالمعلومات
        المتاحة — بلا رسالة قناة."""
        card = ("👤 @Lara507\nالمرسل : ID 6079171409\nنص الرساله :\n"
                "نص\nرابط الرساله : https://t.me/c/123/9")
        ev = _FakeEvent(card, b"contactinfo_6079171409", -100999)
        await self._client()._handle_contactinfo_callback(ev)
        assert ev.responded == []
        assert ev.privates == []
        assert len(ev.answered) == 1
        text, alert = ev.answered[0]
        assert alert is True  # منبثق
        assert "اليوزرنيم: @Lara507" in text
        assert "المعرف: ID 6079171409" in text
        assert "رابط الرسالة: https://t.me/c/123/9" in text

    @pytest.mark.asyncio
    async def test_long_info_goes_private_to_clicker(self):
        """v17.1: النص > ~200 حرف → رسالة خاصة لمن ضغط (parse_mode=None)."""
        long_link = "https://t.me/c/123/9_" + "x" * 180
        card = ("👤 @Lara507\nالمرسل : ID 6079171409\nنص الرساله :\n"
                f"نص\nرابط الرساله : {long_link}")
        ev = _FakeEvent(card, b"contactinfo_6079171409", -100999)
        await self._client()._handle_contactinfo_callback(ev)
        assert ev.responded == []
        assert len(ev.privates) == 1
        out = ev.privates[0]
        assert out["peer"] == 888001
        assert out["parse_mode"] is None
        assert "اليوزرنيم: @Lara507" in out["text"]
        assert long_link in out["text"]

    @pytest.mark.asyncio
    async def test_private_fail_short_copy_in_channel(self):
        """v17.1: تعذر الخاص → نسخة مختصرة في القناة."""
        long_link = "https://t.me/c/123/9_" + "x" * 180
        card = ("👤 @Lara507\nالمرسل : ID 6079171409\nنص الرساله :\n"
                f"نص\nرابط الرساله : {long_link}")
        ev = _FakeEvent(card, b"contactinfo_6079171409", -100999,
                        private_fail=True)
        await self._client()._handle_contactinfo_callback(ev)
        assert ev.privates == []
        assert len(ev.responded) == 1
        out = ev.responded[0]
        assert out["parse_mode"] is None
        assert out["text"].startswith("معلومات المرسل: ")
        assert len(out["text"]) < 200  # نسخة مختصرة

    @pytest.mark.asyncio
    async def test_unexpected_chat_denied(self):
        ev = _FakeEvent("👤 x", b"contactinfo_7", -100888)  # محادثة أخرى
        await self._client()._handle_contactinfo_callback(ev)
        assert ev.responded == []
        assert ev.answered and ev.answered[0][1] is True  # رفض عام

    @pytest.mark.asyncio
    async def test_no_info_popup_fail_safe(self):
        # حمولة بلا معرّف + بطاقة فارغة → لا شيء متاح — منبثق فشل-آمن صادق
        ev = _FakeEvent("", b"contactinfo_", -100999)
        await self._client()._handle_contactinfo_callback(ev)
        assert ev.responded == [] and ev.privates == []
        assert len(ev.answered) == 1
        text, alert = ev.answered[0]
        assert alert is True
        assert "(لا توجد معلومات متاحة)" in text
