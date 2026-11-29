# -*- coding: utf-8 -*-
"""تشغيل لوحة v15.7.0 محلياً للفحص البصري — بوت مزيف + SQLite مؤقت + منفذ 3210.

للفحص فقط (ليس إنتاجاً): نفس setup_dashboard الحقيقي بنفس الأصول والمسارات.
"""
import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import os
os.environ["DB_FILE"] = "/tmp/visual_bot.db"
os.environ["DB_TYPE"] = "sqlite"
os.environ.pop("DATABASE_URL", None)
os.environ["ALERT_BOT_TOKEN"] = ""
os.environ["TARGET_GROUP_ID"] = "-1001234567890"

TEST_DB = Path("/tmp/visual_bot.db")
if TEST_DB.exists():
    TEST_DB.unlink()

from aiohttp import web

from database import EnhancedDatabase
from dashboard.server import setup_dashboard


class FakeHealthSnapshot:
    def get(self):
        return {"boot_complete": True, "db_down": False, "db_healthy": True,
                "payload": {"status": "ok", "db_latency_ms": 3.0, "queue_size": 0}}


class FakeFilter:
    async def analyze(self, text):
        return {"valid": True, "decision": "accept", "confidence": 0.9,
                "keyword": "طلب", "reasons": ["طلب صريح"], "score": 70,
                "intent_verb": "أبي", "negation_detected": False, "advert_score": 0.0,
                "context_type": "academic", "context_confidence": 0.8,
                "spam_score": 0.1, "analysis_time_ms": 1.1, "original_text": text}

    async def get_telemetry(self):
        return {"processed": 42, "accepted": 9, "review": 2, "avg_time_ms": 1.4}

    async def reload_keywords(self, path):
        return True


class FakeAlertBot:
    enabled = True

    async def send_plain(self, text, chat_id=None, silent=True):
        return (True, "ok")


class FakeReconnect:
    def snapshot(self):
        return {"attempts": 0, "backoff_seconds": 5.0, "running": True}


class FakeClient:
    async def get_me(self):
        return SimpleNamespace(id=111222333, username="main_acct",
                               first_name="رئيسي", phone="+966501234567")

    async def get_permissions(self, entity, user):
        return SimpleNamespace(is_member=True)


class FakeMonitor:
    def __init__(self):
        self.account = {"name": "MAIN", "phone": "+966501234567",
                        "is_main": True, "enabled": True}
        self.is_connected = True
        self._stats = {"messages_processed": 120, "alerts_sent": 9, "errors": 0,
                       "send_errors": 0, "duplicates": 3, "rate_limited": 0,
                       "last_error": None}
        self.last_event_ts = time.time() - 25
        self.events_received = 140
        self._terminal_error = None
        self.client = FakeClient()
        self._reconnect = FakeReconnect()


async def seed(db):
    # أشخاص للعرض
    people = [(10, "ahmed_help", "أحمد", 0, 30, 3),
              (20, "helper_bot", "بوت مساعد", 1, 5, 0),
              (30, "kareem_req", "كريم", 0, 12, 1)]
    for sid, uname, fname, is_bot, msgs, alerts in people:
        await db._execute(
            "INSERT INTO sender_contacts (sender_id, username, first_name, is_bot)"
            " VALUES (?, ?, ?, ?)", (sid, uname, fname, is_bot))
        await db._execute(
            "INSERT INTO sender_stats (sender_id, total_messages, alerts_sent, first_seen)"
            " VALUES (?, ?, ?, ?)", (sid, msgs, alerts, time.time()))
    await db._commit()
    await db.block_sender(30, reason="إعلانات مستمرة", by="dashboard:bashar")
    await db.block_chat(-1009876543210, reason="قناة سبام", by="dashboard:bashar")
    await db.add_allowed_entity("sender", 10, note="موثوق")
    await db.add_rule("حظر بيع حسابات", {"keyword": "بيع حسابات"}, "block",
                      priority=10, created_by="dashboard:bashar")
    await db.add_rule("وسم طلبات عاجلة", {"keyword": "ضروري"}, "tag",
                      action_value="عاجل", priority=100, created_by="dashboard:bashar")
    await db.add_source(-1001234567801, username="example_group", title="مجموعة تجريبية",
                        type_="supergroup")


async def main():
    db = EnhancedDatabase()
    db._writer_task = None

    async def _no_start_writer():
        return None

    db.start_writer = _no_start_writer
    assert await db.connect() is True
    await seed(db)

    bot = SimpleNamespace(db=db, filter=FakeFilter(), monitors=[FakeMonitor()],
                          alert_bot=FakeAlertBot(), _health_snapshot=FakeHealthSnapshot(),
                          _boot_complete=True, _start_time=time.monotonic() - 7200,
                          is_running=True, _restart_requested=[], main_client=FakeClient())
    bot.request_safe_restart = lambda reason="dashboard": (bot._restart_requested.append(reason), True)[1]
    bot._main_loop = asyncio.get_running_loop()

    app = web.Application()
    setup_dashboard(app, bot)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 3210)
    await site.start()
    print("DASHBOARD_UP http://127.0.0.1:3210/admin  (bashar / bashar123r)")
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
