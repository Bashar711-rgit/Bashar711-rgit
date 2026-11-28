import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { accountsStats24, engineHttpError } from '@/lib/bot/accounts-flow';
import type { AccountsStats24Data } from '@/lib/bot/accounts-flow';

export const dynamic = 'force-dynamic';

/**
 * GET /api/bot/accounts/stats — إحصائيات 24 ساعة (viewer+).
 * يلف /service/accounts/stats24: توزيع الحالات + نشاط كل ساعة (متصلة/منقطعة/تنبيهات/أخطاء)
 * + نشاط كل حساب + مدة تشغيل المحرك. كل الأرقام من المحرك فعلياً — لا تقديرات.
 */
export const GET = withApi(
  { name: 'bot_accounts_stats', minRole: 'viewer', mutating: false, rate: { limit: 60, windowMs: 60000 } },
  async () => {
    const res = await accountsStats24();
    const httpErr = engineHttpError(res);
    if (httpErr) return err(httpErr, httpErr.startsWith('service_disabled') ? 503 : 504);
    if (!res.data) return err(`engine_error_${res.status}`, res.status >= 400 ? res.status : 502);
    const d = res.data;
    if (d.ok === false) return err(String(d.error || `engine_error_${res.status}`), 502);
    return ok<AccountsStats24Data>({
      distribution: Array.isArray(d.distribution) ? d.distribution : [],
      activity24: Array.isArray(d.activity24) ? d.activity24 : [],
      per_account: Array.isArray(d.per_account) ? d.per_account : [],
      uptime: d.uptime ?? null,
    });
  },
);
