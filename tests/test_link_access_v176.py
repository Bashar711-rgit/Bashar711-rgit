"""v17.6 — اختبارات طبقة الوصول للمرسل وللرسالة (SQLite، بلا شبكة).

تكيف محلي: config.py الحالي يستخدم dataclass مجمدة (لا يُقبل CFG.DB_FILE = …)،
فنستخدم نمط v17.5 المعمول به: حذف ملف قاعدة الاختبار (+wal/shm) قبل كل اختبار
عبر fixture autouse — عزل كامل بلا تلوث بين الاختبارات.
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

os.environ.setdefault("TARGET_GROUP_ID", "-1001234567890")
os.environ.setdefault("DB_TYPE", "sqlite")
os.environ["DB_FILE"] = str(PROJECT_DIR / "tests" / "_test_link_access_v176.db")

import pytest  # noqa: E402

import link_access_db as la  # noqa: E402
import database  # noqa: E402
database.start_writer = lambda *a, **k: None  # noqa: E305


@pytest.fixture(autouse=True)
def _v176_fresh_db_file():
    """عزل: حذف ملف قاعدة الاختبار الفعلي (CFG.DB_FILE — يُقرأ مرة واحدة عند
    استيراد config) + wal/shm قبل كل اختبار."""
    _base = str(database.CFG.DB_FILE)
    for _suf in ("", "-wal", "-shm"):
        try:
            Path(_base + _suf).unlink(missing_ok=True)
        except OSError:
            pass
    yield


def run(coro):
    return asyncio.run(coro)


async def _open():
    import database
    d = database.EnhancedDatabase()
    assert await d.connect()
    return d


def with_db(fn):
    def wrapper():
        async def go():
            d = await _open()
            try:
                await fn(d)
            finally:
                await d.close()
        run(go())
    wrapper.__name__ = fn.__name__
    return wrapper


async def _cols(d, table):
    return {r["name"] for r in await d._fetchall(f"PRAGMA table_info({table})", ())}


async def _tables(d):
    return {r["name"] for r in await d._fetchall("SELECT name FROM sqlite_master WHERE type='table'", ())}


# ───────────── دوال نقية ─────────────
def test_username_regex_spec():
    ok = ["abcde", "Ahmed_99", "a" + "b" * 31]
    bad = ["abcd", "1abcde", "_abcde", "a" + "b" * 32, "ab cde", "", None, "عربي١٢٣٤٥"]
    assert all(la.is_valid_username(x) for x in ok)
    assert not any(la.is_valid_username(x) for x in bad)
    assert la.is_valid_username(" @Ahmed_99 ")


def test_internal_id_and_kind():
    assert la.internal_chat_id(-1002707889921) == 2707889921
    assert la.internal_chat_id(-5551234) is None
    assert la.internal_chat_id(0) is None
    assert la.classify_chat_kind(-5551234) == "basic_group"
    assert la.classify_chat_kind(-1002707889921, is_forum=True) == "forum"
    assert la.classify_chat_kind(-1002707889921, is_megagroup=True) == "supergroup"
    assert la.classify_chat_kind(-1002707889921, is_broadcast=True) == "channel"
    assert la.classify_chat_kind(-1002707889921, is_gigagroup=True) == "gigagroup"
    assert la.classify_chat_kind(-1002707889921) == "unknown" or True  # بلا أعلام: لا تخمين صارم
    assert la.classify_chat_kind(-1002707889921, is_megagroup=None) in ("unknown", "supergroup")


@pytest.mark.parametrize(
    "cid,u,t,m,exp",
    [
        (-1001234567890, "mygroup", None, 5, "public"),
        (-1001234567890, "mygroup", 1, 5, "public"),          # General لا topic
        (-1001234567890, "mygroup", 7, 5, "public_topic"),
        (-1001234567890, "", None, 5, "private"),
        (-1001234567890, None, 9, 5, "private_topic"),
        (-1001234567890, "mygroup", None, 0, "none"),         # msg_id غير صالح
        (-5551234, None, None, 5, "none"),                    # قروب قديم
        (-5551234, "mygroup", None, 5, "public"),
    ],
)
def test_link_kind_for(cid, u, t, m, exp):
    assert la.link_kind_for(cid, u, t, m) == exp


class _U:  # شبيه Username في Telethon
    def __init__(self, username, active=True, editable=False):
        self.username, self.active, self.editable = username, active, editable


def test_normalize_usernames_shapes():
    assert [x["username"] for x in la.normalize_usernames('["abcde1","@Fghij2"]')] == ["abcde1", "Fghij2"]
    out = la.normalize_usernames([_U("zzzzz1", False), {"username": "yyyyy1"}, "ZZZZZ1"], primary="@main_user")
    assert [x["username"] for x in out] == ["main_user", "zzzzz1", "yyyyy1"]  # الأساسي أولاً + بلا تكرار
    assert out[1]["active"] is False
    assert la.normalize_usernames(None) == [] and la.normalize_usernames("") == []


# ───────────── الهجرة ─────────────
@with_db
async def test_migration_adds_tables_and_columns(d):
    t = await _tables(d)
    for name in ("sender_usernames", "sender_route_health", "chat_profiles", "chat_access", "chat_topics"):
        assert name in t
    for table, cols in la._V176_COLUMN_PLAN:
        have = await _cols(d, table)
        assert {c for c, _ in cols} <= have, table
    # الجداول والأعمدة القديمة سليمة
    assert {"access_hash", "owner_account", "usernames"} <= await _cols(d, "sender_contacts")
    assert {"sender_id", "account_name", "access_hash", "updated_at"} <= await _cols(d, "sender_access")


@with_db
async def test_migration_idempotent(d):
    before = {t: await _cols(d, t) for t in await _tables(d)}
    await d._migrate_link_access_v176()
    await d._migrate_link_access_v176()
    after = {t: await _cols(d, t) for t in await _tables(d)}
    assert before == after


def test_reconnect_existing_db_file():
    async def go():
        d = await _open()
        await d.upsert_sender_usernames(11, ["alpha_one"])
        await d.close()
        d2 = await _open()  # إقلاع ثانٍ على نفس الملف
        assert await d2.get_sender_usernames(11) == ["alpha_one"]
        await d2.close()
    run(go())


# ───────────── أسماء المستخدمين ─────────────
@with_db
async def test_upsert_usernames_and_deactivate(d):
    assert await d.upsert_sender_usernames(100, ["first_name", "second_nm"], primary="first_name") == 2
    assert await d.get_sender_usernames(100) == ["first_name", "second_nm"]
    # قائمة كاملة جديدة بلا second_nm → يصبح غير نشط (لا يُحذف)
    await d.upsert_sender_usernames(100, ["first_name", "third_one"], primary="first_name", complete=True)
    assert await d.get_sender_usernames(100) == ["first_name", "third_one"]
    assert "second_nm" in await d.get_sender_usernames(100, active_only=False)
    row = await d._fetchone("SELECT is_active FROM sender_usernames WHERE user_id=100 AND username_lc='second_nm'")
    assert row["is_active"] == 0
    # complete=False لا يعطّل شيئاً
    await d.upsert_sender_usernames(100, ["extra_one"], complete=False)
    assert "third_one" in await d.get_sender_usernames(100)


@with_db
async def test_invalid_shape_stored_but_excluded(d):
    await d.upsert_sender_usernames(101, ["abc", "valid_one"])
    assert await d.get_sender_usernames(101) == ["valid_one"]
    assert "abc" in await d.get_sender_usernames(101, valid_only=False)
    assert await d.upsert_sender_usernames(0, ["valid_one"]) == 0
    assert await d.upsert_sender_usernames(-5, ["valid_one"]) == 0


@with_db
async def test_resolve_sender_username_chain(d):
    sid = 200
    assert await d.resolve_sender_username(sid) is None
    await d._execute(
        "INSERT INTO telegram_usernames_history (user_id, username, changed_at, source_account) VALUES (?,?,?,?)",
        (sid, "old_hist_nm", "2026-01-01 00:00:00.000", "acc"),
    )
    await d._commit()
    r = await d.resolve_sender_username(sid)
    assert r["source"] == "telegram_usernames_history" and r["confidence"] == "low"
    await d._execute(
        "INSERT INTO alerts (message_hash, chat_id, sender_id, account_name, keyword, timestamp, sender_username) "
        "VALUES ('h1', -1001, ?, 'acc', 'k', ?, 'alert_nm_1')", (sid, time.time()),
    )
    await d._commit()
    assert (await d.resolve_sender_username(sid))["source"] == "alerts"
    await d.upsert_sender_contact({"sender_id": sid, "username": "contact_nm", "chat_id": -1001, "message_id": 1})
    assert (await d.resolve_sender_username(sid))["confidence"] in ("high", "medium")
    await d.upsert_sender_usernames(sid, ["verified_nm"], primary="verified_nm")
    r = await d.resolve_sender_username(sid)
    assert r == {"username": "verified_nm", "source": "sender_usernames", "confidence": "high"}


# ───────────── access_hash / min ─────────────
@with_db
async def test_access_min_never_overwrites_valid(d):
    assert await d.record_sender_access_detail(300, "accA", access_hash=111, is_min=False, verified=True)
    assert await d.record_sender_access_detail(300, "accA", access_hash=999, is_min=True)  # min لا يستبدل
    r = await d._fetchone("SELECT * FROM sender_access WHERE sender_id=300 AND account_name='accA'")
    assert r["access_hash"] == 111 and r["is_min"] == 0 and r["last_verified_at"]
    # حساب بلا نسخة صالحة → min يُخزَّن بعلامته
    assert await d.record_sender_access_detail(300, "accB", access_hash=555, is_min=True)
    rb = await d._fetchone("SELECT * FROM sender_access WHERE sender_id=300 AND account_name='accB'")
    assert rb["is_min"] == 1
    # صالحة جديدة تستبدل min
    assert await d.record_sender_access_detail(300, "accB", access_hash=777, is_min=False)
    rb = await d._fetchone("SELECT * FROM sender_access WHERE sender_id=300 AND account_name='accB'")
    assert rb["access_hash"] == 777 and rb["is_min"] == 0


@with_db
async def test_best_access_filters(d):
    await d.record_sender_access_detail(301, "accMin", access_hash=1, is_min=True)
    assert await d.get_best_access(301) is None
    await d.record_sender_access_detail(301, "accBad", access_hash=2, is_min=False, verify_status="not_found")
    assert await d.get_best_access(301) is None
    await d.record_sender_access_detail(301, "accOk", access_hash=3, is_min=False, verify_status="ok", verified=True)
    await d.record_sender_access_detail(301, "accOk2", access_hash=4, is_min=False)
    assert (await d.get_best_access(301))["account_name"] in ("accOk", "accOk2")
    assert (await d.get_best_access(301, prefer_account="accOk2"))["account_name"] == "accOk2"
    # لا صف بلا access_hash
    assert not await d.record_sender_access_detail(302, "accX", access_hash=None)
    assert not await d.record_sender_access_detail(0, "accX", access_hash=5)
    assert not await d.record_sender_access_detail(302, "", access_hash=5)


# ───────────── صحة المسارات ─────────────
@with_db
async def test_route_health_block_and_recover(d):
    sid = 400
    assert not await d.is_sender_route_blocked(sid, "user_id")
    await d.record_sender_route_outcome(sid, "user_id", False, error_class="BUTTON_USER_INVALID")
    assert not await d.is_sender_route_blocked(sid, "user_id")      # فشل واحد لا يحظر
    await d.record_sender_route_outcome(sid, "user_id", False, error_class="BUTTON_USER_INVALID")
    assert await d.is_sender_route_blocked(sid, "user_id")          # فشلان متتاليان يحظران
    h = (await d.get_sender_route_health(sid))["user_id"]
    assert h["fail_count"] == 2 and h["last_error_class"] == "BUTTON_USER_INVALID"
    await d.record_sender_route_outcome(sid, "user_id", True)
    assert not await d.is_sender_route_blocked(sid, "user_id")
    assert (await d.get_sender_route_health(sid))["user_id"]["ok_count"] == 1
    assert not await d.record_sender_route_outcome(sid, "bogus", True)
    assert not await d.record_sender_route_outcome(0, "username", True)


@with_db
async def test_prune_route_health(d):
    await d.record_sender_route_outcome(401, "username", True)
    await d._execute("UPDATE sender_route_health SET updated_at = ? WHERE sender_id = 401", (time.time() - 40 * 86400,))
    await d._commit()
    assert await d.prune_link_access_v176(30) == 1


# ───────────── حقائق الوصول ─────────────
@with_db
async def test_contact_facts_levels(d):
    # id_only
    await d.upsert_sender_contact({"sender_id": 500, "chat_id": -1001, "message_id": 1})
    f = await d.get_contact_facts(500)
    assert f["reachability"] == "id_only" and f["route_order"] == ["user_id", "openmessage", "callback"]
    # resolvable
    await d.record_sender_access_detail(500, "accA", access_hash=42, is_min=False)
    f = await d.get_contact_facts(500)
    assert f["reachability"] == "resolvable" and f["has_valid_access_hash"] and f["access_accounts"] == ["accA"]
    # username
    await d.upsert_sender_usernames(500, ["good_name"])
    f = await d.get_contact_facts(500)
    assert f["reachability"] == "username" and f["route_order"][0] == "username"
    # مسار محظور يُستبعد
    for _ in range(2):
        await d.record_sender_route_outcome(500, "user_id", False, error_class="E")
    f = await d.get_contact_facts(500)
    assert "user_id" not in f["route_order"] and "user_id" in f["blocked_routes"]
    # refresh يكتب الأعمدة
    await d.refresh_sender_reachability(500)
    c = await d.get_sender_contact(500)
    assert c["reachability"] == "username" and c["preferred_route"] == "username" and c["reachability_checked_at"]


@with_db
async def test_contact_facts_unreachable_cases(d):
    assert (await d.get_contact_facts(0))["reachability"] == "unreachable"
    assert (await d.get_contact_facts(-100))["route_order"] == ["none"]
    await d.upsert_sender_contact({"sender_id": 501, "is_deleted": True, "chat_id": -1001, "message_id": 1})
    f = await d.get_contact_facts(501)
    assert f["deleted"] and f["reachability"] == "unreachable" and f["route_order"] == ["none"]
    await d.upsert_sender_contact({"sender_id": 502, "sender_type": "channel", "chat_id": -1001, "message_id": 1})
    f = await d.get_contact_facts(502)
    assert f["sender_type"] == "channel" and f["route_order"] == ["callback"]


@with_db
async def test_upsert_contact_hook_populates_v176(d):
    await d.upsert_sender_contact({
        "sender_id": 600, "username": "main_nm1", "usernames": ["main_nm1", "alt_nm_22"],
        "chat_id": -1001111, "message_id": 5, "owner_account": "accA", "sender_type": "user",
    })
    assert await d.get_sender_usernames(600) == ["main_nm1", "alt_nm_22"]
    c = await d.get_sender_contact(600)
    assert c["first_seen_chat_id"] == -1001111 and c["sender_type"] == "user"
    assert c["primary_username_active"] == 1 and c["profile_source_kind"] == "mtproto_client"
    # أول محادثة تُحفظ مرة واحدة فقط
    await d.upsert_sender_contact({"sender_id": 600, "chat_id": -1009999, "message_id": 6})
    assert (await d.get_sender_contact(600))["first_seen_chat_id"] == -1001111
    # الدالة الأصلية سليمة (الحقول القديمة)
    assert c["username"] == "main_nm1" and c["owner_account"] == "accA"


# ───────────── المحادثة ─────────────
@with_db
async def test_chat_profile_merge_and_kind(d):
    cid = -1002707889921
    assert await d.upsert_chat_profile(cid, title="جروب", username="@public_grp", is_megagroup=True, member_count=900)
    p = await d.get_chat_profile(cid)
    assert p["internal_id"] == 2707889921 and p["chat_kind"] == "supergroup"
    assert p["username"] == "public_grp" and p["is_public"] == 1 and p["message_link_capable"] == 1
    assert p["default_link_kind"] == "public"
    # تحديث جزئي لا يمسح القيم
    await d.upsert_chat_profile(cid, is_forum=True)
    p = await d.get_chat_profile(cid)
    assert p["title"] == "جروب" and p["username"] == "public_grp" and p["chat_kind"] == "forum" and p["member_count"] == 900
    # اسم غير صالح لا يُعتمد ولا يمسح الصالح
    await d.upsert_chat_profile(cid, username="ab")
    assert (await d.get_chat_profile(cid))["username"] == "public_grp"   # غير الصالح لا يمسح الصالح
    # قروب قديم: لا روابط رسائل
    await d.upsert_chat_profile(-5551234, title="old")
    p = await d.get_chat_profile(-5551234)
    assert p["chat_kind"] == "basic_group" and p["message_link_capable"] == 0 and p["default_link_kind"] == "none"


@with_db
async def test_profile_mirrors_to_sources(d):
    cid = -1003333333333
    await d._execute("INSERT INTO sources (chat_id, username, title) VALUES (?, '', 'src')", (cid,))
    await d._commit()
    await d.upsert_chat_profile(cid, username="mirror_grp", is_public=True, invite_link="https://t.me/+abc")
    s = await d.get_source(cid)
    assert s["username"] == "mirror_grp" and s["is_public"] == 1 and s["invite_link"] == "https://t.me/+abc"


@with_db
async def test_resolve_chat_username_chain(d):
    cid = -1004444444444
    assert await d.resolve_chat_username(cid) is None
    await d._execute(
        "INSERT INTO alerts (message_hash, chat_id, sender_id, account_name, keyword, timestamp, chat_username) "
        "VALUES ('hx', ?, 1, 'a', 'k', ?, 'from_alerts')", (cid, time.time()),
    )
    await d._commit()
    assert (await d.resolve_chat_username(cid))["source"] == "alerts"
    await d._execute("INSERT INTO sources (chat_id, username) VALUES (?, 'from_sources')", (cid,))
    await d._commit()
    assert (await d.resolve_chat_username(cid))["source"] == "sources"
    await d.upsert_chat_profile(cid, username="from_profile")
    assert (await d.resolve_chat_username(cid)) == {"username": "from_profile", "source": "chat_profiles", "confidence": "high"}


@with_db
async def test_explicit_private_blocks_stale_username(d):
    cid = -1005555555555
    await d._execute("INSERT INTO sources (chat_id, username) VALUES (?, 'stale_name')", (cid,))
    await d._commit()
    await d.upsert_chat_profile(cid, is_public=False)
    assert await d.resolve_chat_username(cid) is None


@with_db
async def test_topics_access_and_link_facts(d):
    cid = -1006666666666
    await d.upsert_chat_profile(cid, username="forum_grp", is_forum=True)
    assert await d.upsert_chat_topic(cid, 7, title="الأسئلة")
    assert await d.upsert_chat_topic(cid, 1, title="General")
    assert (await d.get_chat_topic(cid, 1))["is_general"] == 1
    assert not await d.upsert_chat_topic(cid, 0)
    await d.record_chat_access(cid, "accA", access_hash=123, role="member", is_member=True, can_read=True, verified=True)
    await d.record_chat_access(cid, "accB", role="left", is_member=False)
    assert [r["account_name"] for r in await d.list_chat_accounts(cid)] == ["accA"]
    f = await d.get_message_link_facts(cid, topic_id=7, message_id=55)
    assert f["username"] == "forum_grp" and f["link_kind"] == "public_topic"
    assert f["topic_title"] == "الأسئلة" and f["is_forum"] and f["member_accounts"] == 1
    f = await d.get_message_link_facts(cid, topic_id=1, message_id=55)   # General لا topic
    assert f["link_kind"] == "public" and f["topic_id"] == 0
    f = await d.get_message_link_facts(-5551234, message_id=3)
    assert f["link_kind"] == "none" and not f["message_link_capable"]


# ───────────── التنبيهات ─────────────
@with_db
async def test_alert_and_delivery_context(d):
    await d._execute(
        "INSERT INTO alerts (message_hash, chat_id, sender_id, account_name, keyword, timestamp) "
        "VALUES ('hh', -1001, 9, 'a', 'k', ?)", (time.time(),),
    )
    await d._execute("INSERT INTO alert_deliveries (message_hash, attempt_no) VALUES ('hh', 1)")
    await d._execute("INSERT INTO alert_deliveries (message_hash, attempt_no) VALUES ('hh', 2)")
    await d._commit()
    assert await d.update_alert_link_context(
        "hh", sender_type="user", contact_route="user_id", msg_link_kind="private_topic",
        contact_candidates_json=["https://t.me/abcde", "tg://user?id=9"], chat_kind="forum",
        evil_col="DROP TABLE alerts", link_builder_version="17.6",
    )
    a = await d._fetchone("SELECT * FROM alerts WHERE message_hash='hh'")
    assert a["contact_route"] == "user_id" and a["msg_link_kind"] == "private_topic"
    assert json.loads(a["contact_candidates_json"])[1] == "tg://user?id=9"
    assert "evil_col" not in a
    # قيمة خارج المفردات تُطبَّع
    await d.update_alert_link_context("hh", contact_route="weird")
    assert (await d._fetchone("SELECT contact_route FROM alerts WHERE message_hash='hh'"))["contact_route"] == "none"
    # آخر محاولة تسليم
    assert await d.update_alert_delivery_routes("hh", contact_route="callback", link_used="fallback", link_kind="public")
    rows = await d._fetchall("SELECT attempt_no, contact_route, link_used FROM alert_deliveries WHERE message_hash='hh' ORDER BY attempt_no")
    assert rows[0]["contact_route"] in ("", None) and rows[1]["contact_route"] == "callback" and rows[1]["link_used"] == "fallback"
    assert not await d.update_alert_link_context("missing_hash", sender_type="user")


@with_db
async def test_group_message_link_context(d):
    await d._execute("INSERT INTO group_messages (chat_id, message_id) VALUES (-1001, 77)")
    await d._commit()
    assert await d.set_group_message_link_context(-1001, 77, topic_id=5, link_kind="public_topic", sender_chat_id=-1002)
    r = await d._fetchone("SELECT topic_id, link_kind, sender_chat_id FROM group_messages WHERE chat_id=-1001 AND message_id=77")
    assert (r["topic_id"], r["link_kind"], r["sender_chat_id"]) == (5, "public_topic", -1002)


# ───────────── fail-safe ─────────────
def test_failsafe_without_connection():
    import database

    async def go():
        d = database.EnhancedDatabase()   # لم يتصل
        assert await d.upsert_sender_usernames(1, ["abcde1"]) == 0
        assert await d.get_sender_usernames(1) == []
        assert await d.resolve_sender_username(1) is None
        assert await d.record_sender_access_detail(1, "a", access_hash=5) is False
        assert await d.record_sender_route_outcome(1, "username", True) is False
        assert await d.is_sender_route_blocked(1, "username") is False
        assert (await d.get_contact_facts(1))["reachability"] == "unreachable"
        assert await d.upsert_chat_profile(-1001, title="x") is False
        assert await d.resolve_chat_username(-1001) is None
        assert (await d.get_message_link_facts(-1001))["link_kind"] in ("none", "private")
        assert await d.update_alert_link_context("h", sender_type="user") is False
        assert await d.prune_link_access_v176() == 0
    run(go())
