"""اختبارات المرحلة 1 — طبقة قاعدة البيانات لنظام الردود الإدارية (v17.3.0).

يغطي: البذر الآمن، حفظ/قراءة/ربط سياق التنبيه، سجل الإجراءات مع حالات
CHECK، قفل Pending، وعدم رفع استثناءات (فشل-آمن) — SQLite (بيئة الاختبار).
"""

import pytest

REPLY_TEXT_1 = "السلام عليكم\nتبشر نسوي لك بحث والدفع بعد الإنجاز."
MH = "0123456789abcdef0123456789abcdef"


async def test_seed_reply_templates_exact(db):
    """البذر: الردود الأربعة موجودة بنصوصها الحرفية وترتيبها."""
    rows = await db.get_active_reply_templates()
    assert len(rows) == 4
    assert [r["sort_order"] for r in rows] == [1, 2, 3, 4]
    assert rows[0]["text"] == REPLY_TEXT_1
    assert rows[1]["text"] == "تبشر نسوي لك التقرير ب الكامل والدفع بعد الإنجاز ."
    assert rows[2]["text"] == (
        "السلام عليكم، تبشر ب السعد نسوي لك عرض تقديمي (برزنتيشن) "
        "شغل احترافي والدفع بعد الإنجاز..."
    )
    assert "كم عندك غياب." in rows[3]["text"]
    assert all(r["is_active"] for r in rows)


async def test_seed_idempotent(db):
    """إعادة البذر لا تكرر الصفوف."""
    await db._seed_reply_templates()
    await db._seed_reply_templates()
    rows = await db.get_active_reply_templates()
    assert len(rows) == 4


async def test_placeholder_id_deterministic(db):
    """قيمة الحجز حتمية لكل message_hash ولا تصادم بين هاشين مختلفين."""
    a = db._reply_placeholder_id(MH)
    b = db._reply_placeholder_id(MH)
    assert a == b and a > 0
    assert db._reply_placeholder_id("f" * 32) != a


async def test_context_upsert_and_get(db):
    """حفظ السياق + القراءة بمفتاح message_hash."""
    ok = await db.upsert_alert_reply_context(MH, 111222333, "someuser", -1002707889921, 4242)
    assert ok is True
    ctx = await db.get_alert_reply_context(MH)
    assert ctx is not None
    assert ctx["sender_id"] == 111222333
    assert ctx["sender_username"] == "someuser"
    assert ctx["source_chat_id"] == -1002707889921
    assert ctx["source_message_id"] == 4242
    assert ctx["target_message_id"] is None


async def test_context_upsert_idempotent(db):
    """إعادة الحفظ لنفس التنبيه تحدّث ولا تكرر (ON CONFLICT)."""
    await db.upsert_alert_reply_context(MH, 111222333, None, -1002707889921, 4242)
    await db.upsert_alert_reply_context(MH, 111222333, "updated", -1002707889921, 4242)
    ctx = await db.get_alert_reply_context(MH)
    assert ctx["sender_username"] == "updated"


async def test_context_rejects_invalid(db):
    """مدخلات غير صالحة → False بلا استثناء (فشل-آمن)."""
    assert await db.upsert_alert_reply_context("", 1, None, -100, 1) is False
    assert await db.upsert_alert_reply_context(MH, 0, None, -100, 1) is False
    assert await db.upsert_alert_reply_context(MH, 5, None, 0, 1) is False


async def test_link_updates_alert_id_and_target(db):
    """الربط بعد الإدراج: alert_id يصبح alerts.id الحقيقي + target_message_id."""
    await db.upsert_alert_reply_context(MH, 111222333, None, -1002707889921, 4242)
    await db._execute(
        "INSERT OR IGNORE INTO alerts (message_hash, chat_id, sender_id, account_name, "
        "keyword, alert_text, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (MH, -1002707889921, 111222333, "acc", "kw", "txt", 1.0),
    )
    await db._commit()
    real_id = await db.get_alert_id_by_hash(MH)
    assert real_id is not None
    linked = await db.link_alert_reply_context(MH, 191554)
    assert linked == real_id
    ctx = await db.get_alert_reply_context(MH)
    assert ctx["alert_id"] == real_id
    assert ctx["target_message_id"] == 191554


async def test_link_without_alerts_row_returns_none(db):
    """لا سجل alerts بعد → الربط يعيد None بصدق ولا يفشل."""
    await db.upsert_alert_reply_context("f" * 32, 1, None, -100, 1)
    assert await db.link_alert_reply_context("f" * 32, 1) is None


async def test_action_log_lifecycle(db):
    """سجل الإجراء: pending → قفل → sent → فتح القفل."""
    await db.upsert_alert_reply_context(MH, 111222333, None, -100, 4242)
    ctx = await db.get_alert_reply_context(MH)
    aid = ctx["alert_id"]
    tpl = (await db.get_active_reply_templates())[0]

    assert await db.has_recent_pending_reply(aid) is False
    act = await db.create_reply_action(aid, 8131176720, "Admin", tpl["id"], "pending")
    assert act is not None
    assert await db.has_recent_pending_reply(aid) is True

    assert await db.finish_reply_action(act, "sent") is True
    assert await db.has_recent_pending_reply(aid) is False


async def test_action_denied_and_invalid_status(db):
    """حالة denied تُسجل والحالة غير الشرعية ترفض (حماية CHECK/دالة)."""
    await db.upsert_alert_reply_context(MH, 111222333, None, -100, 4242)
    aid = (await db.get_alert_reply_context(MH))["alert_id"]
    d = await db.create_reply_action(aid, 55555, None, None, "denied")
    assert d is not None
    assert await db.create_reply_action(aid, 55555, None, None, "bogus") is None
    assert await db.finish_reply_action(d, "weird") is False
    assert await db.finish_reply_action(d, "failed", "privacy_restricted") is True


async def test_action_cascade_after_link(db):
    """FK CASCADE: سجل الإجراء يتبع الربط إلى alerts.id الحقيقي."""
    await db.upsert_alert_reply_context(MH, 111222333, None, -100, 4242)
    aid = (await db.get_alert_reply_context(MH))["alert_id"]
    act = await db.create_reply_action(aid, 8131176720, None, None, "pending")
    await db._execute(
        "INSERT OR IGNORE INTO alerts (message_hash, chat_id, sender_id, account_name, "
        "keyword, alert_text, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (MH, -100, 111222333, "acc", "kw", "txt", 1.0),
    )
    await db._commit()
    real_id = await db.link_alert_reply_context(MH)
    row = await db._fetchone("SELECT alert_id FROM reply_actions_log WHERE id = ?", (act,))
    assert row["alert_id"] == real_id


async def test_missing_context_returns_none(db):
    """قراءة سياق غير موجود → None بلا استثناء."""
    assert await db.get_alert_reply_context("nonexistent") is None
    assert await db.get_reply_template(99999) is None
