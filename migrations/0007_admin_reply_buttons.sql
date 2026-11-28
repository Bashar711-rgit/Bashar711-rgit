-- ═══════════════════════════════════════════════════════════════════════════
-- 0007_admin_reply_buttons.sql — نظام أزرار التنبيهات والردود الإدارية
-- المرحلة 1 من مواصفة «تفعيل نظام أزرار التنبيهات والردود الإدارية»
--
-- الجداول:
--   reply_templates      — الردود الجاهزة التي يديرها المشرفون من اللوحة
--   alert_reply_context  — سياق كل تنبيه (مرسل/مصدر) يُحفظ قبل إظهار زر «رد»
--   reply_actions_log    — سجل كل ضغطة رد (denied/pending/sent/failed/duplicate)
--
-- ملاحظة تصميمية موثقة (نتيجة تدقيق المرحلة صفر):
--   alerts.id يولد بعد الإرسال (add_alert_immediate keyed by message_hash)،
--   لذلك يُحفظ السياق قبل الإرسال بمفتاح message_hash (المفتاح الفريد لجدول
--   alerts نفسه) ثم يُربط alert_id بـ alerts.id فور الإدراج بعد الإرسال.
--   قبل الربط يستخدم alert_id قيمة حجز مشتقة من message_hash (blake2b-64bit
--   إيجابي) — لا تصادم فعلي مع SERIAL ids الحقيقية ويستبدلها الربط اللاحق.
--
-- هذا الملف لا يعدّل جدول alerts أو audit_logs إطلاقاً.
-- آمن لإعادة التشغيل: CREATE TABLE IF NOT EXISTS + seed يمنع التكرار.
-- ═══════════════════════════════════════════════════════════════════════════

-- ─────────────────────────── 1) الردود الجاهزة ───────────────────────────
CREATE TABLE IF NOT EXISTS reply_templates (
    id SERIAL PRIMARY KEY,
    text TEXT NOT NULL,
    category TEXT DEFAULT '',
    is_active BOOLEAN DEFAULT TRUE,
    sort_order INTEGER DEFAULT 0,
    created_by BIGINT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- فهرس القراءة الساخنة: القائمة النشطة تُقرأ عند كل فتح/صفحة (بلا كاش)
CREATE INDEX IF NOT EXISTS idx_reply_templates_active_sort
    ON reply_templates (is_active, sort_order, id);

-- ─────────────────────── 2) سياق التنبيه (زر الرد) ───────────────────────
CREATE TABLE IF NOT EXISTS alert_reply_context (
    alert_id BIGINT PRIMARY KEY,
    message_hash TEXT NOT NULL UNIQUE,
    target_message_id BIGINT,
    source_chat_id BIGINT NOT NULL,
    source_message_id BIGINT,
    sender_id BIGINT NOT NULL,
    sender_username TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_alert_reply_context_sender
    ON alert_reply_context (sender_id);

-- ──────────────────────── 3) سجل إجراءات الرد ────────────────────────────
CREATE TABLE IF NOT EXISTS reply_actions_log (
    id SERIAL PRIMARY KEY,
    alert_id BIGINT REFERENCES alert_reply_context(alert_id) ON UPDATE CASCADE,
    admin_user_id BIGINT NOT NULL,
    admin_name TEXT,
    template_id INTEGER REFERENCES reply_templates(id),
    status TEXT NOT NULL CHECK (status IN ('pending','sent','failed','denied','duplicate')),
    failure_reason TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_reply_actions_log_alert_created
    ON reply_actions_log (alert_id, created_at DESC);

-- ═══════════════════ بذر الردود الجاهزة الأربعة (حرفياً) ═══════════════════
-- Dollar Quoting للنصوص متعددة الأسطر + منع تكرار العبارات المطابقة
-- (آمن عند إعادة تشغيل Migration — الصف الموجود لا يُكرر ولا يُعدل).

INSERT INTO reply_templates (text, category, is_active, sort_order)
SELECT $r1$السلام عليكم
تبشر نسوي لك بحث والدفع بعد الإنجاز.$r1$, '', TRUE, 1
WHERE NOT EXISTS (
    SELECT 1 FROM reply_templates WHERE text = $r1$السلام عليكم
تبشر نسوي لك بحث والدفع بعد الإنجاز.$r1$
);

INSERT INTO reply_templates (text, category, is_active, sort_order)
SELECT $r2$تبشر نسوي لك التقرير ب الكامل والدفع بعد الإنجاز .$r2$, '', TRUE, 2
WHERE NOT EXISTS (
    SELECT 1 FROM reply_templates WHERE text = $r2$تبشر نسوي لك التقرير ب الكامل والدفع بعد الإنجاز .$r2$
);

INSERT INTO reply_templates (text, category, is_active, sort_order)
SELECT $r3$السلام عليكم، تبشر ب السعد نسوي لك عرض تقديمي (برزنتيشن) شغل احترافي والدفع بعد الإنجاز...$r3$, '', TRUE, 3
WHERE NOT EXISTS (
    SELECT 1 FROM reply_templates WHERE text = $r3$السلام عليكم، تبشر ب السعد نسوي لك عرض تقديمي (برزنتيشن) شغل احترافي والدفع بعد الإنجاز...$r3$
);

INSERT INTO reply_templates (text, category, is_active, sort_order)
SELECT $r4$السلام عليكم
تبغي أحد يسوي لك سيكليف ما يهمك
تبغي تشييك باركود عن طريق رقم هويتك ورمز الاجازة
أو تنزلك الإجازة ب تطبيق صحتي موجود ...
كم عندك غياب.$r4$, '', TRUE, 4
WHERE NOT EXISTS (
    SELECT 1 FROM reply_templates WHERE text = $r4$السلام عليكم
تبغي أحد يسوي لك سيكليف ما يهمك
تبغي تشييك باركود عن طريق رقم هويتك ورمز الاجازة
أو تنزلك الإجازة ب تطبيق صحتي موجود ...
كم عندك غياب.$r4$
);
