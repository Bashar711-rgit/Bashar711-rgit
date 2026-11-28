"""اختبارات المرحلة 4 — زر «رد» في alert_bot.py (المسار الكامل).

يغطي: الترتيب الصريح [مراسلة][القروب][رد]، الإرفاق المشروط بحفظ السياق
(فشل الحفظ = زران فقط)، بقاء الزر عبر إعادة البناء (رفض tg://user /
sanitize)، بقاءه في مسار T5 (built["buttons"])، منع التكرار، وحد 64B —
مع التأكد أن بناء التنبيه الحقيقي (build_alert_html) لم يتغير سلوكه.
"""

import pytest

from alert_bot import (
    _append_reply_button,
    build_alert_buttons,
    build_alert_html,
    AlertBot,
)
from unified_alerts.card import sanitize_alert_buttons
from reply_buttons import build_open_callback

MH = "0123456789abcdef0123456789abcdef"


def _alert_data(**overrides):
    data = {
        "sender_id": 555666777,
        "sender_username": "targetuser",
        "sender_first_name": "ترسل",
        "text": "أريد بحث عن موضوع معين للجامعة",
        "message_id": 777,
        "chat_id": -1001111222233,
        "chat_username": "sourcegroup",
        "sender_type": "user",
    }
    data.update(overrides)
    return data


# ═══════════════════ 1) _append_reply_button ═══════════════════

def test_append_button_order_two_url_buttons():
    """الترتيب الصريح: [مراسلة][القروب][رد]."""
    kb = build_alert_buttons(
        sender_id=555666777, sender_username="targetuser",
        msg_link="https://t.me/sourcegroup/777",
        group_link="https://t.me/sourcegroup",
    )
    cb = build_open_callback(MH)
    out = _append_reply_button(kb, cb)
    assert len(out) == 1
    texts = [b["text"] for b in out[0]]
    assert texts == ["@targetuser", "جروب", "رد"]
    assert out[0][2] == {"text": "رد", "callback_data": cb}
    # الزران الأصليان بصيغتهما الحرفية
    assert out[0][0]["url"] == "https://t.me/targetuser"
    assert out[0][1]["url"] == "https://t.me/sourcegroup"


def test_append_no_cb_data_unchanged():
    """بلا cb_data → اللوحة كما هي (لا زر يتيم)."""
    kb = build_alert_buttons(sender_id=1, sender_username="u")
    out = _append_reply_button(kb, None)
    assert out == kb
    assert all(b["text"] != "رد" for row in out for b in row)


def test_append_over_64b_rejected():
    """cb_data فوق حد تيليجرام → لا زر (حماية صادقة)."""
    kb = [[{"text": "مراسلة", "url": "https://t.me/u"}]]
    out = _append_reply_button(kb, "rdy:" + "a" * 61)  # 65 بايت
    assert len(out[0]) == 1  # الزر لم يُضف
    # حد 64 بالضبط = صالح
    out64 = _append_reply_button(kb, "rdy:" + "a" * 60)  # 64 بايت بالضبط
    assert len(out64[0]) == 2


def test_append_idempotent_no_duplicate():
    """إعادة البناء لا تضاعف الزر (منع التكرار)."""
    cb = build_open_callback(MH)
    kb = [[{"text": "مراسلة", "url": "https://t.me/u"}]]
    once = _append_reply_button(kb, cb)
    twice = _append_reply_button(once, cb)
    assert once == twice
    assert len(twice[0]) == 2


def test_append_to_empty_kb_still_adds():
    """لوحة فارغة (بلا روابط أصلاً) — زر الرد يُضاف وحيداً؟ المواصفة:
    الترتيب [مراسلة][القروب][رد] — بلا زرين أصليين يظل الرد متاحاً."""
    out = _append_reply_button([], build_open_callback(MH))
    assert out and out[0][0]["text"] == "رد"


# ═══════════════════ 2) البوابة تتحقق من الزر الثالث ═══════════════════

def test_wire_gate_accepts_full_row():
    """الصف الكامل الثلاثي يمر البوابة كما هو — لا حذوف."""
    cb = build_open_callback(MH)
    kb = build_alert_buttons(
        sender_id=1, sender_username="u",
        msg_link="https://t.me/g/1", group_link="https://t.me/g",
    )
    kb = _append_reply_button(kb, cb)
    clean, dropped = sanitize_alert_buttons(kb)
    assert dropped == 0
    assert [b["text"] for b in clean[0]] == ["@u", "جروب", "رد"]


# ═══════════════════ 3) _build_payload مع/بلا _reply_cb ═══════════════════

def _make_bot():
    return AlertBot(token="123:TEST", chat_id=-1002707889921)


def test_payload_includes_reply_button_when_flag_set():
    """data._alert_reply_cb → الحمولة تحمل الأزرار الثلاثة."""
    bot = _make_bot()
    data = _alert_data(_alert_reply_cb=build_open_callback(MH))
    built = build_alert_html(data)
    built["_reply_cb"] = data["_alert_reply_cb"]
    payload = bot._build_payload(built)
    kb = payload["reply_markup"]["inline_keyboard"]
    texts = [b["text"] for b in kb[0]]
    assert texts == ["@targetuser", "جروب", "رد"]


def test_payload_without_flag_is_exactly_two_buttons():
    """بلا سياق محفوظ → الحمولة كما كانت حرفياً (زران)."""
    bot = _make_bot()
    data = _alert_data()  # بلا _alert_reply_cb
    built = build_alert_html(data)
    payload = bot._build_payload(built)
    kb = payload["reply_markup"]["inline_keyboard"]
    texts = [b["text"] for b in kb[0]]
    assert texts == ["@targetuser", "جروب"]
    assert all("callback_data" not in b for row in kb for b in row)


def test_payload_rebuild_after_sender_drop_keeps_reply():
    """إعادة البناء بعد رفض زر tg://user — زر الرد يبقى (مسار الرد لا يتأثر)."""
    bot = _make_bot()
    data = _alert_data(_alert_reply_cb=build_open_callback(MH), sender_username=None)
    built = build_alert_html(data)
    built["_reply_cb"] = data["_alert_reply_cb"]
    # الإرسال الأصلي: زر tg://user (بلا username) → رفض → include_user_button=False
    payload_dropped = bot._build_payload(built, include_user_button=False)
    kb = payload_dropped["reply_markup"]["inline_keyboard"]
    texts = [b["text"] for b in kb[0]]
    assert "رد" in texts  # زر الرد باقٍ
    assert all("tg://" not in str(b.get("url") or "") for row in kb for b in row)
    # سلوك قائم: بلا رد — نفس المسار يظل بلا زر المرسل
    built2 = build_alert_html(_alert_data(sender_username=None))
    payload2 = bot._build_payload(built2, include_user_button=False)
    texts2 = [b["text"] for b in payload2["reply_markup"]["inline_keyboard"][0]]
    assert "رد" not in texts2


# ═══════════════════ 4) سلوك build_alert_html القائم لم يتغير ═══════════════════

def test_build_alert_html_output_contract_unchanged():
    """عقد البناء القائم: النص + الأزرار + button_kwargs — كما كان قبل v17.3.0."""
    built = build_alert_html(_alert_data())
    assert built["text"].startswith("👤")
    assert "المرسل : ID 555666777" in built["text"]
    assert len(built["buttons"]) == 1 and len(built["buttons"][0]) == 2
    assert built["contact_method"] == "username"
    assert "callback_data" not in built["text"]


def test_alert_bot_reply_flag_read_from_data():
    """send() يقرأ _alert_reply_cb من data — فحص مسار القراءة فقط (بلا شبكة)."""
    bot = _make_bot()
    assert bot.enabled is True
    data = _alert_data(_alert_reply_cb=build_open_callback(MH))
    # نبني عبر build_alert_html مباشرة + محاكاة سطر القراءة في send()
    built = build_alert_html(data)
    _reply_cb = data.get("_alert_reply_cb")
    assert isinstance(_reply_cb, str) and _reply_cb.strip()
    built["_reply_cb"] = _reply_cb.strip()
    payload = bot._build_payload(built)
    texts = [b["text"] for b in payload["reply_markup"]["inline_keyboard"][0]]
    assert texts[-1] == "رد"
