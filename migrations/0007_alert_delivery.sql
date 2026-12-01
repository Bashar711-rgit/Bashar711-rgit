-- ============================================================================
-- 0007_alert_delivery.sql — v17.5 موثوقية أزرار التنبيهات (مواصفة المالك §6)
-- ============================================================================
-- ملاحظة تسمية: المواصفة ذكرت «0006_alert_delivery.sql» لكن migrations/0006
-- محجوز فعلاً لـ panel_auth في الشيفرة العاملة (0006_panel_auth.sql) —
-- فالتزمت قاعدة المواصفة الحاكمة: «اتبع الشيفرة التي تعمل» → 0007.
--
-- يُطبَّق تلقائياً عبر database.py:_migrate_alert_delivery عند الإقلاع على
-- المحركين (SQLite + PostgreSQL) — هذا الملف للتوثيق والتطبيق اليدوي على
-- Supabase (public schema). idempotent بالكامل، إضافي فقط:
--   * لا حذف أعمدة/جداول، لا تغيير دلالات dedup أو بوابة العمر أو rate limit.
--   * أعمدة جديدة قابلة للـNULL حصراً.
--   * chat_username موحّد مع sources.username الموجود (لا تكرار عمود).
-- ============================================================================

-- 1) أعمدة التسليم على alerts (قابلة للـNULL — القيم الفعلية تُكتب بلا COALESCE)
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS delivery_state   TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS final_transport   TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS buttons_delivered INTEGER;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS bot_message_id    BIGINT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS spec_json         TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS delivery_attempts INTEGER;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS last_error_class  TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS lease_until       DOUBLE PRECISION;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS next_attempt_at   DOUBLE PRECISION;

-- 2) جدول محاولات التسليم لكل تنبيه (إيصال مقروء آلياً — 100% من التنبيهات لها إيصال)
CREATE TABLE IF NOT EXISTS alert_deliveries (
    id                  BIGSERIAL PRIMARY KEY,
    message_hash        TEXT NOT NULL,
    attempt_no          INTEGER NOT NULL DEFAULT 1,
    transport           TEXT DEFAULT '',
    tier                TEXT DEFAULT '',
    started_at          DOUBLE PRECISION,
    finished_at         DOUBLE PRECISION,
    status              TEXT DEFAULT '',
    error_class         TEXT DEFAULT '',
    error_text          TEXT DEFAULT '',
    bot_message_id      BIGINT DEFAULT 0,
    planned_keyboard    TEXT DEFAULT '',
    delivered_keyboard  TEXT DEFAULT '',
    sender_button_state TEXT DEFAULT '',
    group_button_state  TEXT DEFAULT '',
    view_button_state   TEXT DEFAULT '',
    name_clickable      INTEGER DEFAULT 0,
    degraded            INTEGER DEFAULT 0,
    repair_state        TEXT DEFAULT ''
);

-- 3) بروفايل المحادثة على sources (روابط الدعوة للمصادر الخاصة — خلف علم
--    ALERT_INVITE_EXPORT_ENABLED الافتراضي false حتى موافقة المالك)
ALTER TABLE sources ADD COLUMN IF NOT EXISTS invite_link       TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS invite_checked_at DOUBLE PRECISION;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS is_public         INTEGER;

-- 4) الفهارس (مواصفة §6)
CREATE INDEX IF NOT EXISTS idx_alert_deliveries_hash_attempt
    ON alert_deliveries (message_hash, attempt_no);
CREATE INDEX IF NOT EXISTS idx_alert_deliveries_started
    ON alert_deliveries (started_at);
CREATE INDEX IF NOT EXISTS idx_alerts_delivery_state
    ON alerts (delivery_state, next_attempt_at);

-- قيم delivery_state المعتمدة (سلسلة حرة بلا CHECK لتوافق المحركين وإضافية-فقط):
--   PLANNED | SENDING | DELIVERED_FULL | DELIVERED_PARTIAL |
--   HELD_NO_BOT | RETRY_WAIT | FAILED_FINAL
