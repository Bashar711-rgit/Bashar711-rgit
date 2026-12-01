#!/usr/bin/env python3
"""v17.5 — test_alert_outbox.py (مواصفة §11)

الـoutbox (الحزمة ج §5.8): claim ذرّي بlease (لا متابعة إلا rowcount==1)،
حالات الحياة PLANNED→SENDING→DELIVERED، منع السحب المزدوج.
"""

import asyncio
import os
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

os.environ.setdefault("TARGET_GROUP_ID", "-1001234567890")
os.environ.setdefault("DB_TYPE", "sqlite")
os.environ["DB_FILE"] = str(PROJECT_DIR / "tests" / "_test_outbox.db")
for _f in Path(PROJECT_DIR / "tests").glob("_test_outbox.db*"):
    _f.unlink(missing_ok=True)

import database  # noqa: E402
database.start_writer = lambda *a, **k: None  # noqa: E305

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _v175_fresh_db_file():
    """v17.5-fix: الملفات تشارك ملف قاعدة الاختبار الفعلي (CFG.DB_FILE —
    يُقرأ مرة واحدة عند استيراد config عبر conftest، فلا تأثير لتغيير
    DB_FILE في رأس الملف). حذف الملف (+wal/shm) قبل كل اختبار يعزل
    الاختبار عما تبقى في الملف من اختبارات أخرى — بلا تلوث صفوف PLANNED."""
    _base = str(database.CFG.DB_FILE)
    for _suf in ("", "-wal", "-shm"):
        try:
            Path(_base + _suf).unlink(missing_ok=True)
        except OSError:
            pass
    yield

from database import EnhancedDatabase, AlertRecord  # noqa: E402


def test_claim_atomicity_and_lease():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="out1", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="t",
                              timestamp=time.time())
            assert await db.insert_alert_planned(rec, spec_json='{}')
            claimed = await db.claim_alerts_for_delivery(limit=5, lease_seconds=60)
            assert len(claimed) == 1
            row = await db._fetchone(
                "SELECT delivery_state, lease_until FROM alerts WHERE message_hash=?",
                ("out1",))
            assert row["delivery_state"] == "SENDING" and row["lease_until"]
            # صف مؤجَّر → لا سحب ثانٍ (لا متابعة إلا rowcount==1)
            claimed2 = await db.claim_alerts_for_delivery(limit=5, lease_seconds=60)
            assert len(claimed2) == 0
            # تحرير القفل (lease منتهي) → سحب ناجح
            await db._execute("UPDATE alerts SET lease_until = ? WHERE message_hash=?",
                              (time.time() - 1, "out1"))
            await db._commit()
            claimed3 = await db.claim_alerts_for_delivery(limit=5, lease_seconds=60)
            assert len(claimed3) == 1
        finally:
            await db.close()
    asyncio.run(run())


def test_planned_to_delivered_lifecycle():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="out2", chat_id=-1001, sender_id=6,
                              account_name="acc", keyword="k", alert_text="t2",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery(
                "out2", delivery_state="DELIVERED_FULL", final_transport="bot_api",
                bot_message_id=500, buttons_delivered=2)
            row = await db._fetchone(
                "SELECT delivery_state, bot_message_id, buttons_delivered, lease_until "
                "FROM alerts WHERE message_hash=?", ("out2",))
            assert row["delivery_state"] == "DELIVERED_FULL"
            assert row["bot_message_id"] == 500 and row["buttons_delivered"] == 2
            assert row["lease_until"] is None  # القفل محرر بعد الإنهاء
        finally:
            await db.close()
    asyncio.run(run())


def test_held_no_bot_claimable():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="out3", chat_id=-1001, sender_id=7,
                              account_name="acc", keyword="k", alert_text="t3",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("out3", delivery_state="HELD_NO_BOT",
                                             final_transport="bot_api",
                                             last_error_class="NOT_MEMBER")
            claimed = await db.claim_alerts_for_delivery(limit=5, lease_seconds=60)
            hashes = [r["message_hash"] for r in claimed]
            assert "out3" in hashes  # HELD_NO_BOT من حالات السحب (مواصفة §5.8)
        finally:
            await db.close()
    asyncio.run(run())


def test_failed_final_not_claimed():
    """FAILED_FINAL ليست من حالات السحب — الإصلاح من اللوحة فقط."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="out4", chat_id=-1001, sender_id=8,
                              account_name="acc", keyword="k", alert_text="t4",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("out4", delivery_state="FAILED_FINAL",
                                             final_transport="bot_api",
                                             last_error_class="PERMANENT")
            claimed = await db.claim_alerts_for_delivery(limit=5, lease_seconds=60)
            assert "out4" not in [r["message_hash"] for r in claimed]
        finally:
            await db.close()
    asyncio.run(run())
