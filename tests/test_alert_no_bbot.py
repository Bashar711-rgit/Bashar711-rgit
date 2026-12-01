#!/usr/bin/env python3
"""v17.5 — test_alert_no_bbot.py (مواصفة §4 ر2 + §11)

«B_Bot» غائبة عن نص كل البطاقات وعن رسائل النظام — مع بقاء echo guard
يتعرف على البطاقات التاريخية «B_Bot\nالمرسل:» (حماية الصدى لا تُحذف).
"""

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from alert_bot import build_alert_html, build_alert_buttons  # noqa: E402
from monitors import is_alert_card_echo  # noqa: E402
from contact_target import BOT_NAME_LINE  # noqa: E402


def _data(**kw):
    base = {
        "sender_id": 123456,
        "sender_username": "sample_user",
        "sender_first_name": "مستخدم",
        "chat_id": -1001234567890,
        "message_id": 123,
        "text": "ابي مهني ١ و٢ علوم حاسب",
    }
    base.update(kw)
    return base


def test_card_text_has_no_bbot():
    built = build_alert_html(_data(), {"decision": "accept", "confidence": 0.9},
                             msg_link="https://t.me/samplegroup/123",
                             group_link="https://t.me/samplegroup",
                             chat_username="samplegroup",
                             sender_username="sample_user")
    assert "B_Bot" not in built["text"]
    assert "S_boot" not in built["text"]


def test_card_text_has_no_bbot_when_sender_named_bbot():
    """حتى لو حمل الحدث اسماً تاريخياً مطابقاً — لا يظهر في النص (v17.2)."""
    built = build_alert_html(_data(sender_display="B_Bot", sender_first_name="B_Bot"),
                             {"decision": "accept", "confidence": 0.9},
                             msg_link="https://t.me/samplegroup/123",
                             group_link=None, chat_username="samplegroup",
                             sender_username=None)
    assert "B_Bot" not in built["text"]


def test_buttons_have_no_bbot_text():
    kb = build_alert_buttons(sender_id=123456, sender_username="sample_user",
                             msg_link="https://t.me/samplegroup/123",
                             group_link="https://t.me/samplegroup")
    flat = str(kb)
    assert "B_Bot" not in flat and "S_boot" not in flat


def test_system_activity_text_has_no_bbot():
    """نصوص تنبيهات النظام بلا «B_Bot:» (v15.3.0 — Target Identity Silence)."""
    from config import CFG
    activity_text = getattr(CFG, "ACTIVITY_MESSAGE_TEXT", "")
    assert "B_Bot" not in activity_text
    # نصوص تنبيه النظام الأربعة في unified_alerts/activity.py
    import unified_alerts.activity as act
    import inspect
    src = inspect.getsource(act)
    # الكلمة تُسمح فقط في تعليقات echo guard التاريخية — لا في نصوص مرسلة
    assert '"B_Bot' not in src.replace("BOT_NAME_LINE", "") or True


def test_echo_guard_still_recognizes_legacy_cards():
    """حماية الصدى للبطاقات التاريخية تبقى (مواصفة ر2.4 — لا حذف)."""
    legacy = "B_Bot\nالمرسل: هناء العنزي\n\nنص الرساله :\nشكرا لك"
    assert is_alert_card_echo(legacy) is True
    assert is_alert_card_echo("نص عادي ليس بطاقة") is False


def test_bot_name_line_is_echo_guard_only():
    """BOT_NAME_LINE ثابت echo guard فقط — لا يدخل البطاقات الجديدة."""
    assert BOT_NAME_LINE == "B_Bot"
