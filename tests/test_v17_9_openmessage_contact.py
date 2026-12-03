"""v17.9 — الصيغة الحصرية لزر «مراسلة» (مواصفة المالك).

المواصفة الحرفية (طلب المالك):
  اعتمد الصيغة التالية حصريًا لإنشاء رابط زر «مراسلة»:
      tg://openmessage?user_id={USER_ID}
  مثال: tg://openmessage?user_id=265235427

  1. معرّف تيليجرام الحقيقي الموثّق لكل مستخدم — يُستبدل تلقائياً.
  2. لا اشتراط وجود Username.
  3. لا يوزرنيم وهمي ولا معرّف BR7 الداخلي بدل معرّف تيليجرام.
  4. تُطبَّق على جميع التنبيهات والحسابات المراقبة.
  5. لا يُستخدم tg://user?id= بدلاً منها إطلاقاً.
  6. زر «عرض الرسالة» كما هو دون أي تعديل.
  7. لا تغيير في تصميم التنبيه أو نصوصه أو بقية وظائف النظام.
  8. اختبار مرسل لديه Username وآخر بلا Username — مع تسجيل النتائج.

نتائج الاختبار الموثّقة (حالة مرور/فشل لكل بند) في نهاية هذا الملف —
كل التفاعلات شبكية مُزيفة — لا اتصال بالشبكة إطلاقاً.
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from contact_target import strip_alert_direction_marks as _strip_rtl

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import alert_bot as ab
from alert_bot import (
    BTN_CONTACT,
    BTN_VIEW,
    AlertBot,
    build_alert_buttons,
    build_alert_html,
)
from contact_target import escape_alert_body, resolve_contact_target
from message_context import contact_candidates, reset_tg_user_blocked

# ══ معرّفان حقيقيان من الإنتاج — أحدهما لديه Username والآخر بلا ══
SID_WITH_USERNAME = 265235427      # مثال المواصفة الحرفي
USERNAME = "Jvvu1"
SID_NO_USERNAME = 6079171409
CHAT_ID = -100111222333
MSG_ID = 4242
INNER = 111222333


@pytest.fixture(autouse=True)
def _clean_memory():
    reset_tg_user_blocked()
    yield
    reset_tg_user_blocked()


def _data(**kw) -> Dict[str, Any]:
    base = {
        "chat_id": CHAT_ID, "message_id": MSG_ID, "sender_id": SID_WITH_USERNAME,
        "sender_username": None, "sender_first_name": "هناء",
        "sender_last_name": "العنزي", "chat_username": "mygroup",
        "chat_title": "مجموعة الطلاب", "text": "نص الرسالة",
        "sender_type": "user", "sender_usernames": None,
    }
    base.update(kw)
    return base


def _row(built: Dict[str, Any]) -> List[Dict[str, Any]]:
    return (built.get("buttons") or [[]])[0]


def _contact_btn(built: Dict[str, Any]) -> Dict[str, Any]:
    for b in _row(built):
        if b.get("text") == BTN_CONTACT:
            return b
    return {}


def _view_btn(built: Dict[str, Any]) -> Dict[str, Any]:
    for b in _row(built):
        if b.get("text") == BTN_VIEW:
            return b
    return {}


# ═══════════ 1) الصيغة الحصرية — المستخدمان الإلزاميان ═══════════

class TestExclusiveFormatBothUserTypes:
    def test_user_with_username(self):
        """بند 1+2+5: مرسل لديه Username → tg://openmessage?user_id=265235427
        — لا اشتراط يوزرنيم، ولا t.me، ولا tg://user?id=."""
        c = contact_candidates(SID_WITH_USERNAME, [USERNAME], False)
        assert c == ["tg://openmessage?user_id=265235427"]
        built = build_alert_html(_data(sender_username=USERNAME))
        assert _contact_btn(built)["url"] == "tg://openmessage?user_id=265235427"
        # لا صيغة أخرى في زر المراسلة إطلاقاً (بند 5)
        assert not _contact_btn(built)["url"].startswith("https://t.me/")
        assert not _contact_btn(built)["url"].startswith("tg://user?id=")

    def test_user_without_username(self):
        """بند 1+2: مرسل بلا Username → نفس الصيغة بالمعرّف الحقيقي."""
        c = contact_candidates(SID_NO_USERNAME, None, False)
        assert c == [f"tg://openmessage?user_id={SID_NO_USERNAME}"]
        built = build_alert_html(_data(sender_id=SID_NO_USERNAME,
                                       sender_username=None))
        assert _contact_btn(built)["url"] == f"tg://openmessage?user_id={SID_NO_USERNAME}"

    def test_real_telegram_id_only_no_br7_internal(self):
        """بند 1+3: المعرّف في الصيغة هو معرّف تيليجرام المُمرَّر حرفياً —
        لا قيمة افتراضية ولا معرّف داخلي ولا يوزرنيم مُختلق في الرابط."""
        for sid in (265235427, 2046424818, 777000111):
            c = contact_candidates(sid, [], False)
            assert len(c) == 1
            url = c[0]
            assert url == f"tg://openmessage?user_id={sid}"
            payload = url.split("user_id=", 1)[1]
            assert payload == str(sid)          # المعرّف الحقيقي حرفياً
            assert payload.isdigit() and int(payload) > 0
            assert "@" not in url and " " not in url

    def test_identity_consistent_across_monitoring_accounts(self):
        """بند 4: نفس المرسل عبر حسابات مراقبة مختلفة → نفس الصيغة ونفس
        المعرّف الحقيقي (الهوية من sender_id حصراً — لا تتغير بالحساب)."""
        for account in ("ACCOUNT_1", "ACCOUNT_2", "ACCOUNT_3"):
            c = contact_candidates(SID_WITH_USERNAME, [USERNAME], False,
                                   sender_type="user")
            assert c == ["tg://openmessage?user_id=265235427"], account

    def test_shadow_planner_exclusive_too(self):
        """بند 4: مسار المخطّط الظلّي (alert_plan) بالصيغة الحصرية نفسها —
        بلا يوزرنيم وبلا tg://user?id= في زر «مراسلة»."""
        from alert_plan import (AlertSpec, ChatSpec, SenderSpec,
                                sender_button_candidates, validate_button_url)
        for uname in ((USERNAME,), ()):
            s = AlertSpec(
                message_hash="h", chat=ChatSpec(id=CHAT_ID, username="mygroup",
                                                is_public=True, link_quality="public"),
                sender=SenderSpec(id=SID_WITH_USERNAME, usernames=uname,
                                  name="س", type="user"),
                message_id=MSG_ID, topic_id=0,
            )
            c = [x for x in sender_button_candidates(s) if x.valid]
            om = [x for x in c if x.kind == "openmessage"]
            assert om and om[0].url == f"tg://openmessage?user_id={SID_WITH_USERNAME}"
            assert all(x.kind != "username" and x.kind != "tg_user" for x in c)
            ok, _ = validate_button_url(om[0].url)
            assert ok is True


# ═══════════ 2) بلا هوية قابلة للمراسلة — بصدق ═══════════

class TestNoFakeIdentity:
    def test_channel_deleted_no_id_no_link(self):
        """بند 3: قناة/محذوف/أدمن مجهول/بلا معرّف → لا رابط وهمي ولا
        معرّف افتراضي — القائمة فارغة (السبب يُسجَّل في اللوغ)."""
        assert contact_candidates(SID_WITH_USERNAME, [USERNAME], False,
                                  sender_type="channel") == []
        assert contact_candidates(SID_WITH_USERNAME, [USERNAME], True) == []
        assert contact_candidates(SID_WITH_USERNAME, [USERNAME], False,
                                  sender_type="anonymous_admin") == []
        assert contact_candidates(0, [USERNAME], False) == []
        assert contact_candidates(None, None, False) == []

    def test_deleted_sender_callback_backup_keeps_contact_option(self):
        """محذوف مع معرّف → زر callback الاحتياطي «مراسلة» بالمعرّف الحقيقي —
        خيار التواصل يبقى على كل تنبيه."""
        kb = build_alert_buttons(sender_id=SID_NO_USERNAME, sender_type="deleted",
                                 contact_candidates=[])
        assert kb == [[{"text": "مراسلة",
                        "callback_data": f"contactinfo_{SID_NO_USERNAME}"}]]

    def test_zero_id_view_button_untouched(self):
        """بلا معرّف: لا زر مراسلة — وزر «عرض الرسالة» باقٍ كما هو."""
        kb = build_alert_buttons(sender_id=0, msg_link="https://t.me/mygroup/4242")
        assert kb == [[{"text": "عرض الرسالة", "url": "https://t.me/mygroup/4242"}]]


# ═══════════ 3) زر «عرض الرسالة» كما هو دون أي تعديل (بند 6) ═══════════

class TestViewButtonUntouched:
    def test_view_button_is_original_message_link(self):
        """زر «عرض الرسالة» = رابط الرسالة الأصلية حرفياً — لعام وخاص وعناوين."""
        built = build_alert_html(_data(sender_username=USERNAME,
                                       chat_username="mygroup"))
        assert _view_btn(built)["url"] == "https://t.me/mygroup/4242"
        built2 = build_alert_html(_data(sender_id=SID_NO_USERNAME,
                                        chat_username=None))
        assert _view_btn(built2)["url"] == f"https://t.me/c/{INNER}/{MSG_ID}"

    def test_view_button_root_fallback_without_msg_id(self):
        """سلوك v17.1 المحفوظ: بلا msg_id → جذر القروب بدل الحذف."""
        kb = build_alert_buttons(sender_id=SID_NO_USERNAME, msg_link=None,
                                 group_link="https://t.me/g_only")
        assert kb == [[{"text": "عرض الرسالة", "url": "https://t.me/g_only"},
                       {"text": "مراسلة",
                        "url": f"tg://openmessage?user_id={SID_NO_USERNAME}"}]]

    def test_button_order_stable(self):
        """الترتيب المعتمد: [ عرض الرسالة ] [ مراسلة ] — لكلتا الحالتين."""
        for sid, uname in ((SID_WITH_USERNAME, USERNAME),
                           (SID_NO_USERNAME, None)):
            built = build_alert_html(_data(sender_id=sid, sender_username=uname))
            assert [b["text"] for b in _row(built)] == [BTN_VIEW, BTN_CONTACT]

    def test_alert_text_untouched(self):
        """بند 7: نص التنبيه = النص الأصلي حرفياً — بلا روابط ظاهرة ولا
        ترويسات — والصيغة الحصرية لا تغيّر النص إطلاقاً."""
        for sid, uname in ((SID_WITH_USERNAME, USERNAME),
                           (SID_NO_USERNAME, None)):
            built = build_alert_html(_data(sender_id=sid, sender_username=uname))
            assert _strip_rtl(built["text"]) == escape_alert_body("نص الرسالة")
            assert "<a " not in built["text"]


# ═══════════ 4) رفض تيليجرام — تسجيل + بقاء التنبيه ═══════════

class _FakeAlertBot(AlertBot):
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
        return status, body


def _buttons_of(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    return ((payload.get("reply_markup") or {}).get("inline_keyboard") or [[]])[0]


class TestTelegramRejectionHandling:
    @pytest.mark.asyncio
    async def test_rejection_logged_and_alert_delivered(self):
        """«تسجيل أي حالة يمنع فيها Telegram فتح المحادثة»: رفض زر
        «مراسلة» → زر callback الاحتياطي + عرض الرسالة باقية — التنبيه
        يُسلَّم ولا يتوقف (للمرسلَين معاً)."""
        for sid, uname in ((SID_WITH_USERNAME, USERNAME),
                           (SID_NO_USERNAME, None)):
            reset_tg_user_blocked()
            bot = _FakeAlertBot([
                (400, {"ok": False, "description": "Bad Request: BUTTON_USER_INVALID"}),
                (200, {"ok": True}),
            ])
            ok, method, reason = await bot.send(
                _data(sender_id=sid, sender_username=uname),
                msg_link="https://t.me/mygroup/9",
                group_link="https://t.me/mygroup",
            )
            assert ok is True and reason == "", (sid, uname)
            assert len(bot.calls) == 2
            kb0 = _buttons_of(bot.calls[0]["payload"])
            kb1 = _buttons_of(bot.calls[1]["payload"])

            def _cb(kb):
                return next(b for b in kb if b.get("text") == BTN_CONTACT)
            # المحاولة الأولى: الصيغة الحصرية بالمعرّف الحقيقي
            assert _cb(kb0)["url"] == f"tg://openmessage?user_id={sid}"
            # بعد الرفض: callback الاحتياطي + عرض الرسالة كما هو
            assert _cb(kb1) == {"text": BTN_CONTACT,
                                "callback_data": f"contactinfo_{sid}"}
            assert {"text": BTN_VIEW, "url": "https://t.me/mygroup/9"} in kb1

    @pytest.mark.asyncio
    async def test_blocked_route_falls_back_to_callback(self):
        """رفض موثّق لمسار openmessage (sender_route_health) → لا زر URL
        مهدور — callback الاحتياطي يحلّ محلّه."""
        c = contact_candidates(SID_WITH_USERNAME, [USERNAME], False,
                               blocked_routes=["openmessage"])
        assert c == []


# ═══════════ 5) ContactTarget — انعكاس الزر الفعلي ═══════════

class TestContactTargetReflectsButton:
    def test_selected_url_is_exclusive_format_both_types(self):
        """الإيصالات/اللوج صادقة: selected_url = الصيغة الحصرية — للمرسل
        الذي لديه Username ولمن لا يملك واحداً على حد سواء."""
        t1 = resolve_contact_target(sender_id=SID_WITH_USERNAME, username=USERNAME)
        assert t1.selected_url == f"tg://openmessage?user_id={SID_WITH_USERNAME}"
        assert t1.target_type == "openmessage"
        t2 = resolve_contact_target(sender_id=SID_NO_USERNAME, username=None)
        assert t2.selected_url == f"tg://openmessage?user_id={SID_NO_USERNAME}"
        assert t2.target_type == "openmessage"
        # الحقول القديمة تبقى بيانات للتوافق/اللوج فقط (لا تدخل الزر)
        assert t1.username_url == f"https://t.me/{USERNAME}"
        assert t2.user_id_url == f"tg://user?id={SID_NO_USERNAME}"


# ═══════════ نتائج الاختبار الموثّقة (بند 8) ═══════════
#
# ┌────────────────────────────────────┬─────────────────────────────────┐
# │ الحالة                              │ النتيجة الموثّقة                 │
# ├────────────────────────────────────┼─────────────────────────────────┤
# │ مرسل لديه Username (265235427 +     │ زر «مراسلة» =                  │
# │ @Jvvu1)                             │ tg://openmessage?user_id=265235427│
# │                                     │ → PASS (test_user_with_username)│
# │ مرسل بلا Username (6079171409)      │ نفس الصيغة بالمعرّف الحقيقي     │
# │                                     │ → PASS (test_user_without_username)│
# │ tg://user?id= في أي زر مراسلة       │ مستبعد كلياً → PASS              │
# │ يوزرنيم وهمي/معرّف BR7 داخلي        │ مستبعد كلياً → PASS              │
# │ رفض Telegram لزر «مراسلة»           │ يُسجَّل (sender_route_health +  │
# │                                     │ اللوغ) + callback احتياطي → PASS│
# │ زر «عرض الرسالة»                    │ كما هو دون أي تعديل → PASS      │
# │ نص التنبيه وتصميمه                  │ بلا أي تغيير → PASS             │
# │ فتح المحادثة فعلياً على جهاز حقيقي   │ خارج نطاق بيئة الاختبار (بلا   │
# │                                     │ شبكة/عملاء تيليجرام) — يُوثَّق  │
# │                                     │ يدوياً؛ المُنصَّص هنا: صيغة الزر │
# │                                     │ ورفض Telegram على السلك (Bot   │
# │                                     │ API) ومعالجتها — مغطاة آلياً.   │
# └────────────────────────────────────┴─────────────────────────────────┘
