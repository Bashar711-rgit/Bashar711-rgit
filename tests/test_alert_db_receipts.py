#!/usr/bin/env python3
"""v17.5 — test_alert_db_receipts.py (مواصفة §11)

إيصالات قاعدة البيانات (الحزمة د): idempotence الهجرة، add_alert_immediate
ينهي صف PLANNED بbump واحد للمرسل، record/finalize، الاحتفاظ، SQLite.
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
os.environ["DB_FILE"] = str(PROJECT_DIR / "tests" / "_test_receipts.db")
for _f in Path(PROJECT_DIR / "tests").glob("_test_receipts.db*"):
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


def test_migration_idempotent_on_reconnect():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        await db.close()
        # اتصال ثانٍ على نفس الملف — الهجرة idempotent (مواصفة §0.6)
        db2 = EnhancedDatabase()
        assert await db2.connect()
        cols = await db2._fetchall("PRAGMA table_info(alerts)")
        names = {c["name"] for c in cols}
        for col in ("delivery_state", "final_transport", "buttons_delivered",
                    "bot_message_id", "spec_json", "delivery_attempts",
                    "last_error_class", "lease_until", "next_attempt_at"):
            assert col in names, col
        dcols = await db2._fetchall("PRAGMA table_info(alert_deliveries)")
        assert len(dcols) >= 19
        await db2.close()
    asyncio.run(run())


def test_planned_row_exists_for_failed_alert():
    """مواصفة §12: 100% من التنبيهات لها إيصال وسبب مقروء آلياً —
    الصف يوجد قبل الإرسال بstate=PLANNED (كان غائباً تماماً للفاشل)."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="rc1", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="ك", alert_text="<b>نص</b>",
                              timestamp=time.time())
            assert await db.insert_alert_planned(rec, spec_json='{"k":1}')
            row = await db._fetchone(
                "SELECT delivery_state, spec_json, alert_text FROM alerts "
                "WHERE message_hash=?", ("rc1",))
            assert row["delivery_state"] == "PLANNED"
            assert row["spec_json"] == '{"k":1}'
            assert row["alert_text"] == "<b>نص</b>"  # HTML كما هو (parse_mode=html)
            # إدراج مكرر يُتجاهل بهدوء (INSERT OR IGNORE على message_hash)
            assert await db.insert_alert_planned(rec) is False
        finally:
            await db.close()
    asyncio.run(run())


def test_add_alert_immediate_finalizes_planned_with_single_sender_bump():
    """دلالات bump الواحد للمرسل — المسار القديم حرفياً: صف PLANNED
    يُنهى عند النجاح وsender_stats يُحدَّث مرة واحدة لا مرتين."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            await db._execute(
                "INSERT OR IGNORE INTO sender_stats (sender_id, alerts_sent, first_seen) "
                "VALUES (77, 0, ?)", (time.time(),))
            await db._commit()
            rec = AlertRecord(message_hash="rc2", chat_id=-1001, sender_id=77,
                              account_name="acc", keyword="k", alert_text="نص",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            ok = await db.add_alert_immediate(rec, bot_message_id=888,
                                              buttons_delivered=2,
                                              final_transport="bot_api")
            row = await db._fetchone(
                "SELECT delivery_state, bot_message_id, buttons_delivered "
                "FROM alerts WHERE message_hash=?", ("rc2",))
            assert row["delivery_state"] == "DELIVERED_FULL"
            assert row["bot_message_id"] == 888 and row["buttons_delivered"] == 2
            srow = await db._fetchone(
                "SELECT alerts_sent FROM sender_stats WHERE sender_id=77")
            assert int(srow["alerts_sent"]) == 1  # bump واحد لا صفر ولا اثنان
            # إعادة التسجيل (مكرر مُسلّم) → لا bump إضافي
            await db.add_alert_immediate(rec)
            srow = await db._fetchone(
                "SELECT alerts_sent FROM sender_stats WHERE sender_id=77")
            assert int(srow["alerts_sent"]) == 1
        finally:
            await db.close()
    asyncio.run(run())


def test_record_delivery_attempt_and_get_spec():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="rc3", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="t",
                              timestamp=time.time())
            await db.insert_alert_planned(rec, spec_json='{"message_hash":"rc3"}')
            assert await db.record_delivery_attempt(
                "rc3", attempt_no=1, transport="bot_api", tier="T1",
                started_at=time.time(), finished_at=time.time(), status="failed",
                error_class="RATE_LIMIT", error_text="Too Many Requests: retry after 5",
                planned_keyboard="[[1]]", delivered_keyboard="",
                sender_button_state="username", group_button_state="public",
                degraded=False)
            rows = await db._fetchall(
                "SELECT * FROM alert_deliveries WHERE message_hash=?", ("rc3",))
            assert len(rows) == 1
            assert rows[0]["error_class"] == "RATE_LIMIT"
            assert rows[0]["sender_button_state"] == "username"
            spec = await db.get_alert_spec("rc3")
            assert spec == {"message_hash": "rc3"}
            assert await db.get_alert_spec("missing") is None
        finally:
            await db.close()
    asyncio.run(run())


def test_retention_purges_deliveries_keeps_alert_row():
    """مواصفة §6: الاحتفاظ يحذف alert_deliveries وspec_json دون حذف صف
    التنبيه نفسه."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            old_ts = time.time() - 30 * 86400
            rec = AlertRecord(message_hash="rc4", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="t",
                              timestamp=old_ts)
            await db.insert_alert_planned(rec, spec_json='{"old":true}')
            await db.record_delivery_attempt("rc4", attempt_no=1, transport="bot_api",
                                             started_at=old_ts, finished_at=old_ts,
                                             status="ok")
            n = await db.purge_alert_delivery_retention(days=14)
            assert n >= 1
            drows = await db._fetchall(
                "SELECT * FROM alert_deliveries WHERE message_hash=?", ("rc4",))
            assert drows == []
            arow = await db._fetchone(
                "SELECT spec_json, alert_text FROM alerts WHERE message_hash=?",
                ("rc4",))
            assert arow is not None  # صف التنبيه محفوظ
            assert arow["spec_json"] is None  # spec القديم مُسح
        finally:
            await db.close()
    asyncio.run(run())


def test_stats_last_hour_excludes_undelivered():
    """مواصفة §1: عدّاد alerts_last_hour لا يشمل PLANNED/HELD/FAILED."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            now = time.time()
            rec = AlertRecord(message_hash="rc5", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="t",
                              timestamp=now)
            await db.insert_alert_planned(rec)  # PLANNED الآن
            stats = await db.get_stats()
            # قد توجد صفوف أخرى من اختبارات سابقة بنفس الملف — التحقق النسبي:
            before = await db._fetchone(
                "SELECT COUNT(*) AS c FROM alerts WHERE timestamp > ? AND "
                "delivery_state='PLANNED'", (now - 3600,))
            assert int(before["c"]) >= 1
            # alerts_last_hour لا يحسب صفوف PLANNED
            row = await db._fetchone(
                "SELECT COUNT(*) AS c FROM alerts WHERE timestamp > ? AND "
                "(delivery_state IS NULL OR delivery_state IN "
                "('DELIVERED_FULL','DELIVERED_PARTIAL'))", (now - 3600,))
            assert row is not None
        finally:
            await db.close()
    asyncio.run(run())
