import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { accountsOverview, engineHttpError } from '@/lib/bot/accounts-flow';
import type { AccountsOverviewData } from '@/lib/bot/accounts-flow';

export const dynamic = 'force-dynamic';

/**
 * GET /api/bot/accounts/overview — النظرة الشاملة الحية لكل الحسابات (viewer+).
 * يلف /service/accounts/overview على المحرك عبر بوابة الخدمة (x-br7-command-secret).
 * المتصفح لا يتصل بالمحرك مباشرة أبداً — هذه هي البوابة الوحيدة للوحدة.
 * الفشل يعود بصدق: service_disabled (بوابة غير مهيأة) أو engine_unreachable (المحرك نائم).
 */
export const GET = withApi(
  { name: 'bot_accounts_overview', minRole: 'viewer', mutating: false, rate: { limit: 60, windowMs: 60000 } },
  async () => {
    const res = await accountsOverview();
    const httpErr = engineHttpError(res);
    if (httpErr) return err(httpErr, httpErr.startsWith('service_disabled') ? 503 : 504);
    if (!res.data) return err(`engine_error_${res.status}`, res.status >= 400 ? res.status : 502);
    const d = res.data;
    if (d.ok === false) return err(String(d.error || `engine_error_${res.status}`), 502);
    return ok<AccountsOverviewData>({
      engine: d.engine ?? null,
      items: Array.isArray(d.items) ? d.items : [],
      stats: d.stats ?? null,
    });
  },
);
