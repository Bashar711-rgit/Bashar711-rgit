#!/usr/bin/env python3
"""
reply_buttons.py — v17.3.0 نظام الردود الإدارية (زر «رد») — الهاندلرات.

المرحلة 3 من مواصفة «تفعيل نظام أزرار التنبيهات والردود الإدارية»:

هاندلر Callback مستقل تماماً (لا يلمس «^copy_» ولا أي هاندلر قائم):

    rdy:<hash>            فتح قائمة الردود (مشرفون فقط)
    rdp:<hash>:<page>     تغيير الصفحة
    rdt:<hash>:<tid>      اختيار الرد وإرساله لصاحب الرسالة في الخاص
    rdb:<hash>            رجوع (استعادة أزرار التنبيه الأصلية)
    rdc:<hash>            إلغاء (إغلاق القائمة واستعادة الأزرار الأصلية)

الصيغة الفعلية للـcallback — نتيجة تدقيق المرحلة صفر (موثقة):
    alert_id (alerts.id) يولد بعد الإرسال، فلا يمكن إدراجه في callback
    قبل الإرسال؛ المفتاح الفريد الثابت المتاح قبل الإرسال هو message_hash
    (32 hex) — كل الأنماط ضمن حد تيليجرام 64 بايت:
      rdy:<hash>=36B | rdp:<hash>:<page>≤38B | rdt:<hash>:<tid>≤44B |
      rdb:<hash>=36B | rdc:<hash>=36B

القواعد المنفذة حرفياً:
  * المشرفون المعتمدون فقط (فحص حي admin_gate عند كل ضغطة — 45s cache
    حسب المواصفة §2)؛ العضو العادي يرى «هذا خاص بالمشرفين» بمنبثقة،
    لا تُعرض له الردود أو محتوياتها، ويُسجل denied.
  * لا يُرسل الرد إلى المجموعة المصدر أو قناة التنبيهات — الخاص فقط.
  * لا يُرسل أي رد دون اختيار المشرف لعبارة محددة.
  * الردود تُقرأ من PostgreSQL عند كل فتح/صفحة (بلا كاش) — تعديلات
    اللوحة تظهر في الضغطة التالية دون إعادة تشغيل.
  * اختيار العبارة: إعادة فحص المشرف → السياق → قفل Pending (ذاكرة +
    قاعدة) → سجل pending → إرسال عبر حساب owner_account (قاعدة
    reply_fix.py: الحساب الذي استقبل الرسالة الأصلية) → تحديث السجل
    إلى sent/failed → تأكيد منبثق بعد نجاح فعلي فقط.
  * المستلم يُحدد بـ sender_id حصراً (لا username).
  * FloodWait <10s → انتظار فعلي + محاولة إضافية واحدة؛ ≥10s → فشل
    مسجل بالسبب. UserPrivacyRestrictedError → فشل بتوضيح السبب.
  * غياب PostgreSQL → تعطيل الرد فقط (التنبيهات تعمل كما هي).
  * الضغط المزدوج المتزامن → إرسال واحد فقط (قفل asyncio لكل تنبيه).
  * لا تسجيل أسرار/أسماء مستخدمين حساسة في اللوج — معرفات وحالات فقط.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from loguru import logger

# ── أخطاء تيليجرام المحمية (نمط reply_fix/alert_bot — فشل قديم يتجاوز) ──
try:
    from telethon.errors import (
        FloodWaitError,
        UserIsBlockedError,
        UserPrivacyRestrictedError,
    )
    _TG_ERRORS = True
except Exception:  # pragma: no cover
    FloodWaitError = UserIsBlockedError = UserPrivacyRestrictedError = None  # type: ignore[assignment]
    _TG_ERRORS = False

try:
    from telethon.tl.types import (
        InputUser,
        ReplyInlineMarkup,
    )
    try:  # Telethon ≥ 1.45 — طبقة الأزرار المُعاد هيكلتها
        from telethon.tl.types import (
            InlineButtonTypeCallback,
            InlineButtonTypeUrl,
            KeyboardInlineButton,
            KeyboardInlineButtonRow,
        )

        def _mk_url_button(text: str, url: str) -> Any:
            return KeyboardInlineButton(text, type=InlineButtonTypeUrl(url=url))

        def _mk_callback_button(text: str, payload: bytes) -> Any:
            return KeyboardInlineButton(
                text, type=InlineButtonTypeCallback(data=payload))

        def _mk_row(buttons: List[Any]) -> Any:
            return KeyboardInlineButtonRow(buttons=buttons)
    except ImportError:  # أجيال Telethon الأقدم
        from telethon.tl.types import (  # type: ignore[no-redef]
            KeyboardButtonCallback,
            KeyboardButtonRow,
            KeyboardButtonUrl,
        )

        def _mk_url_button(text: str, url: str) -> Any:
            return KeyboardButtonUrl(text, url)

        def _mk_callback_button(text: str, payload: bytes) -> Any:
            return KeyboardButtonCallback(text, payload)

        def _mk_row(buttons: List[Any]) -> Any:
            return KeyboardButtonRow(buttons)
    _TL_AVAILABLE = True
except Exception:  # pragma: no cover — Telethon غير متاح
    InputUser = ReplyInlineMarkup = None  # type: ignore[assignment]
    _TL_AVAILABLE = False

# ── وحدات المشروع ──
from admin_gate import is_live_group_admin  # noqa: E402

__version__ = "17.3.0"

# ── ثوابت الواجهة (المواصفة §2) ──
BTN_REPLY = "رد"
DENIED_TEXT = "هذا خاص بالمشرفين"
PAGE_SIZE = 6                       # 6 عبارات في الصفحة
MENU_LABEL_MAX = 28                 # سقف نص زر العبارة (وضوح RTL في العمودين)
MENU_NAV_PREV = "السابق ⬅️"
MENU_NAV_NEXT = "التالي ➡️"
MENU_BACK = "رجوع"
MENU_CANCEL = "إلغاء"
SENT_TEXT = "✅ تم إرسال الرد"
LOCKED_TEXT = "⏳ هذا التنبيه قيد المعالجة الآن"
NO_TEMPLATES_TEXT = "لا توجد ردود جاهزة حالياً"
NO_CONTEXT_TEXT = "السياق غير متوفر لهذا التنبيه"

# بادئات الـcallback (المواصفة §3) — تحمل message_hash بدل alert_id
CB_OPEN = "rdy:"
CB_PAGE = "rdp:"
CB_PICK = "rdt:"
CB_BACK = "rdb:"
CB_CANCEL = "rdc:"

_TG_URL = "https://t.me/"
_MAX_LOCKS = 256                    # سقف أقفال الضغط المتزامن (LRU بسيط)


def build_open_callback(message_hash: str) -> str:
    """بيانات زر «رد» — تُبنى مرة واحدة عند إرفاق الزر بالتنبيه."""
    return f"{CB_OPEN}{str(message_hash or '').strip()}"


def parse_reply_callback(data: Any) -> Optional[Tuple[str, str, Optional[int]]]:
    """تحليل بيانات callback إلى (نوع, message_hash, معامل رقمي أو None).

    يعيد None لأي صيغة غير معروفة/غير آمنة (حارس مدخلات — لا وهم).
    الحد الصارم 64 بايت هو حد تيليجرام نفسه؛ أي زر أطول لا يمكن أن
    يصل أصلاً — الرفض هنا حماية مزدوجة.
    """
    try:
        raw = data if isinstance(data, bytes) else str(data or "").encode()
        text = raw.decode("utf-8", "ignore").strip()
        if not text or len(raw) > 64:
            return None
        parts = text.split(":")
        if len(parts) < 2:
            return None
        kind = parts[0]
        if kind not in ("rdy", "rdp", "rdt", "rdb", "rdc"):
            return None
        mh = parts[1].strip()
        # msg_hash حصراً: hex صغير (fast_hash = blake2b hexdigest) — أي شكل
        # آخر (حروف/طول شاذ) = صيغة مُختلقة → رفض صامت
        if (not mh or not all(c in "0123456789abcdef" for c in mh.lower())
                or not mh.islower() or len(mh) < 16):
            return None
        extra: Optional[int] = None
        if kind in ("rdp", "rdt"):
            if len(parts) != 3 or not parts[2].isdigit():
                return None
            extra = int(parts[2])
        elif len(parts) != 2:
            return None  # rdy/rdb/rdc حصراً: بادئة + hash — لا أجزاء زائدة
        return kind, mh, extra
    except Exception:
        return None


class ReplyMenuHandler:
    """منفّذ القائمة والإرسال — بلا حالة عالمية، فشل-آمن، مستقل كلياً.

    db               = EnhancedDatabase (دوال الردود فشل-آمنة).
    admin_client_get = callable يعيد عميل Telethon الحي للفحص (بوت التنبيهات
                       — عضو/أدمن في القناة المستهدفة) أو None.
    client_resolver  = callable(account_name|None) يعيد عميل حساب مستخدم حي
                       للإرسال الخاص (owner_account أولاً ثم أي حساب متصل).
    """

    def __init__(
        self,
        db: Any,
        admin_client_get: Optional[Callable[[], Any]] = None,
        client_resolver: Optional[Callable[[Optional[str]], Any]] = None,
        target_chat_id: Any = 0,
    ) -> None:
        self.db = db
        self._admin_client_get = admin_client_get
        self._client_resolver = client_resolver
        # القناة المستهدفة للتنبيهات — بوابة المحادثة ترفض أي ضغطة خارجها
        try:
            self.target_chat_id = int(target_chat_id) if target_chat_id else 0
        except (TypeError, ValueError):
            self.target_chat_id = 0
        # قفل لكل message_hash — الضغط المتزامن يتسلسل (إرسال واحد)
        self._locks: Dict[str, asyncio.Lock] = {}
        self._locks_order: List[str] = []
        # منع فتح القائمة على محادثة غير القناة المستهدفة (نمط F-26 في copy_)
        self._same_chat: Optional[Callable[[Any, Any], bool]] = None

    # ── التوصيل (من alert_ui/main) ──
    def set_admin_client_getter(self, getter: Callable[[], Any]) -> None:
        self._admin_client_get = getter

    def set_client_resolver(self, resolver: Callable[[Optional[str]], Any]) -> None:
        self._client_resolver = resolver

    def set_same_chat_checker(self, checker: Callable[[Any, Any], bool]) -> None:
        self._same_chat = checker

    def _lock_for(self, mh: str) -> asyncio.Lock:
        """قفل bounded لكل تنبيه — الضغط المتزامن ينتظر (إرسال واحد)."""
        lock = self._locks.get(mh)
        if lock is None:
            if len(self._locks) >= _MAX_LOCKS:
                try:
                    oldest = self._locks_order.pop(0)
                    self._locks.pop(oldest, None)
                except Exception:
                    self._locks.clear()
            lock = asyncio.Lock()
            self._locks[mh] = lock
            self._locks_order.append(mh)
        return lock

    # ── بوابة المحادثة (F-26: لا محتوى من محادثة غير القناة المستهدفة) ──
    def _chat_ok(self, event: Any, target_chat_id: Any) -> bool:
        if self._same_chat is None:
            return True  # لا فاحص مُوصَّل — السلوك الافتراضي متسامح (اختبارات)
        try:
            return bool(self._same_chat(event.chat_id, target_chat_id))
        except Exception:
            return False

    # ── نقطة الدخول الوحيدة من الهاندلر ──
    async def handle_callback(self, event: Any) -> None:
        try:
            parsed = parse_reply_callback(getattr(event, "data", None))
            if parsed is None:
                return  # صيغة غريبة — لا رد ولا محتوى
            kind, mh, extra = parsed

            if not self._chat_ok(event, self.target_chat_id):
                # محادثة غير متوقعة — رفض عام بلا أي محتوى (نمط copy_ F-26)
                logger.warning(
                    f"[RD] callback from UNEXPECTED chat "
                    f"(chat_id={getattr(event, 'chat_id', '?')}) — denied"
                )
                await self._answer(event, "غير متاح هنا")
                return

            if kind == "rdy":
                await self._open_menu(event, mh)
            elif kind == "rdp":
                await self._open_menu(event, mh, page=int(extra or 0))
            elif kind == "rdt":
                await self._pick(event, mh, int(extra or 0))
            elif kind in ("rdb", "rdc"):
                await self._restore_alert(event, mh, cancelled=(kind == "rdc"))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"[RD] callback handler error: {type(e).__name__}: {str(e)[:120]}")
            await self._answer(event, "حدث خطأ، حاول مجدداً")

    async def _answer(self, event: Any, text: str, alert: bool = True) -> None:
        try:
            await event.answer(str(text)[:200], alert=alert)
        except Exception as e:
            logger.debug(f"[RD] answer skipped: {type(e).__name__}")

    async def _edit(self, event: Any, rows: List[List[Dict[str, str]]]) -> bool:
        """تعديل أزرار الرسالة (النص يبقى كما هو) — النجاح فقط يبدل القائمة."""
        if not _TL_AVAILABLE or ReplyInlineMarkup is None:
            return False
        try:
            tl_rows = []
            for row in rows:
                tl_btns = []
                for b in row:
                    text = str(b.get("text") or "").strip()
                    if not text:
                        continue
                    url = str(b.get("url") or "").strip()
                    if url:
                        tl_btns.append(_mk_url_button(text, url))
                    elif b.get("callback_data"):
                        payload = str(b["callback_data"]).encode()[:64]
                        tl_btns.append(_mk_callback_button(text, payload))
                if tl_btns:
                    tl_rows.append(_mk_row(tl_btns))
            if not tl_rows:
                return False
            await event.edit(buttons=ReplyInlineMarkup(rows=tl_rows))
            return True
        except Exception as e:
            logger.debug(f"[RD] menu edit skipped: {type(e).__name__}: {str(e)[:80]}")
            return False

    # ── قراءة السياق (PostgreSQL عند كل ضغطة — بلا كاش) ──
    async def _context(self, mh: str) -> Optional[Dict[str, Any]]:
        try:
            return await self.db.get_alert_reply_context(mh)
        except Exception as e:
            logger.warning(f"[RD] context read failed ({type(e).__name__}) — الرد معطل")
            return None

    # ── بناء أزرار التنبيه الأصلية من السياق (استعادة رجوع/إلغاء) ──
    def _original_alert_rows(self, ctx: Dict[str, Any], mh: str) -> List[List[Dict[str, str]]]:
        """الصف الأصلي [مراسلة][جروب][رد] يعاد بناؤه من سياق التنبيه نفسه —
        منطق مطابق لبناء alert_bot (username → tg://user → مراسلة؛
        t.me/c/{inner} للمجموعات الخاصة)."""
        row: List[Dict[str, str]] = []
        try:
            username = str(ctx.get("sender_username") or "").strip().lstrip("@")
            sender_id = int(ctx.get("sender_id") or 0)
            chat_id = int(ctx.get("source_chat_id") or 0)
            msg_id = int(ctx.get("source_message_id") or 0)
        except Exception:
            return []

        if username:
            row.append({"text": f"@{username}", "url": f"{_TG_URL}{username}"})
        elif sender_id > 0:
            row.append({"text": "مراسلة", "url": f"tg://user?id={sender_id}"})

        inner = str(chat_id)
        if inner.startswith("-100") and len(inner) > 4 and inner[4:].isdigit():
            group_url = f"{_TG_URL}c/{inner[4:]}"
            if msg_id > 0:
                group_url = f"{group_url}/{msg_id}"
            row.append({"text": "جروب", "url": group_url})

        row.append({"text": BTN_REPLY, "callback_data": build_open_callback(mh)})
        return [row] if row else []

    # ── بناء قائمة الردود ──
    def _render_menu(
        self,
        mh: str,
        templates: List[Dict[str, Any]],
        page: int,
    ) -> Tuple[List[List[Dict[str, str]]], int, int]:
        """قائمة صفحات: 6 عبارات + تنقل + رجوع/إلغاء — القراءة من PG حصراً."""
        total = len(templates)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(max(0, page), pages - 1)
        chunk = templates[page * PAGE_SIZE: (page + 1) * PAGE_SIZE]

        # عمودان × 3 صفوف — ترتيب القراءة RTL طبيعي
        grid: List[List[Dict[str, str]]] = [[], [], []]
        for i, tpl in enumerate(chunk):
            label = str(tpl.get("text") or "").strip().split("\n", 1)[0]
            if len(label) > MENU_LABEL_MAX:
                label = label[: MENU_LABEL_MAX - 1].rstrip() + "…"
            if not label:
                label = f"رد {tpl.get('id')}"
            tid = int(tpl.get("id") or 0)
            grid[i % 3].append({"text": label, "callback_data": f"rdt:{mh}:{tid}"})
        rows = [r for r in grid if r]

        nav: List[Dict[str, str]] = []
        if page > 0:
            nav.append({"text": MENU_NAV_PREV, "callback_data": f"rdp:{mh}:{page - 1}"})
        if page < pages - 1:
            nav.append({"text": MENU_NAV_NEXT, "callback_data": f"rdp:{mh}:{page + 1}"})
        if nav:
            rows.append(nav)

        rows.append([
            {"text": MENU_BACK, "callback_data": f"rdb:{mh}"},
            {"text": MENU_CANCEL, "callback_data": f"rdc:{mh}"},
        ])
        return rows, page, pages

    # ── فتح القائمة (rdy / rdp) ──
    async def _open_menu(self, event: Any, mh: str, page: int = 0) -> None:
        user_id = getattr(event, "sender_id", None)
        if not user_id:
            await self._answer(event, DENIED_TEXT)
            return

        # فحص المشرف الحي — على القناة المستهدفة حصراً
        client = self._admin_client_get() if self._admin_client_get else None
        target = self.target_chat_id or _admin_target(event)
        is_admin = await is_live_group_admin(client, target, user_id)
        if not is_admin:
            logger.info(f"[RD] denied menu user={user_id} hash={mh[:8]} (not admin)")
            await self._answer(event, DENIED_TEXT)
            await self._log_denied(mh, user_id, getattr(event, "sender", None))
            return

        ctx = await self._context(mh)
        if not ctx:
            await self._answer(event, NO_CONTEXT_TEXT)
            return

        try:
            templates = await self.db.get_active_reply_templates()
        except Exception:
            templates = []
        if not templates:
            await self._answer(event, NO_TEMPLATES_TEXT)
            return

        rows, pageno, pages = self._render_menu(mh, templates, page)
        if await self._edit(event, rows):
            await self._answer(event, f"الردود الجاهزة — صفحة {pageno + 1}/{pages}", alert=False)
        else:
            await self._answer(event, NO_TEMPLATES_TEXT)

    async def _log_denied(self, mh: str, user_id: int, sender: Any) -> None:
        """سجل denied — يعمل فقط إذا كان السياق موجوداً (FK سليم)، فشله صامت."""
        try:
            ctx = await self._context(mh)
            if not ctx:
                return
            await self.db.create_reply_action(
                int(ctx.get("alert_id") or 0),
                int(user_id or 0),
                admin_name=(str(getattr(sender, "first_name", "") or "").strip()[:120] or None),
                template_id=None,
                status="denied",
            )
        except Exception as e:
            logger.debug(f"[RD] denied log skipped: {type(e).__name__}")

    # ── رجوع/إلغاء: استعادة أزرار التنبيه الأصلية ──
    async def _restore_alert(self, event: Any, mh: str, cancelled: bool) -> None:
        ctx = await self._context(mh)
        rows = self._original_alert_rows(ctx, mh) if ctx else []
        if rows:
            await self._edit(event, rows)
        await self._answer(event, "أُلغيت القائمة" if cancelled else "عاد إلى التنبيه")

    # ── اختيار عبارة وإرسالها (rdt) ──
    async def _pick(self, event: Any, mh: str, template_id: int) -> None:
        user_id = getattr(event, "sender_id", None)
        if not user_id:
            await self._answer(event, DENIED_TEXT)
            return

        # 1) إعادة فحص صلاحيات المشرف (كل ضغطة — كما في المواصفة)
        client = self._admin_client_get() if self._admin_client_get else None
        target = self.target_chat_id or _admin_target(event)
        is_admin = await is_live_group_admin(client, target, user_id)
        if not is_admin:
            logger.info(f"[RD] denied pick user={user_id} hash={mh[:8]} (not admin)")
            await self._answer(event, DENIED_TEXT)
            await self._log_denied(mh, user_id, getattr(event, "sender", None))
            return

        # 2) السياق
        ctx = await self._context(mh)
        if not ctx:
            await self._answer(event, NO_CONTEXT_TEXT)
            return
        alert_id = int(ctx.get("alert_id") or 0)
        sender_id = int(ctx.get("sender_id") or 0)
        if alert_id <= 0 or sender_id <= 0:
            await self._answer(event, NO_CONTEXT_TEXT)
            return

        # 3) العبارة (نشطة فقط — القراءة الحية من PG)
        tpl = await self.db.get_reply_template(template_id)
        if not tpl or not tpl.get("is_active"):
            await self._answer(event, "العبارة غير متاحة")
            return
        text = str(tpl.get("text") or "").strip()
        if not text:
            await self._answer(event, "العبارة غير متاحة")
            return

        # 4) قفل الضغط المتزامن (ذاكرة) — الضغط الثاني ينتظر ثم يجد القفل القاعدي
        lock = self._lock_for(mh)
        if lock.locked():
            logger.info(f"[RD] duplicate concurrent press hash={mh[:8]} user={user_id}")
            await self._answer(event, LOCKED_TEXT)
            await self.db.create_reply_action(
                alert_id, int(user_id), None, int(template_id), "duplicate",
                "concurrent_press")
            return
        async with lock:
            # 5) قفل Pending حديث (قاعدة البيانات — يستمر عبر إعادة التشغيل)
            try:
                if await self.db.has_recent_pending_reply(alert_id):
                    logger.info(f"[RD] duplicate pending hash={mh[:8]} user={user_id}")
                    await self._answer(event, LOCKED_TEXT)
                    await self.db.create_reply_action(
                        alert_id, int(user_id), None, int(template_id), "duplicate",
                        "recent_pending")
                    return
            except Exception as e:
                logger.debug(f"[RD] pending check skipped: {type(e).__name__}")

            # 6) سجل pending — قبل الإرسال (الذرة مرتبطة بالقفل أعلاه)
            action_id = await self.db.create_reply_action(
                alert_id, int(user_id),
                admin_name=(str(getattr(getattr(event, "sender", None), "first_name", "") or "").strip()[:120] or None),
                template_id=int(template_id),
                status="pending",
            )
            # فشل سجل pending (بدون PG) → الإرسال لا يمنع لكن التأكيد
            # المنطقي يبقى: القرار بعد النتيجة الفعلية عبر _finish_or_log

            # 7) اختيار حساب الإرسال — قاعدة owner_account (reply_fix.py)
            send_client, owner_name = await self._resolve_send_client(mh)
            if send_client is None:
                logger.warning(f"[RD] no send client available hash={mh[:8]} owner={owner_name or 'none'}")
                await self._finish(action_id, "failed", "no_send_client")
                await self._answer(event, "❌ لا يوجد حساب متاح للإرسال الآن")
                return

            # 8) الإرسال الخاص — إلى sender_id حصراً (لا username)
            ok, reason = await self._send_to_sender(send_client, sender_id, text)
            # 9) النتيجة — التأكيد بعد نجاح فعلي فقط
            if ok:
                await self._finish(action_id, "sent")
                logger.info(
                    f"[RD] sent hash={mh[:8]} owner={owner_name or '?'} "
                    f"tpl={template_id} admin={user_id} → sender={sender_id}"
                )
                await self._answer(event, SENT_TEXT)
            else:
                await self._finish(action_id, "failed", reason)
                logger.warning(
                    f"[RD] FAILED hash={mh[:8]} owner={owner_name or '?'} "
                    f"tpl={template_id} admin={user_id} reason={reason}"
                )
                await self._answer(event, f"❌ فشل الإرسال: {reason}")

    async def _finish(self, action_id: Optional[int], status: str, reason: str = "") -> None:
        try:
            await self.db.finish_reply_action(action_id, status, reason or None)
        except Exception as e:
            logger.debug(f"[RD] finish skipped: {type(e).__name__}")

    async def _resolve_send_client(
        self, mh: str
    ) -> Tuple[Optional[Any], Optional[str]]:
        """قاعدة owner_account (reply_fix.py حرفياً): الحساب الذي استقبل
        الرسالة الأصلية أولاً؛ إن لم يكن حياً → أي حساب متصل (الإرسال
        لsender_id نفسه لا يتغير). يعيد (client, owner_name)."""
        owner: Optional[str] = None
        try:
            owner = await self.db.get_alert_owner_by_hash(mh)
        except Exception as e:
            logger.debug(f"[RD] owner lookup skipped: {type(e).__name__}")
        if self._client_resolver is None:
            return None, owner
        try:
            client = self._client_resolver(owner)
            if client is not None:
                return client, owner
            # owner غير متاح — أي حساب حي (نفس الوجهة: sender_id)
            client = self._client_resolver(None)
            return client, owner
        except Exception as e:
            logger.debug(f"[RD] resolver error: {type(e).__name__}")
            return None, owner

    async def _send_to_sender(
        self, client: Any, sender_id: int, text: str
    ) -> Tuple[bool, str]:
        """إرسال العبارة إلى المرسل في الخاص — محاولة واحدة + إعادة واحدة
        على FloodWait قصير فقط. لا يرفع استثناءً أبداً."""
        if client is None:
            return False, "no_client"
        uid = int(sender_id or 0)
        if uid <= 0:
            return False, "no_sender_id"

        async def _attempt(entity: Any) -> None:
            await asyncio.wait_for(client.send_message(entity, text), timeout=15.0)

        try:
            try:
                await _attempt(uid)
                return True, ""
            except (ValueError, TypeError) as ent_err:
                # bare id غير محلول في جلسة هذا الحساب → InputUser بـaccess_hash
                # من sender_contacts (ذاكرة المشروع المركزية للمرسلين)
                iu = await self._build_input_user(client, uid)
                if iu is None:
                    raise ent_err
                await _attempt(iu)
                return True, ""
        except asyncio.TimeoutError:
            return False, "send_timeout"
        except Exception as e:
            ename = type(e).__name__
            if _TG_ERRORS and isinstance(e, FloodWaitError):
                secs = int(getattr(e, "seconds", 0) or 0)
                if 0 < secs < 10:
                    # انتظار فعلي ثم محاولة إضافية واحدة (المواصفة §7)
                    try:
                        await asyncio.sleep(secs + 0.5)
                        try:
                            await _attempt(uid)
                            return True, ""
                        except (ValueError, TypeError):
                            iu = await self._build_input_user(client, uid)
                            if iu is None:
                                raise
                            await _attempt(iu)
                            return True, ""
                    except asyncio.TimeoutError:
                        return False, "send_timeout"
                    except Exception as e2:
                        return False, f"retry_{type(e2).__name__}"
                return False, f"floodwait_{secs}s"
            if _TG_ERRORS and isinstance(e, UserPrivacyRestrictedError):
                return False, "user_privacy_restricted"
            if _TG_ERRORS and isinstance(e, UserIsBlockedError):
                return False, "user_blocked_bot"
            return False, f"{ename}: {str(e)[:80]}"

    async def _build_input_user(self, client: Any, uid: int) -> Optional[Any]:
        """InputUser من access_hash المخزن (sender_contacts) — بديل حل
        الكيان عندما لا يعرف الحساب المرسل من جلسته."""
        if not _TL_AVAILABLE or InputUser is None:
            return None
        try:
            contact = await self.db.get_sender_contact(uid)
        except Exception:
            contact = None
        if not contact:
            return None
        try:
            access_hash = int(contact.get("access_hash") or 0)
        except (TypeError, ValueError):
            return None
        if access_hash == 0 and not contact.get("access_hash"):
            return None
        try:
            return InputUser(user_id=uid, access_hash=access_hash)
        except Exception:
            return None


def _admin_target(event: Any) -> Any:
    """القناة المستهدفة للفحص = محادثة الضغطة نفسها (الأزرار تعيش حصراً
    في القناة المستهدفة — بوابة المحادثة أعلاه تمنع غيرها)."""
    return getattr(event, "chat_id", 0)
