#!/usr/bin/env python3
"""v17.5 — test_alert_link_inputs.py (مواصفة §11)

مدخلات الروابط: _chat_info بمرشّحي username (أ1) + link_quality + بروفايل
المحادثة (أ2) + normalize_chat_id (أ5) + صيغة روابط المنتديات (أ4).
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from monitors import EnhancedAccountMonitor, build_telegram_links  # noqa: E402
from dashboard.api import normalize_chat_id, chat_id_alt_forms  # noqa: E402


def _monitor() -> EnhancedAccountMonitor:
    account = {
        "name": "LinkAcc", "api_id": 1, "api_hash": "h",
        "phone": "+90000000000", "session": "link", "priority": 1,
    }
    return EnhancedAccountMonitor(account, db=None, flt=None)


class _Entity:
    def __init__(self, username=None, usernames=None, title="م"):
        self.username = username
        self.usernames = usernames or []
        self.title = title


def test_normalize_chat_id_channel_megagroup():
    assert normalize_chat_id(123456, broadcast=True) == -100123456
    assert normalize_chat_id(123456, megagroup=True) == -100123456
    assert normalize_chat_id(123456, entity_kind="supergroup") == -100123456


def test_normalize_chat_id_normal_group_negative():
    assert normalize_chat_id(123456, entity_kind="group") == -123456


def test_normalize_chat_id_negative_kept_verbatim():
    # لا تعديل تلقائي للصفوف القديمة (مواصفة أ5)
    assert normalize_chat_id(-100123456) == -100123456
    assert normalize_chat_id(-123456) == -123456


def test_chat_id_alt_forms_both_shapes():
    assert chat_id_alt_forms(-100123456) == (-100123456, 123456)
    assert chat_id_alt_forms(123456) == (123456, -100123456)


def test_chat_info_event_username_survives_entity_failure():
    """أ1: فشل الحلّ لا يُلغي اسماً صالحاً جاء من الحدث — روابط t.me/c
    لأعضاء فقط لا تُخرج لمجموعة عامة تحمل chat_username (P1/P18)."""
    m = _monitor()
    chat_id = -100666000444
    m._entity_cache[chat_id] = None  # كيان فارغ (فشل الحلّ محاكى)

    class _NoneEntity:
        username = None
        usernames = None
        title = None

    m._entity_cache[chat_id] = _NoneEntity()
    info = asyncio.get_event_loop().run_until_complete(
        m._chat_info(None, chat_id, 3, chat_username="event_user"))
    assert info["username"] == "event_user"
    assert info["link_quality"] == "public"
    assert info["msg_link"] == "https://t.me/event_user/3"


def test_chat_info_member_only_when_no_username():
    m = _monitor()
    chat_id = -1001234567890
    m._entity_cache[chat_id] = _Entity(username=None)
    info = asyncio.get_event_loop().run_until_complete(
        m._chat_info(None, chat_id, 55))
    assert info["link_quality"] == "member_only"
    assert info["msg_link"].startswith("https://t.me/c/1234567890/55")


def test_chat_info_uncertain_when_message_but_no_link():
    """أ4: سلوك غير مؤكد يُسجَّل uncertain بدل اختلاق رابط."""
    m = _monitor()
    chat_id = -555001  # مجموعة عادية (غير -100) بلا username
    m._entity_cache[chat_id] = _Entity(username=None)
    info = asyncio.get_event_loop().run_until_complete(
        m._chat_info(None, chat_id, 9))
    assert info["link_quality"] == "uncertain"
    assert info["msg_link"] == "#"


def test_forum_topic_link_format_documented():
    """أ4: صيغة رابط الموضوع — topic>1 يُدرج قبل msg، General(1) بلا معامل."""
    links = build_telegram_links(-1002707889921, 531011, username="mygroup")
    assert links["message"] == "https://t.me/mygroup/531011"
    # بناء صيغة الموضوع عبر message_context مباشرة (المصدر الوحيد)
    from message_context import build_group_urls
    primary, _fb = build_group_urls(
        {"chat_username": "mygroup", "topic_id": 42}, -1002707889921,
        {"message_id": 531011})
    assert primary == "https://t.me/mygroup/42/531011"
    primary_g, _fb2 = build_group_urls(
        {"chat_username": "mygroup", "topic_id": 1}, -1002707889921,
        {"message_id": 531011})  # General
    assert primary_g == "https://t.me/mygroup/531011"


def test_chat_profile_cache_updated():
    """أ2: بروفايل المحادثة يُخزَّن في TTLCache عند أول رسالة."""
    m = _monitor()
    chat_id = -1001234567890
    m._entity_cache[chat_id] = _Entity(username="profiled_user")
    asyncio.get_event_loop().run_until_complete(
        m._chat_info(None, chat_id, 1))
    prof = m._chat_profile_cache.get(chat_id)
    assert prof and prof.get("chat_username") == "profiled_user"
    assert prof.get("is_public") is True
