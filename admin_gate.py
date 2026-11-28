#!/usr/bin/env python3
"""
admin_gate.py — v17.3.0 بوابة المشرفين الحية (زر «رد»).

المرحلة 2 من مواصفة «تفعيل نظام أزرار التنبيهات والردود الإدارية»:

is_live_group_admin(client, target_chat_id, user_id) -> bool

الضوابط المنفذة حرفياً:
  * التحقق من صلاحية المستخدم داخل القناة/المجموعة المستهدفة التي تستقبل
    التنبيهات حصراً — لا تُستخدم المجموعة المصدر مرجعاً للصلاحيات أبداً.
  * التحقق الحي من Telegram عبر Telethon (get_permissions) — لا قائمة
    مشرفين ثابتة ولا مصادر مخزنة.
  * السماح للمالك (creator) والمشرفين (admin) فقط؛ رفض الأعضاء العاديين
    وغير الأعضاء.
  * Cache لمدة 45 ثانية لكل زوج (target_chat_id, user_id) — يخزّن النتيجة
    (صواباً كانت أو خطأً) ويُعاد الفحص الفعلي بعد انتهاء 45 ثانية.
  * Timeout لا يتجاوز 3 ثوانٍ — asyncio.wait_for حصراً.
  * عند الخطأ أو انتهاء المهلة: إرجاع False مع تسجيل تحذير واضح —
    الرفض هو السلوك الآمن (لا قوائم تُعرض على مجهول).
  * سقف الكاش bounded (LRU بسيط) — لا نمو بلا حدود.

فشل-آمن: أي خلل = رفض لا يرفع استثناءً — فشل بوابة المشرفين يؤثر على
ميزة الرد وحدها ولا يمس إرسال التنبيهات الحالية إطلاقاً.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Tuple

from loguru import logger

try:
    from telethon.tl.types import (
        ChannelParticipantAdmin,
        ChannelParticipantCreator,
        ChatParticipantAdmin,
        ChatParticipantCreator,
    )
    _PARTICIPANT_ADMIN_TYPES = (
        ChannelParticipantAdmin,
        ChannelParticipantCreator,
        ChatParticipantAdmin,
        ChatParticipantCreator,
    )
except Exception:  # pragma: no cover — Telethon غير متاح في بيئة نادرة
    _PARTICIPANT_ADMIN_TYPES = ()

__version__ = "17.3.0"

# ── الضوابط الحرفية من المواصفة ──
ADMIN_CACHE_TTL_S = 45.0     # Cache لمدة 45 ثانية لكل زوج
ADMIN_CHECK_TIMEOUT_S = 3.0  # Timeout لا يتجاوز 3 ثوانٍ
_ADMIN_CACHE_MAX = 2048      # سقف الكاش (LRU بسيط — لا نمو حر)

# cache[(target_chat_id, user_id)] = (monotonic_ts, is_admin_result)
_ADMIN_CACHE: Dict[Tuple[int, int], Tuple[float, bool]] = {}


def reset_admin_gate_cache() -> None:
    """تصفير الكاش — للاختبارات وإعادة الفحص القسري."""
    _ADMIN_CACHE.clear()


def _cache_get(key: Tuple[int, int]) -> Tuple[bool, bool]:
    """يعيد (found, is_admin) — انتهاء TTL يعني غير موجود."""
    hit = _ADMIN_CACHE.get(key)
    if hit is None:
        return False, False
    ts, result = hit
    if (time.monotonic() - ts) >= ADMIN_CACHE_TTL_S:
        _ADMIN_CACHE.pop(key, None)
        return False, False
    return True, result


def _cache_put(key: Tuple[int, int], result: bool) -> None:
    """تخزين النتيجة مع إخلاء الأقدم عند بلوغ السقف."""
    if len(_ADMIN_CACHE) >= _ADMIN_CACHE_MAX:
        try:
            oldest = min(_ADMIN_CACHE.items(), key=lambda kv: kv[1][0])[0]
            _ADMIN_CACHE.pop(oldest, None)
        except Exception:
            _ADMIN_CACHE.clear()
    _ADMIN_CACHE[key] = (time.monotonic(), bool(result))


def _is_admin_participant(participant: Any) -> bool:
    """participant من تيليجرام → هل هو مالك أو مشرف؟ (بلا قوائم ثابتة).

    فحص مزدوج: isinstance مع أنواع Telethon الحالية + الاسم كاحتياط —
    صمود ضد إعادة هيكلة طبقة TL في إصدارات Telethon المستقبلية (نمط
    موثق سلفاً في alert_ui.py: KeyboardButton* → KeyboardInlineButton).
    """
    if participant is None:
        return False
    if _PARTICIPANT_ADMIN_TYPES and isinstance(participant, _PARTICIPANT_ADMIN_TYPES):
        return True
    try:
        name = type(participant).__name__
    except Exception:
        return False
    return name in (
        "ChannelParticipantAdmin",
        "ChannelParticipantCreator",
        "ChatParticipantAdmin",
        "ChatParticipantCreator",
    )


async def is_live_group_admin(client: Any, target_chat_id: Any, user_id: Any) -> bool:
    """فحص حي: هل المستخدم مالك/مشرف في المحادثة المستهدفة للتنبيهات؟

    client = عميل Telethon حي (بوت التنبيهات AlertBotClient — عضو/أدمن في
    القناة الهدف). target_chat_id = القناة/المجموعة المستهدفة التي تستقبل
    التنبيهات (CFG.TARGET_GROUP_ID) — ليس المجموعة المصدر أبداً.

    يعيد True فقط لـ creator/admin، وFalse للأعضاء العاديين/غير الأعضاء/
    الأخطاء/المهلات. لا يرفع استثناءً أبداً.
    """
    try:
        tid = int(target_chat_id or 0)
        uid = int(user_id or 0)
    except (TypeError, ValueError):
        logger.warning("[ADMIN_GATE] ids غير رقمية — رفض (safe default)")
        return False
    if not tid or uid <= 0:
        logger.warning("[ADMIN_GATE] target/user غائب — رفض (safe default)")
        return False
    if client is None:
        logger.warning("[ADMIN_GATE] لا عميل Telethon — رفض (safe default)")
        return False

    key = (tid, uid)
    found, cached = _cache_get(key)
    if found:
        return cached

    result = False
    try:
        # get_permissions يغطي القنوات/السوبرغروبات والمجموعات الأساسية معاً
        # ويعيد ChatPermissions مع participant — الفحص من النوع الفعلي.
        permissions = await asyncio.wait_for(
            client.get_permissions(tid, uid), timeout=ADMIN_CHECK_TIMEOUT_S
        )
        participant = getattr(permissions, "participant", None)
        result = _is_admin_participant(participant)
        _cache_put(key, result)
        logger.debug(
            f"[ADMIN_GATE] live check chat={tid} user={uid} → "
            f"{'admin' if result else 'not_admin'} "
            f"({type(participant).__name__ if participant is not None else 'none'})"
        )
    except asyncio.TimeoutError:
        logger.warning(
            f"[ADMIN_GATE] live check TIMEOUT (>{ADMIN_CHECK_TIMEOUT_S}s) "
            f"chat={tid} user={uid} — رفض (safe default)"
        )
        # المهلة لا تُخزَّن في الكاش — الضغطة التالية تحاول مجدداً
    except Exception as e:
        logger.warning(
            f"[ADMIN_GATE] live check ERROR {type(e).__name__} chat={tid} "
            f"user={uid} — رفض (safe default)"
        )
        # خطأ Telegram API (غير متوقع) لا يُخزَّن — فشل عابر لا يستحق 45s رفضاً
    return result
