"""اختبارات المرحلة 2 — بوابة المشرفين الحية (admin_gate v17.3.0).

الحالات المطلوبة في المواصفة: مشرف حقيقي، عضو عادي، مالك القناة،
خطأ Telegram API، انتهاء المهلة، صلاحية الكاش، إعادة الفحص بعد 45 ثانية.
كلها بعميل Telethon مُحاكى (بلا شبكة) — الفحص الحي نفسه (get_permissions).
"""

import asyncio

import pytest

from telethon.tl.types import (
    ChannelParticipant,
    ChannelParticipantAdmin,
    ChannelParticipantCreator,
)

from admin_gate import (
    ADMIN_CACHE_TTL_S,
    ADMIN_CHECK_TIMEOUT_S,
    is_live_group_admin,
    reset_admin_gate_cache,
)


class _FakePermissions:
    def __init__(self, participant) -> None:
        self.participant = participant


class _FakeClient:
    """عميل Telethon مُحاكى — يستدعي get_permissions فعلياً عبر await،
    ويعيد أنواع TL الحقيقية (فحص isinstance الحقيقي لا اسم مُختلق)."""

    def __init__(self, behavior: str = "member", delay: float = 0.0) -> None:
        self.behavior = behavior
        self.delay = delay
        self.calls = 0

    def _participant(self):
        if self.behavior == "admin":
            return ChannelParticipantAdmin(
                user_id=1, promoted_by=1, date=None, admin_rights=None)
        if self.behavior == "creator":
            return ChannelParticipantCreator(user_id=1, admin_rights=None)
        if self.behavior == "member":
            return ChannelParticipant(user_id=1, date=None)
        return None

    async def get_permissions(self, target_chat_id, user_id):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.behavior == "api_error":
            raise RuntimeError("CHANNEL_INVALID (simulated Telegram API error)")
        if self.behavior == "slow":
            raise asyncio.TimeoutError()
        if self.behavior in ("admin", "creator", "member", "not_participant"):
            return _FakePermissions(self._participant())
        raise RuntimeError(f"unknown behavior {self.behavior}")


@pytest.fixture(autouse=True)
def _clean_cache():
    reset_admin_gate_cache()
    yield
    reset_admin_gate_cache()


async def test_real_admin_allowed():
    """مشرف حقيقي → True."""
    client = _FakeClient("admin")
    assert await is_live_group_admin(client, -1002707889921, 8131176720) is True
    assert client.calls == 1


async def test_channel_owner_allowed():
    """مالك القناة (creator) → True."""
    client = _FakeClient("creator")
    assert await is_live_group_admin(client, -1002707889921, 8131176720) is True


async def test_regular_member_denied():
    """عضو عادي → False (لا قائمة ولا ردود)."""
    client = _FakeClient("member")
    assert await is_live_group_admin(client, -1002707889921, 111222333) is False


async def test_not_participant_denied():
    """غير عضو → False."""
    client = _FakeClient("not_participant")
    assert await is_live_group_admin(client, -1002707889921, 999) is False


async def test_api_error_denied_and_not_cached():
    """خطأ Telegram API → False مع تحذير، ولا يُخزَّن في الكاش."""
    client = _FakeClient("api_error")
    assert await is_live_group_admin(client, -1002707889921, 777) is False
    # الخطأ العابر لا يُخزَّن — الفحص التالي يحاول مجدداً (نجاح بعد شفاء)
    client.behavior = "admin"
    assert await is_live_group_admin(client, -1002707889921, 777) is True


async def test_timeout_denied_within_3s():
    """انتهاء المهلة → False خلال ≤3s + هامش صغير (بلا تعليق)."""
    client = _FakeClient("slow", delay=0.0)  # يرفع TimeoutError فوراً
    assert await is_live_group_admin(client, -1002707889921, 555) is False

    # مهلة حقيقية عبر تأخير أطول من السقف
    slow_client = _FakeClient("admin", delay=ADMIN_CHECK_TIMEOUT_S + 2.0)
    import time
    t0 = time.monotonic()
    assert await is_live_group_admin(slow_client, -1002707889921, 556) is False
    elapsed = time.monotonic() - t0
    assert elapsed < ADMIN_CHECK_TIMEOUT_S + 0.5, "المهلة تجاوزت 3 ثوانٍ"
    assert slow_client.calls == 1


async def test_cache_hits_within_45s():
    """صلاحية الكاش: النتيجة تُخزَّن 45 ثانية — الضغط المتكرر لا يعيد الفحص."""
    client = _FakeClient("admin")
    assert await is_live_group_admin(client, -1002707889921, 8131176720) is True
    assert await is_live_group_admin(client, -1002707889921, 8131176720) is True
    assert await is_live_group_admin(client, -1002707889921, 8131176720) is True
    assert client.calls == 1, "الكاش لم يمنع إعادة الفحص"


async def test_cache_ttl_expiry_recheck():
    """إعادة الفحص بعد انتهاء 45 ثانية — حتمياً عبر تقديم طابع الكاش."""
    client = _FakeClient("member")
    key = (-1002707889921, 222333)
    assert await is_live_group_admin(client, -1002707889921, 222333) is False
    assert client.calls == 1

    # نجمّد الكاش بمنتهٍ الصلاحية يدوياً (بدل انتظار 45s فعلي)
    import admin_gate
    admin_gate._ADMIN_CACHE[key] = (
        __import__("time").monotonic() - ADMIN_CACHE_TTL_S - 0.1, False
    )
    client.behavior = "admin"
    assert await is_live_group_admin(client, -1002707889921, 222333) is True
    assert client.calls == 2, "لم يُعد الفحص بعد انتهاء TTL"


async def test_cache_per_chat_user_pair():
    """الكاش لكل زوج (chat,user) — زوج مختلف = فحص مستقل."""
    client = _FakeClient("admin")
    assert await is_live_group_admin(client, -1002707889921, 8131176720) is True
    assert await is_live_group_admin(client, -1009999999999, 8131176720) is True
    assert await is_live_group_admin(client, -1002707889921, 111) is True
    assert client.calls == 3


async def test_invalid_inputs_denied():
    """مدخلات غير صالحة → رفض فوري بلا استدعاء تيليجرام."""
    client = _FakeClient("admin")
    assert await is_live_group_admin(client, 0, 8131176720) is False
    assert await is_live_group_admin(client, -1002707889921, 0) is False
    assert await is_live_group_admin(client, -1002707889921, None) is False
    assert await is_live_group_admin(None, -1002707889921, 8131176720) is False
    assert await is_live_group_admin(client, "not-a-number", 8131176720) is False
    assert client.calls == 0
