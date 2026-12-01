#!/usr/bin/env python3
"""v17.5 — test_alert_resend.py (مواصفة §11)

إعادة الإرسال/الإصلاح (الحزمة هـ): القفل ضد النقرتين المتزامنتين،
بوابات الحالة، إعادة البناء من alerts+sender_contacts+sources بوسم
reconstructed، وnormalize_chat_id (أ5).
"""

import asyncio
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

os.environ.setdefault("TARGET_GROUP_ID", "-1001234567890")
os.environ.setdefault("DB_TYPE", "sqlite")
os.environ["DB_FILE"] = str(PROJECT_DIR / "tests" / "_test_resend.db")
for _f in Path(PROJECT_DIR / "tests").glob("_test_resend.db*"):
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
from dashboard.api import DashboardAPI, DashboardHTTPError  # noqa: E402


def _api(db):
    # db خاصية قراءة فقط (self.bot.db) — نمرر عبر bot
    bot = SimpleNamespace(db=db, alert_bot=SimpleNamespace(enabled=False))
    api = DashboardAPI(bot)
    api._resend_locks = {}
    return api


class _NoBot:
    enabled = False


class _OkBot:
    enabled = True
    last_tier = "T6"
    last_alert_message_id = None
    last_delivered_keyboard = None

    async def send(self, data, analysis, **kw):
        data["_alert_message_id"] = 555
        return (True, "username", "")


def test_double_click_single_send():
    """مواصفة §11: نقرتان متزامنتان → إرسال واحد (قفل لكل تنبيه)."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="rs1", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="نص",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            api = _api(db)
            assert api._acquire_resend_lock("rs1") is True
            assert api._acquire_resend_lock("rs1") is False  # القفل يمنع الثانية
            api._resend_locks.clear()
            assert api._acquire_resend_lock("rs1") is True  # بعد التحرير
        finally:
            await db.close()
    asyncio.run(run())


def test_resend_rejects_missing_alert():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            api = _api(db)
            try:
                await api.alert_resend("no_such_hash")
                assert False, "must raise 404"
            except DashboardHTTPError as e:
                assert e.status == 404
        finally:
            await db.close()
    asyncio.run(run())


def test_resend_rebuild_marks_reconstructed():
    """قديم بلا spec_json → يُبنى من alerts+sender_contacts+sources
    ويُوسم reconstructed (مواصفة §7)."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="rs2", chat_id=-1001234567890,
                              sender_id=9, account_name="acc", keyword="ك",
                              alert_text="نص قديم", timestamp=time.time(),
                              sender_username="old_user", chat_username="old_group",
                              message_id=42)
            await db.insert_alert_planned(rec)  # بلا spec_json
            api = _api(db)
            row = await db._fetchone(
                "SELECT message_hash, alert_text, alert_status, sender_id, chat_id, "
                "sender_username, chat_username, message_id, topic_id, msg_link, "
                "group_link, sender_contact_url, bot_message_id, timestamp "
                "FROM alerts WHERE message_hash=?", ("rs2",))
            rebuilt = await api._rebuild_alert_spec(row)
            assert rebuilt["reconstructed"] is True
            assert rebuilt["sender_username"] == "old_user"
            assert rebuilt["chat_username"] == "old_group"
            assert rebuilt["msg_link"] == "https://t.me/old_group/42"
        finally:
            await db.close()
    asyncio.run(run())


def test_edit_mode_requires_bot_message_id():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="rs3", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="نص",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("rs3", delivery_state="FAILED_FINAL",
                                             final_transport="bot_api")
            api = _api(db)
            try:
                await api.alert_resend("rs3", mode="edit")
                assert False, "must raise no_bot_message_id"
            except DashboardHTTPError as e:
                assert e.status == 400
        finally:
            await db.close()
    asyncio.run(run())


def test_resend_mode_delivers_via_engine():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="rs4", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="k", alert_text="نص",
                              timestamp=time.time(), sender_username="u_ok",
                              message_id=3, chat_username="g_pub")
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("rs4", delivery_state="FAILED_FINAL",
                                             final_transport="bot_api",
                                             last_error_class="PERMANENT")
            api = DashboardAPI(SimpleNamespace(db=db, alert_bot=_OkBot()))
            api._resend_locks = {}
            res = await api.alert_resend("rs4", mode="resend")
            assert res["ok"] is True and res["mode"] == "resend"
            row = await db._fetchone(
                "SELECT delivery_state FROM alerts WHERE message_hash=?", ("rs4",))
            assert row["delivery_state"] == "DELIVERED_FULL"
        finally:
            await db.close()
    asyncio.run(run())


def test_normalize_chat_id_a5_shared():
    from dashboard.api import normalize_chat_id
    assert normalize_chat_id(123456, broadcast=True) == -100123456
    assert normalize_chat_id(123456, entity_kind="group") == -123456
    assert normalize_chat_id(-100123456) == -100123456
