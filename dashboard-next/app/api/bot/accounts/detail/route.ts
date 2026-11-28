import { z } from 'zod';
import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { accountDetail, engineHttpError } from '@/lib/bot/accounts-flow';
import type { AccountDetailData } from '@/lib/bot/accounts-flow';

export const dynamic = 'force-dynamic';

const qsSchema = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('panel'), row_id: z.coerce.number().int().positive() }).strict(),
  z
    .object({ kind: z.literal('env'), prefix: z.string().min(1).max(100).regex(/^[\w.\-]+$/, 'prefix غير صالح') })
    .strict(),
]);

/**
 * GET /api/bot/accounts/detail?kind=panel&row_id=7 — أو ?kind=env&prefix=ACCOUNT_3 (viewer+).
 * يلف /service/accounts/detail — الأقسام {label:value} تمر كما هي من المحرك
 * فلا تكسر الواجهة تغيرات المحتوى، والجلسة المشفرة لا تعود أبداً في أي حقل.
 */
export const GET = withApi(
  { name: 'bot_accounts_detail', minRole: 'viewer', mutating: false, rate: { limit: 60, windowMs: 60000 } },
  async ({ req }) => {
    const sp = req.nextUrl.searchParams;
    const raw =
      sp.get('kind') === 'env'
        ? { kind: 'env', prefix: sp.get('prefix') || '' }
        : { kind: 'panel', row_id: sp.get('row_id') || '' };
    const parsed = qsSchema.safeParse(raw);
    if (!parsed.success) return err(`invalid_params: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const t = parsed.data;
    const res = await accountDetail(
      t.kind,
      t.kind === 'panel' ? t.row_id : undefined,
      t.kind === 'env' ? t.prefix : undefined,
    );
    const httpErr = engineHttpError(res);
    if (httpErr) return err(httpErr, httpErr.startsWith('service_disabled') ? 503 : 504);
    if (!res.data) return err(`engine_error_${res.status}`, res.status >= 400 ? res.status : 502);
    const d = res.data;
    if (d.ok === false) return err(String(d.error || `engine_error_${res.status}`), 502);
    if (!d.account) return err('engine_response_invalid: لا يوجد حساب في الرد', 502);
    return ok<AccountDetailData>({
      account: d.account,
      sections: d.sections && typeof d.sections === 'object' ? d.sections : {},
    });
  },
);
