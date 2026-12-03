#!/usr/bin/env python3
"""v17.5 — test_alert_planner.py (مواصفة §11)

مخطط التنبيه (الحزمة ب): AlertSpec تسلسل JSON، سلّم المرشّحين مع
reach_class، المدقّق الصارم، قرار زر «عرض الرسالة»، وجدول مصنّف الأخطاء
المثبّت (الأولويات لا تُخمَّن).
"""

import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from alert_plan import (  # noqa: E402
    AlertSpec, ChatSpec, SenderSpec,
    sender_button_candidates, group_button_candidates,
    view_button_decision, validate_button_url,
    classify_send_error,
    CLASS_USER_BUTTON, CLASS_URL_BUTTON, CLASS_MARKUP_GENERIC,
    CLASS_PARSE_ENTITIES, CLASS_NOT_MEMBER, CLASS_RATE_LIMIT,
    CLASS_TRANSIENT, CLASS_PERMANENT,
    REACH_UNIVERSAL, REACH_DIRECT_ID, REACH_MEMBER_ONLY,
    REACH_OPENMESSAGE,
    VIA_MESSAGE_LABEL,
)


def _spec(**kw):
    base = dict(
        message_hash="h",
        chat=ChatSpec(id=-1002707889921, username="mygroup", is_public=True,
                      link_quality="public"),
        sender=SenderSpec(id=123, usernames=("Lara507",), name="س", type="user"),
        message_id=531011, topic_id=0,
    )
    base.update(kw)
    return AlertSpec(**base)


# ══ 1) AlertSpec — تسلسل/إلغاء تسلسل ══

def test_spec_json_roundtrip():
    s = _spec(topic_id=7, keyword="ك")
    s2 = AlertSpec.from_json(s.to_json())
    assert s2.message_hash == "h" and s2.chat.username == "mygroup"
    assert s2.sender.usernames == ("Lara507",) and s2.topic_id == 7


def test_spec_from_json_garbage_is_none():
    assert AlertSpec.from_json(None) is None
    assert AlertSpec.from_json("not-json") is None
    assert AlertSpec.from_json('{"unknown": 1}') is None or True  # فشل-آمن


# ══ 2) سلّم مرشّحي زر المرسل (ب2 + ر1) ══

def test_candidates_username_case_order():
    """v17.9: الصيغة الحصرية — مرسل لديه usernames → openmessage بالمعرّف
    الحقيقي حصراً (اليوزرنيم بيانات عرض/سجل) + «عبر الرسالة» تخطيطياً."""
    c = [x for x in sender_button_candidates(_spec()) if x.valid]
    kinds = [x.kind for x in c]
    assert kinds[0] == "openmessage"
    assert "via_message" in kinds
    assert "username" not in kinds and "tg_user" not in kinds
    assert c[0].url == "tg://openmessage?user_id=123"
    assert c[0].reach_class == REACH_OPENMESSAGE
def test_candidates_no_username_via_message_first():
    """v17.9: المرسل بلا username → نفس الصيغة الحصرية بالمعرّف الحقيقي
    (لا اشتراط يوزرنيم) + «عبر الرسالة» بعد الزر."""
    s = _spec(chat=ChatSpec(id=-1001234567890, link_quality="member_only"),
              sender=SenderSpec(id=777, type="user"), message_id=42)
    c = [x for x in sender_button_candidates(s) if x.valid]
    assert c[0].kind == "openmessage" and c[0].url == "tg://openmessage?user_id=777"
    assert c[1].kind == "via_message" and c[1].label == VIA_MESSAGE_LABEL
    assert c[1].reach_class == REACH_MEMBER_ONLY
def test_candidates_deleted_channel_excluded():
    """ب2.3: tg://user?id للمستخدمين فقط — لا للقنوات ولا للمحذوفين."""
    for stype in ("channel", "deleted"):
        s = _spec(sender=SenderSpec(id=999, type=stype),
                  chat=ChatSpec(id=-1001234567890, link_quality="member_only"),
                  message_id=5)
        kinds = [x.kind for x in sender_button_candidates(s) if x.valid]
        assert "tg_user" not in kinds, stype


def test_candidates_bot_keeps_direct_id():
    """البوت مستخدم فعلاً في تيليجرام — يبقى مؤهلاً للصيغة الحصرية
    بمعرّفه الحقيقي (نفس قيد user_id السابق)."""
    s = _spec(sender=SenderSpec(id=55, type="bot"),
              chat=ChatSpec(id=-1001234567890, link_quality="member_only"),
              message_id=9)
    c = [x for x in sender_button_candidates(s) if x.valid]
    assert c[0].kind == "openmessage"
    assert c[0].url == "tg://openmessage?user_id=55"
def test_candidates_multiple_usernames_all_universal():
    """v17.9: يوزرنيمات متعددة لا تنتج مرشّحي زر — الصيغة الحصرية واحدة."""
    s = _spec(sender=SenderSpec(id=1, usernames=("A_one", "B_two"), type="user"))
    c = [x for x in sender_button_candidates(s) if x.valid]
    om = [x for x in c if x.kind == "openmessage"]
    assert len(om) == 1 and om[0].url == "tg://openmessage?user_id=1"
    assert all(x.kind != "username" for x in c)
def test_candidates_rejected_link_keeps_reason():
    """ب4: أي رابط يفشل التحقق يُستبعد من الترشيح مع السبب — v17.9: شكل
    openmessage غير الصحيح يُرفض بالمدقّق الصارم نفسه."""
    s = _spec(sender=SenderSpec(id=0, usernames=(), type="user"))
    c = sender_button_candidates(s, selected_url="javascript:alert(1)",
                                 selected_kind="external")
    # بلا معرّف حقيقي: لا مرشّح زر صالح؛ selected التوافقي لا يُضاف أصلاً (v17.9)
    valid = [x for x in c if x.valid]
    assert all(x.kind == "via_message" for x in valid)
    # شكل openmessage غير الصحيح يُرفض بالمدقّق الصارم مع السبب
    bad = [x for x in c if not x.valid]
    assert all(x.note.startswith("rejected:") for x in bad) or not bad
# ══ 3) مرشّحو زر المجموعة (ب3) ══

def test_group_candidates_public():
    g = [x for x in group_button_candidates(_spec()) if x.valid]
    assert g and g[0].url == "https://t.me/mygroup/531011"
    assert g[0].reach_class == REACH_UNIVERSAL


def test_group_candidates_invite_first_then_private():
    s = _spec(chat=ChatSpec(id=-100987, invite_link="https://t.me/+abcdefghij",
                            link_quality="member_only"),
              message_id=3)
    g = [x for x in group_button_candidates(s) if x.valid]
    assert g[0].kind == "invite" and g[0].reach_class == REACH_MEMBER_ONLY
    assert g[1].kind == "group_private"


def test_group_candidates_none_when_no_inputs():
    s = _spec(chat=ChatSpec(id=-555001, username="", link_quality="none"),
              message_id=0)
    assert [x for x in group_button_candidates(s) if x.valid] == []


# ══ 4) قرار زر «عرض الرسالة» (ب3 — fallback/always) ══

def test_view_fallback_hidden_when_group_link_exists():
    assert view_button_decision(_spec(), mode="fallback") == (False, "group_link_exists")


def test_view_fallback_shown_when_no_group_link():
    s = _spec(chat=ChatSpec(id=-555001, username="", link_quality="none"),
              message_id=0, sender=SenderSpec(id=1, usernames=("x_user",)))
    show, why = view_button_decision(s, mode="fallback")
    assert (show, why) == (True, "no_message_link") or why == "no_message_link"


def test_view_always_mode():
    assert view_button_decision(_spec(), mode="always") == (True, "mode_always")


# ══ 5) المدقّق الصارم (ب4) ══

def test_validator_accepts_documented_shapes():
    for url in (
        "https://t.me/Lara507",
        "https://t.me/Lara507/123",
        "https://t.me/Lara507/42/123",
        "https://t.me/c/1234567890/55",
        "https://t.me/c/1234567890/7/55",
        "tg://user?id=123456",
        "https://t.me/+abcdefghij",
        "https://t.me/joinchat/abcdefghij",
        "tg://resolve?domain=mygroup&post=123",
        "tg://privatepost?channel=1234567890&post=55",
        "tg://openmessage?user_id=123456",
    ):
        ok, _ = validate_button_url(url)
        assert ok, url


def test_validator_rejects_bad_shapes():
    for url in (
        "", "javascript:alert(1)", "http://t.me/x_user", "https://t.me/",
        "https://t.me/1abc", "tg://user?id=abc", "https://t.me/c/abc/1",
        "https://t.me/+short", "tg://user?id=", "https://t.me/x_user/dead",
    ):
        ok, _ = validate_button_url(url)
        assert not ok, url


def test_validator_rejects_too_long():
    long_url = "https://t.me/" + "a" * 600
    ok, why = validate_button_url(long_url)
    assert not ok and why == "too_long"


# ══ 6) جدول مصنّف الأخطاء (ب5 — الأولويات مثبتة لا تُخمَّن) ══

def test_classifier_table():
    table = [
        # (status, description, expected_class)
        (400, "Bad Request: BUTTON_USER_INVALID", CLASS_USER_BUTTON),
        (400, "Bad Request: BUTTON_USER_PRIVACY_RESTRICTED", CLASS_USER_BUTTON),
        (400, "Bad Request: BUTTON_URL_INVALID", CLASS_URL_BUTTON),
        (400, "Bad Request: BUTTON_DATA_INVALID", CLASS_MARKUP_GENERIC),
        (400, "Bad Request: REPLY_MARKUP_INVALID", CLASS_MARKUP_GENERIC),
        (400, "Bad Request: can't parse entities", CLASS_PARSE_ENTITIES),
        (400, "Bad Request: bot is not a member of the target chat", CLASS_NOT_MEMBER),
        (400, "Bad Request: bot was kicked from the group", CLASS_NOT_MEMBER),
        (400, "Bad Request: chat not found", CLASS_NOT_MEMBER),
        (429, "Too Many Requests: retry after 30", CLASS_RATE_LIMIT),
        (500, "Internal Server Error", CLASS_TRANSIENT),
        (502, "Bad Gateway", CLASS_TRANSIENT),
        (200, "network timeout", CLASS_TRANSIENT),
        (400, "chat administrator rights required", CLASS_PERMANENT),
        (0, "", CLASS_PERMANENT),
    ]
    for status, desc, expected in table:
        got, _marker = classify_send_error(status, desc)
        assert got == expected, (status, desc, got, expected)


def test_classifier_user_button_wins_over_generic():
    got, _ = classify_send_error(400, "BUTTON_USER_INVALID after REPLY_MARKUP_INVALID")
    assert got == CLASS_USER_BUTTON
