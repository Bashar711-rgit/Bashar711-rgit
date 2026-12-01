#!/usr/bin/env python3
"""v17.5 — test_alert_dashboard.py (مواصفة §11)

اللوحة (الحزمة هـ): alerts_log يعيد حقول الإيصال الفعلية، فلتر
delivery_state، ملخص التسليم في alerts_stats من الحقول الجديدة.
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
os.environ["DB_FILE"] = str(PROJECT_DIR / "tests" / "_test_dash.db")
for _f in Path(PROJECT_DIR / "tests").glob("_test_dash.db*"):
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
from dashboard.api import DashboardAPI  # noqa: E402


def _api(db):
    # db خاصية قراءة فقط (self.bot.db) — نمرر عبر bot
    return DashboardAPI(SimpleNamespace(db=db, alert_bot=None))


def test_alerts_log_includes_receipt_fields():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="dash1", chat_id=-1001, sender_id=5,
                              account_name="acc", keyword="ك", alert_text="نص",
                              timestamp=time.time(), sender_username="u5")
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("dash1", delivery_state="FAILED_FINAL",
                                             final_transport="bot_api",
                                             bot_message_id=77, buttons_delivered=1,
                                             last_error_class="PERMANENT")
            api = _api(db)
            out = await api.alerts_log(page=1, status="all")
            items = [i for i in out["items"] if i.get("message_hash") == "dash1"]
            assert items, out
            item = items[0]
            # المفتاح الحقيقي message_hash (كان data-hash فارغاً دائماً)
            assert item["message_hash"] == "dash1"
            assert item["delivery_state"] == "FAILED_FINAL"
            assert item["final_transport"] == "bot_api"
            assert item["buttons_delivered"] == 1
            assert item["last_error_class"] == "PERMANENT"
        finally:
            await db.close()
    asyncio.run(run())


def test_alerts_log_delivery_state_filter():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="dash2", chat_id=-1001, sender_id=6,
                              account_name="acc", keyword="ك", alert_text="نص2",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("dash2", delivery_state="HELD_NO_BOT",
                                             final_transport="bot_api")
            api = _api(db)
            out = await api.alerts_log(page=1, status="delivery:HELD_NO_BOT")
            hashes = [i.get("message_hash") for i in out["items"]]
            assert "dash2" in hashes
            out2 = await api.alerts_log(page=1, status="delivery:DELIVERED_FULL")
            assert "dash2" not in [i.get("message_hash") for i in out2["items"]]
        finally:
            await db.close()
    asyncio.run(run())


def test_alerts_stats_delivery_summary_from_new_fields():
    """مواصفة §7: الإحصاءات من الحقول الجديدة لا button_*_url."""
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            rec = AlertRecord(message_hash="dash3", chat_id=-1001, sender_id=7,
                              account_name="acc", keyword="ك", alert_text="نص3",
                              timestamp=time.time())
            await db.insert_alert_planned(rec)
            await db.finalize_alert_delivery("dash3", delivery_state="DELIVERED_FULL",
                                             final_transport="bot_api",
                                             buttons_delivered=2)
            api = _api(db)
            # bypass الكاش عبر التنفيذ المباشر
            data = await api._alerts_stats_uncached()
            delivery = data.get("delivery") or {}
            assert delivery.get("by_state", {}).get("DELIVERED_FULL", 0) >= 1
            assert delivery.get("buttons_delivered_total", 0) >= 2
        finally:
            await db.close()
    asyncio.run(run())


def test_alerts_stats_banner_low_full_rate():
    async def run():
        db = EnhancedDatabase()
        assert await db.connect()
        try:
            now = time.time()
            # 20 تنبيهاً في آخر 15 دقيقة: 0 FULL → لافتة full_rate<95%
            for i in range(20):
                rec = AlertRecord(message_hash=f"bn{i}", chat_id=-1001,
                                  sender_id=10 + i, account_name="acc",
                                  keyword="ك", alert_text="نص", timestamp=now - i)
                await db.insert_alert_planned(rec)
                await db.finalize_alert_delivery(f"bn{i}",
                                                 delivery_state="FAILED_FINAL",
                                                 final_transport="bot_api",
                                                 last_error_class="PERMANENT")
            api = DashboardAPI(SimpleNamespace(db=db, alert_bot=None))
            data = await api._alerts_stats_uncached()
            banner = data.get("banner") or {}
            assert banner.get("show") is True
            assert any("full_rate" in r for r in banner.get("reasons", []))
        finally:
            await db.close()
    asyncio.run(run())
