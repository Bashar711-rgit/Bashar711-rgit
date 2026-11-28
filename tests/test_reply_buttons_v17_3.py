"""اختبارات المرحلة 3 — هاندلرات الردود الإدارية (reply_buttons v17.3.0).

يغطي: تحليل الـcallback (حد 64B)، توسيع بوابة السلك callback_data، بناء
القائمة والصفحات، استعادة الأزرار الأصلية، والمسارات الحية كاملة
(مشرف/عضو عادي/دبل-بريس/فشل إرسال) عبر أحداث Telethon مُحاكاة.
"""

import asyncio
from typing import Any, Dict, List, Optional

import pytest

from reply_buttons import (
    BTN_REPLY,
    DENIED_TEXT,
    PAGE_SIZE,
    ReplyMenuHandler,
    build_open_callback,
    parse_reply_callback,
)
from alert_ui import AlertBotClient
from unified_alerts.card import sanitize_alert_buttons


def markup_texts(markup: Any) -> list:
    """فك TL ReplyInlineMarkup إلى بنية القواميس (اختبار ما وصل فعلاً)."""
    out = []
    for row in getattr(markup, "rows", []):
        row_out = []
        for b in getattr(row, "buttons", []):
            typ = getattr(b, "type", None)
            if typ is not None:
                data = getattr(typ, "data", None)
                url = getattr(typ, "url", None)
            else:
                data = getattr(b, "data", None)
                url = getattr(b, "url", None)
            if isinstance(data, (bytes, bytearray)):
                data = bytes(data).decode("utf-8", "ignore")
            entry = {"text": getattr(b, "text", "")}
            if data is not None:
                entry["callback_data"] = data
            if url is not None:
                entry["url"] = url
            row_out.append(entry)
        out.append(row_out)
    return out


# ═══════════════════ أدوات المحاكاة ═══════════════════

MH = "0123456789abcdef0123456789abcdef"
TARGET = -1002707889921
ADMIN_ID = 8131176720
MEMBER_ID = 111222333


class FakeDB:
    """قاعدة بيانات محاكاة — نفس عقد دوال الردود (فشل-آمن)."""

    def __init__(self, templates: Optional[List[Dict[str, Any]]] = None) -> None:
        self.templates = templates if templates is not None else [
            {"id": i, "text": f"الرد الجاهز رقم {i} — نص للتأكيد", "category": "",
             "is_active": True, "sort_order": i}
            for i in range(1, 13)
        ]
        self.contexts: Dict[str, Dict[str, Any]] = {}
        self.actions: List[Dict[str, Any]] = []
        self._next_action_id = 1

    async def get_alert_reply_context(self, mh):
        return self.contexts.get(mh)

    async def get_active_reply_templates(self):
        return [t for t in self.templates if t.get("is_active")]

    async def get_reply_template(self, tid):
        for t in self.templates:
            if t["id"] == tid:
                return t
        return None

    async def create_reply_action(self, alert_id, admin_user_id, admin_name=None,
                                  template_id=None, status="pending", failure_reason=None):
        aid = self._next_action_id
        self._next_action_id += 1
        self.actions.append({
            "id": aid, "alert_id": alert_id, "admin_user_id": admin_user_id,
            "admin_name": admin_name, "template_id": template_id,
            "status": status, "failure_reason": failure_reason,
        })
        return aid

    async def finish_reply_action(self, action_id, status, failure_reason=None):
        for a in self.actions:
            if a["id"] == action_id:
                a["status"] = status
                a["failure_reason"] = failure_reason
                return True
        return False

    async def has_recent_pending_reply(self, alert_id):
        return any(a["alert_id"] == alert_id and a["status"] == "pending"
                   for a in self.actions)

    async def get_alert_owner_by_hash(self, mh):
        return "account-1" if mh == MH else None

    async def get_sender_contact(self, uid):
        return {"access_hash": 42}


class FakeAdminGateClient:
    def __init__(self, admins: set) -> None:
        self.admins = admins

    async def get_permissions(self, target_chat_id, user_id):
        class P:
            def __init__(self, kind):
                self.kind = kind

        class Perms:
            def __init__(self, part):
                self.participant = part

        if user_id in self.admins:
            # اسم النوع كافٍ للفحص المزدوج — لا حاجة لبناء TL حقيقي هنا
            part = P("ChannelParticipantAdmin")
            part.__class__.__name__ = "ChannelParticipantAdmin"
            return Perms(part)
        return Perms(P("ChannelParticipant"))


class FakeSender:
    def __init__(self, first_name: str = "مشرف") -> None:
        self.first_name = first_name


class FakeEvent:
    """حدث CallbackQuery مُحاكى — يجيب ويعدّل فعلياً."""

    def __init__(self, data: bytes, sender_id: Optional[int],
                 chat_id: int = TARGET, button_message_buttons: Optional[list] = None) -> None:
        self.data = data
        self.sender_id = sender_id
        self.chat_id = chat_id
        self.sender = FakeSender() if sender_id else None
        self.answered: List[tuple] = []
        self.edits: List[Any] = []
        self._current_buttons = button_message_buttons or []

    async def answer(self, text, alert=True):
        self.answered.append((str(text), bool(alert)))

    async def edit(self, buttons=None, **kwargs):
        self.edits.append(buttons)
        self._current_buttons = buttons


class FakeSendClient:
    """عميل إرسال محاكى — سلوك قابل للتوجيه لكل حالة المواصفة."""

    def __init__(self, behavior: str = "ok") -> None:
        self.behavior = behavior
        self.sent: List[tuple] = []

    async def send_message(self, entity, text):
        from telethon.errors import FloodWaitError, UserPrivacyRestrictedError

        self.sent.append((entity, text))
        if self.behavior == "ok":
            return object()
        if self.behavior == "privacy":
            raise UserPrivacyRestrictedError(request=None)
        if self.behavior == "flood_short":
            e = FloodWaitError(request=None)
            e.seconds = 3
            raise e
        if self.behavior == "flood_long":
            e = FloodWaitError(request=None)
            e.seconds = 45
            raise e
        if self.behavior == "no_entity":
            raise ValueError("Could not find the input entity")
        raise RuntimeError("boom")


def make_handler(db: FakeDB, admin_gate_client: Optional[FakeAdminGateClient] = None,
                 send_client: Optional[FakeSendClient] = None,
                 resolver_calls: Optional[List] = None) -> ReplyMenuHandler:
    h = ReplyMenuHandler(db=db, target_chat_id=TARGET)
    if admin_gate_client is not None:
        h.set_admin_client_getter(lambda: admin_gate_client)
    else:
        h.set_admin_client_getter(lambda: None)

    def resolver(account_name: Optional[str]):
        if resolver_calls is not None:
            resolver_calls.append(account_name)
        return send_client

    h.set_client_resolver(resolver)
    # بوابة المحادثة الحقيقية (نفس الفاحص المستخدم في الإنتاج عبر alert_ui)
    h.set_same_chat_checker(AlertBotClient._same_chat)
    return h


def seed_context(db: FakeDB):
    db.contexts[MH] = {
        "alert_id": 2753, "message_hash": MH, "target_message_id": 191554,
        "source_chat_id": -1001111222233, "source_message_id": 777,
        "sender_id": 555666777, "sender_username": "targetuser",
    }


# ═══════════════════ 1) تحليل الـcallback ═══════════════════

def test_parse_open_cancel_back():
    for prefix in ("rdy", "rdb", "rdc"):
        parsed = parse_reply_callback(f"{prefix}:{MH}".encode())
        assert parsed == (prefix, MH, None), parsed


def test_parse_page_and_pick():
    assert parse_reply_callback(f"rdp:{MH}:2".encode()) == ("rdp", MH, 2)
    assert parse_reply_callback(f"rdt:{MH}:7".encode()) == ("rdt", MH, 7)


def test_parse_rejects_garbage():
    assert parse_reply_callback(b"copy_abc") is None          # نمط الهاندلر الآخر
    assert parse_reply_callback(b"rdy:") is None              # بلا hash
    assert parse_reply_callback(b"rdp:x:1") is None           # hash غير hex
    assert parse_reply_callback(b"rdy:0123456789ABCDEF") is None  # صيغة علوية مختلقة
    assert parse_reply_callback(b"rdy:short") is None         # أقصر من 16
    assert parse_reply_callback(b"rdt:" + MH.encode()) is None  # بلا template_id
    assert parse_reply_callback(b"zzz:" + MH.encode()) is None  # بادئة غريبة
    assert parse_reply_callback(b"rdy:" + MH.encode() + b":1:2") is None  # أجزاء زائدة
    assert parse_reply_callback(None) is None
    assert parse_reply_callback(b"x" * 65) is None            # فوق حد 64B


def test_build_open_callback_and_byte_limits():
    cb = build_open_callback(MH)
    assert cb == f"rdy:{MH}"
    assert len(cb.encode()) <= 64
    # كل الأنماط مع hash وtemplate_id ضمن الحد الصارم
    for s in (f"rdy:{MH}", f"rdp:{MH}:9", f"rdt:{MH}:999999", f"rdb:{MH}", f"rdc:{MH}"):
        assert len(s.encode()) <= 64


# ═══════════════════ 2) بوابة السلك (callback_data) ═══════════════════

def test_wire_gate_passes_callback_button():
    kb = [[{"text": "@user", "url": "https://t.me/user"},
           {"text": "جروب", "url": "https://t.me/c/123"},
           {"text": BTN_REPLY, "callback_data": f"rdy:{MH}"}]]
    clean, dropped = sanitize_alert_buttons(kb)
    assert dropped == 0 and clean is not None
    texts = [b["text"] for b in clean[0]]
    assert texts == ["@user", "جروب", BTN_REPLY]
    assert clean[0][2]["callback_data"] == f"rdy:{MH}"
    # URL buttons تبقى بصيغتها كما هي حرفياً
    assert clean[0][0] == {"text": "@user", "url": "https://t.me/user"}
    assert clean[0][1] == {"text": "جروب", "url": "https://t.me/c/123"}


def test_wire_gate_rejects_bad_callback():
    # بيانات فوق 64B → حذف صادق
    kb = [[{"text": "رد", "callback_data": "x" * 65}]]
    clean, dropped = sanitize_alert_buttons(kb)
    assert dropped == 1 and clean == []
    # نص فارغ → حذف
    clean, dropped = sanitize_alert_buttons([[{"text": "", "callback_data": f"rdy:{MH}"}]])
    assert dropped == 1 and clean == []
    # تكرار (نص، cb) → حذف
    dup = [[{"text": "رد", "callback_data": f"rdy:{MH}"},
            {"text": "رد", "callback_data": f"rdy:{MH}"}]]
    clean, dropped = sanitize_alert_buttons(dup)
    assert dropped == 1 and len(clean[0]) == 1
    # bytes callback تُفك وتُمرر
    clean, dropped = sanitize_alert_buttons(
        [[{"text": "رد", "callback_data": f"rdy:{MH}".encode()}]])
    assert dropped == 0 and clean[0][0]["callback_data"] == f"rdy:{MH}"


def test_wire_gate_url_behavior_unchanged():
    # زر URL مشوه يُحذف كما كان (سلوك v16.3.0 بايت-ببايت)
    clean, dropped = sanitize_alert_buttons(
        [[{"text": "bad", "url": "javascript:alert(1)"}]])
    assert dropped == 1 and clean == []
    # None كما هي
    assert sanitize_alert_buttons(None) == (None, 0)


# ═══════════════════ 3) بناء القائمة واستعادة الأزرار ═══════════════════

def test_render_menu_pages_and_labels():
    h = ReplyMenuHandler(db=FakeDB())
    templates = [{"id": i, "text": f"نص الرد {i}" * 5, "is_active": True} for i in range(1, 14)]
    rows, page, pages = h._render_menu(MH, templates, 0)
    assert pages == 3 and page == 0
    tpl_btns = [b for r in rows for b in r if b["callback_data"].startswith("rdt:")]
    assert len(tpl_btns) == PAGE_SIZE
    # كل التسميات مقصوصة للسقف وتنتهي بـ…
    for b in tpl_btns:
        assert len(b["text"]) <= 29 and b["callback_data"].startswith(f"rdt:{MH}:")
    # صف التنقل + رجوع/إلغاء
    nav = [b for r in rows for b in r if b["callback_data"].startswith("rdp:")]
    assert len(nav) == 1 and nav[0]["text"].startswith("التالي")
    bottom = [b for r in rows for b in r if b["callback_data"].startswith(("rdb:", "rdc:"))]
    assert len(bottom) == 2


def test_render_menu_last_page_nav():
    h = ReplyMenuHandler(db=FakeDB())
    templates = [{"id": i, "text": f"رد {i}", "is_active": True} for i in range(1, 13)]
    rows, page, pages = h._render_menu(MH, templates, 1)  # آخر صفحة (12/6=2)
    assert pages == 2 and page == 1
    nav = [b for r in rows for b in r if b["callback_data"].startswith("rdp:")]
    assert len(nav) == 1 and "0" in nav[0]["callback_data"]  # السابق فقط


def test_original_alert_rows_rebuild():
    h = ReplyMenuHandler(db=FakeDB())
    ctx = {"sender_id": 555666777, "sender_username": "targetuser",
           "source_chat_id": -1001111222233, "source_message_id": 777}
    rows = h._original_alert_rows(ctx, MH)
    assert len(rows) == 1
    texts = [b["text"] for b in rows[0]]
    assert texts == ["@targetuser", "جروب", BTN_REPLY]  # الترتيب الصريح
    assert rows[0][0]["url"] == "https://t.me/targetuser"
    assert rows[0][1]["url"] == "https://t.me/c/1111222233/777"
    assert rows[0][2]["callback_data"] == f"rdy:{MH}"

    # بلا username → مراسلة tg://user
    ctx2 = {"sender_id": 42, "sender_username": None,
            "source_chat_id": -1001111222233, "source_message_id": 0}
    rows2 = h._original_alert_rows(ctx2, MH)
    assert rows2[0][0] == {"text": "مراسلة", "url": "tg://user?id=42"}


# ═══════════════════ 4) المسارات الحية (أحداث محاكاة) ═══════════════════

async def test_open_menu_denied_for_regular_member():
    """العضو العادي: منبثقة «هذا خاص بالمشرفين» — لا قائمة ولا محتوى."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, admin_gate_client=FakeAdminGateClient({ADMIN_ID}))
    ev = FakeEvent(f"rdy:{MH}".encode(), sender_id=MEMBER_ID)
    await h.handle_callback(ev)
    assert ev.answered and ev.answered[0][0] == DENIED_TEXT and ev.answered[0][1] is True
    assert ev.edits == []  # لا قائمة تُعرض ولا محتوى يتسرب
    denied = [a for a in db.actions if a["status"] == "denied"]
    assert len(denied) == 1 and denied[0]["admin_user_id"] == MEMBER_ID


async def test_open_menu_admin_sees_templates():
    """المشرف: قائمة كاملة بست عبارات + تأكيد."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, admin_gate_client=FakeAdminGateClient({ADMIN_ID}))
    ev = FakeEvent(f"rdy:{MH}".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert len(ev.edits) == 1
    rows = markup_texts(ev.edits[0])
    tpl_btns = [b for r in rows for b in r if b["callback_data"].startswith("rdt:")]
    assert len(tpl_btns) == PAGE_SIZE


async def test_open_menu_no_context_answer_only():
    db = FakeDB()
    h = make_handler(db, admin_gate_client=FakeAdminGateClient({ADMIN_ID}))
    ev = FakeEvent(f"rdy:{MH}".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert ev.edits == []
    assert ev.answered and "السياق غير متوفر" in ev.answered[0][0]


async def test_open_menu_denied_when_no_admin_client():
    """لا عميل للفحص الحي → رفض آمن (بلا قائمة)."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, admin_gate_client=None)  # getter يعيد None
    ev = FakeEvent(f"rdy:{MH}".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert ev.answered[0][0] == DENIED_TEXT and ev.edits == []


async def test_unexpected_chat_denied_no_content():
    """ضغطة من محادثة غير القناة المستهدفة → رفض بلا أي محتوى (F-26)."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, admin_gate_client=FakeAdminGateClient({ADMIN_ID}))
    ev = FakeEvent(f"rdy:{MH}".encode(), sender_id=ADMIN_ID, chat_id=-100999)
    await h.handle_callback(ev)
    assert ev.answered[0][0] == "غير متاح هنا"
    assert ev.edits == []
    assert db.actions == []  # لا سجلات — الرفض من البوابة الأولى


async def test_pick_sends_to_sender_private_only():
    """المسار السعيد: العبارة تصل sender_id في الخاص حصراً + sent + تأكيد."""
    db = FakeDB()
    seed_context(db)
    send = FakeSendClient("ok")
    calls: List = []
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), send, calls)
    ev = FakeEvent(f"rdt:{MH}:3".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    # الإرسال إلى sender_id الحقيقي — ليس المجموعة ولا قناة التنبيهات
    assert len(send.sent) == 1
    entity, text = send.sent[0]
    assert entity == 555666777 and text.startswith("الرد الجاهز رقم 3")
    # resolver استُدعي بـowner_account أولاً
    assert calls and calls[0] == "account-1"
    # سجل sent بعد نجاح فعلي + تأكيد منبثق فقط بعد الإرسال
    sent_actions = [a for a in db.actions if a["status"] == "sent"]
    assert len(sent_actions) == 1 and sent_actions[0]["template_id"] == 3
    assert ev.answered and "تم إرسال الرد" in ev.answered[-1][0]


async def test_pick_denied_for_member():
    db = FakeDB()
    seed_context(db)
    send = FakeSendClient("ok")
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), send)
    ev = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=MEMBER_ID)
    await h.handle_callback(ev)
    assert send.sent == []                     # لا إرسال إطلاقاً
    assert ev.answered[0][0] == DENIED_TEXT
    assert any(a["status"] == "denied" for a in db.actions)


async def test_pick_no_entity_uses_access_hash_fallback():
    """مرسل غير محلول في الجلسة → InputUser بـaccess_hash من sender_contacts."""
    db = FakeDB()
    seed_context(db)
    send = FakeSendClient("no_entity")  # أول محاولة: ValueError ثم نجاح عبر InputUser
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), send)
    ev = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    # يحتاج fallback ثانياً — عدّل السلوك: أول استدعاء ValueError، الثاني InputUser نجاح
    state = {"n": 0}

    async def send_message(entity, text):
        state["n"] += 1
        if state["n"] == 1:
            raise ValueError("Could not find the input entity")
        send.sent.append((entity, text))
        return object()

    send.send_message = send_message
    await h.handle_callback(ev)
    assert state["n"] == 2
    assert len(send.sent) == 1
    from telethon.tl.types import InputUser
    entity, _ = send.sent[0]
    assert isinstance(entity, InputUser) and entity.user_id == 555666777


async def test_pick_privacy_restricted_fails_honestly():
    """مستخدم لا يمكن مراسلته → فشل واضح بالسبب (لا ادعاء نجاح)."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), FakeSendClient("privacy"))
    ev = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    failed = [a for a in db.actions if a["status"] == "failed"]
    assert len(failed) == 1 and "privacy" in (failed[0]["failure_reason"] or "")
    assert ev.answered and "فشل الإرسال" in ev.answered[-1][0]


async def test_pick_floodwait_short_waits_and_retries_once():
    """FloodWait <10s → انتظار فعلي ثم محاولة إضافية واحدة → نجاح."""
    db = FakeDB()
    seed_context(db)
    send = FakeSendClient("flood_short")
    attempts = {"n": 0}

    async def send_message(entity, text):
        attempts["n"] += 1
        if attempts["n"] == 1:
            from telethon.errors import FloodWaitError
            e = FloodWaitError(request=None)
            e.seconds = 3
            raise e
        send.sent.append((entity, text))
        return object()

    send.send_message = send_message
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), send)
    ev = FakeEvent(f"rdt:{MH}:2".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert attempts["n"] == 2  # انتظار فعلي ثم محاولة واحدة إضافية
    sent = [a for a in db.actions if a["status"] == "sent"]
    assert len(sent) == 1


async def test_pick_floodwait_long_fails_with_reason():
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), FakeSendClient("flood_long"))
    ev = FakeEvent(f"rdt:{MH}:2".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    failed = [a for a in db.actions if a["status"] == "failed"]
    assert len(failed) == 1 and "floodwait_45" in failed[0]["failure_reason"]


async def test_pick_no_send_client():
    db = FakeDB()
    seed_context(db)
    h = ReplyMenuHandler(db=db, target_chat_id=TARGET)
    h.set_admin_client_getter(lambda: FakeAdminGateClient({ADMIN_ID}))
    h.set_client_resolver(lambda name: None)  # لا حساب متاح
    ev = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    failed = [a for a in db.actions if a["status"] == "failed"]
    assert len(failed) == 1 and failed[0]["failure_reason"] == "no_send_client"


async def test_double_press_one_send_only():
    """الضغط المزدوج المتزامن → إرسال واحد فقط + duplicate مسجل."""
    db = FakeDB()
    seed_context(db)
    send = FakeSendClient("ok")
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), send)

    # نخلي الإرسال بطيئاً قليلاً لتزامن الضغطتين
    orig = send.send_message

    async def slow_send(entity, text):
        await asyncio.sleep(0.15)
        return await orig(entity, text)

    send.send_message = slow_send

    ev1 = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    ev2 = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    await asyncio.gather(h.handle_callback(ev1), h.handle_callback(ev2))
    assert len(send.sent) == 1  # إرسال واحد فقط
    statuses = sorted(a["status"] for a in db.actions)
    assert statuses.count("sent") == 1 and statuses.count("duplicate") == 1


async def test_second_reply_after_lock_release():
    """انتهاء القفل → سماح برد جديد على التنبيه نفسه (بعد finish)."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), FakeSendClient("ok"))
    ev1 = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev1)
    # القفل انتهى وfinish نفذ → الرد الثاني يُسمح به
    ev2 = FakeEvent(f"rdt:{MH}:2".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev2)
    sent = [a for a in db.actions if a["status"] == "sent"]
    assert len(sent) == 2


async def test_pick_inactive_template_rejected():
    db = FakeDB()
    seed_context(db)
    db.templates[0]["is_active"] = False
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), FakeSendClient("ok"))
    ev = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert ev.edits == [] and ev.answered[0][0] == "العبارة غير متاحة"
    assert all(a["status"] != "sent" for a in db.actions)


async def test_cancel_restores_original_buttons():
    """إلغاء → استعادة أزرار التنبيه الأصلية [مراسلة][جروب][رد]."""
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}))
    ev = FakeEvent(f"rdc:{MH}".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert len(ev.edits) == 1
    row = markup_texts(ev.edits[0])[0]
    assert [b["text"] for b in row] == ["@targetuser", "جروب", BTN_REPLY]


async def test_unknown_template_id_no_action():
    db = FakeDB()
    seed_context(db)
    h = make_handler(db, FakeAdminGateClient({ADMIN_ID}), FakeSendClient("ok"))
    ev = FakeEvent(f"rdt:{MH}:99999".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert ev.answered[0][0] == "العبارة غير متاحة"
    assert db.actions == []


async def test_owner_fallback_when_owner_client_dead():
    """owner_account غير حي → أي حساب حي (الوجهة sender_id نفسها)."""
    db = FakeDB()
    seed_context(db)
    send = FakeSendClient("ok")
    calls: List = []

    def resolver(name):
        calls.append(name)
        return send if name is None else None  # owner غير متاح → fallback

    h = ReplyMenuHandler(db=db, target_chat_id=TARGET)
    h.set_admin_client_getter(lambda: FakeAdminGateClient({ADMIN_ID}))
    h.set_client_resolver(resolver)
    ev = FakeEvent(f"rdt:{MH}:1".encode(), sender_id=ADMIN_ID)
    await h.handle_callback(ev)
    assert calls[0] == "account-1" and calls[1] is None
    assert len(send.sent) == 1
