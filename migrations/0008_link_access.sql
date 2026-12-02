-- ============================================================================
-- migrations/0008_link_access.sql — v17.6 — الوصول للمرسل وللرسالة (PostgreSQL / Supabase)
-- ============================================================================
-- idempotent: CREATE ... IF NOT EXISTS / ADD COLUMN IF NOT EXISTS — آمن لإعادة التشغيل.
-- إضافي فقط: لا حذف ولا تغيير دلالات أعمدة قائمة. مولَّد من link_access_db.py
-- (نفس التعريفات التي يطبقها الكود تلقائياً عند الإقلاع — التطبيق اليدوي اختياري).
-- القيم المسموحة لكل عمود: DATA_DICTIONARY_v17_6.md
-- ============================================================================

BEGIN;

-- 1) جداول جديدة -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sender_usernames (
        user_id BIGINT NOT NULL,
        username_lc TEXT NOT NULL,
        username TEXT NOT NULL,
        is_active INTEGER DEFAULT 1,
        is_editable INTEGER DEFAULT 0,
        is_primary INTEGER DEFAULT 0,
        shape_valid INTEGER DEFAULT 1,
        first_seen_at DOUBLE PRECISION,
        last_seen_at DOUBLE PRECISION,
        last_verified_at DOUBLE PRECISION,
        source_kind TEXT DEFAULT '',
        source_account TEXT DEFAULT '',
        PRIMARY KEY (user_id, username_lc)
    );

CREATE TABLE IF NOT EXISTS sender_route_health (
        sender_id BIGINT NOT NULL,
        route TEXT NOT NULL,
        ok_count INTEGER DEFAULT 0,
        fail_count INTEGER DEFAULT 0,
        consecutive_fail INTEGER DEFAULT 0,
        last_ok_at DOUBLE PRECISION,
        last_fail_at DOUBLE PRECISION,
        last_error_class TEXT DEFAULT '',
        blocked_until DOUBLE PRECISION,
        updated_at DOUBLE PRECISION,
        PRIMARY KEY (sender_id, route)
    );

CREATE TABLE IF NOT EXISTS chat_profiles (
        chat_id BIGINT PRIMARY KEY,
        internal_id BIGINT,
        chat_kind TEXT DEFAULT '',
        title TEXT DEFAULT '',
        username TEXT DEFAULT '',
        usernames_json TEXT DEFAULT '',
        is_public INTEGER,
        is_forum INTEGER,
        is_megagroup INTEGER,
        is_broadcast INTEGER,
        is_gigagroup INTEGER,
        join_request INTEGER,
        linked_chat_id BIGINT,
        member_count INTEGER,
        invite_link TEXT DEFAULT '',
        invite_checked_at DOUBLE PRECISION,
        message_link_capable INTEGER DEFAULT 0,
        default_link_kind TEXT DEFAULT '',
        source_kind TEXT DEFAULT '',
        source_account TEXT DEFAULT '',
        observed_at DOUBLE PRECISION,
        updated_at DOUBLE PRECISION
    );

CREATE TABLE IF NOT EXISTS chat_access (
        chat_id BIGINT NOT NULL,
        account_name TEXT NOT NULL,
        access_hash BIGINT,
        role TEXT DEFAULT 'unknown',
        is_member INTEGER,
        can_read INTEGER,
        joined_at DOUBLE PRECISION,
        last_verified_at DOUBLE PRECISION,
        verify_status TEXT DEFAULT '',
        verify_error_class TEXT DEFAULT '',
        source_kind TEXT DEFAULT '',
        updated_at DOUBLE PRECISION,
        PRIMARY KEY (chat_id, account_name)
    );

CREATE TABLE IF NOT EXISTS chat_topics (
        chat_id BIGINT NOT NULL,
        topic_id BIGINT NOT NULL,
        title TEXT DEFAULT '',
        is_general INTEGER DEFAULT 0,
        is_closed INTEGER,
        is_hidden INTEGER,
        icon_emoji_id TEXT DEFAULT '',
        source_kind TEXT DEFAULT '',
        updated_at DOUBLE PRECISION,
        PRIMARY KEY (chat_id, topic_id)
    );

-- 2) أعمدة إضافية على جداول قائمة ---------------------------------------------
-- sender_contacts
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS sender_type TEXT DEFAULT '';
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS sender_chat_id BIGINT;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS reachability TEXT DEFAULT '';
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS preferred_route TEXT DEFAULT '';
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS reachability_checked_at DOUBLE PRECISION;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS primary_username_active INTEGER;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS usernames_checked_at DOUBLE PRECISION;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS first_seen_chat_id BIGINT;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS access_hash_is_min INTEGER DEFAULT 0;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS deleted_checked_at DOUBLE PRECISION;
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS profile_source_kind TEXT DEFAULT '';
ALTER TABLE sender_contacts ADD COLUMN IF NOT EXISTS profile_observed_at DOUBLE PRECISION;

-- sender_access
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS is_min INTEGER DEFAULT 0;
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS is_contact INTEGER DEFAULT 0;
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS is_mutual_contact INTEGER DEFAULT 0;
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS source_kind TEXT DEFAULT '';
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS seen_in_chat_id BIGINT;
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS last_verified_at DOUBLE PRECISION;
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS verify_status TEXT DEFAULT '';
ALTER TABLE sender_access ADD COLUMN IF NOT EXISTS verify_error_class TEXT DEFAULT '';

-- alerts
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS sender_type TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS sender_chat_id BIGINT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS contact_route TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS contact_candidates_json TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS msg_link_kind TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS msg_link_fallback TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS group_link_fallback TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS chat_kind TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS topic_title TEXT DEFAULT '';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS link_builder_version TEXT DEFAULT '';

-- alert_deliveries
ALTER TABLE alert_deliveries ADD COLUMN IF NOT EXISTS contact_route TEXT DEFAULT '';
ALTER TABLE alert_deliveries ADD COLUMN IF NOT EXISTS contact_error_class TEXT DEFAULT '';
ALTER TABLE alert_deliveries ADD COLUMN IF NOT EXISTS link_kind TEXT DEFAULT '';
ALTER TABLE alert_deliveries ADD COLUMN IF NOT EXISTS link_used TEXT DEFAULT '';

-- group_messages
ALTER TABLE group_messages ADD COLUMN IF NOT EXISTS topic_id BIGINT;
ALTER TABLE group_messages ADD COLUMN IF NOT EXISTS thread_top_id BIGINT;
ALTER TABLE group_messages ADD COLUMN IF NOT EXISTS sender_chat_id BIGINT;
ALTER TABLE group_messages ADD COLUMN IF NOT EXISTS link_kind TEXT DEFAULT '';

-- 3) فهارس ---------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_sender_usernames_lc ON sender_usernames (username_lc);
CREATE INDEX IF NOT EXISTS idx_sender_usernames_active ON sender_usernames (user_id, is_active);
CREATE INDEX IF NOT EXISTS idx_route_health_blocked ON sender_route_health (blocked_until);
CREATE INDEX IF NOT EXISTS idx_chat_profiles_username ON chat_profiles (username);
CREATE INDEX IF NOT EXISTS idx_chat_access_account ON chat_access (account_name, is_member);
CREATE INDEX IF NOT EXISTS idx_sender_access_verify ON sender_access (verify_status, last_verified_at);
CREATE INDEX IF NOT EXISTS idx_alerts_contact_route ON alerts (contact_route);

-- 4) أمان: منع قراءة الجداول الجديدة عبر PostgREST (مفتاح anon) -----------------
-- تحتوي معرفات وأسماء مستخدمين وaccess_hash. تفعيل RLS بلا سياسات يحجب anon/authenticated،
-- ولا يؤثر على اتصال البوت (مالك الجداول) ولا على service_role.
ALTER TABLE sender_usernames     ENABLE ROW LEVEL SECURITY;
ALTER TABLE sender_route_health  ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_profiles        ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_access          ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_topics          ENABLE ROW LEVEL SECURITY;

COMMIT;
