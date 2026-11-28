import { z } from 'zod';
import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { accountActivity, engineHttpError } from '@/lib/bot/accounts-flow';
import type { AccountActivityData } from '@/lib/bot/accounts-flow';

export const dynamic = 'force-dynamic';

const qsSchema = z
  .object({
    kind: z.enum(['panel', 'env']),
    row_id: z.coerce.number().int().positive().optional(),
    prefix: z.string().min(1).max(100).regex(/^[\w.\-]+$/, 'prefix غير صالح').optional(),
    limit: z.coerce.number().int().min(1).max(50).default(20),
    offset: z.coerce.number().int().min(0).default(0),
  })
  .strict()
  .superRefine((v, ctx) => {
    if (v.kind === 'panel' && (v.row_id === undefined || v.prefix !== undefined)) {
      ctx.addIssue({ code: 'custom', message: 'panel يتطلب row_id فقط' });
    }
    if (v.kind === 'env' && (!v.prefix || v.row_id !== undefined)) {
      ctx.addIssue({ code: 'custom', message: 'env يتطلب prefix فقط' });
    }
  });

/**
 * GET /api/bot/accounts/activity?kind=panel&row_id=7&limit=20&offset=0 (viewer+).
 * يلف /service/accounts/activity — pagination حقيقية على المحرك: limit ≤ 50 و offset ≥ 0.
 */
export const GET = withApi(
  { name: 'bot_accounts_activity', minRole: 'viewer', mutating: false, rate: { limit: 60, windowMs: 60000 } },
  async ({ req }) => {
    const sp = req.nextUrl.searchParams;
    const parsed = qsSchema.safeParse({
      kind: sp.get('kind') || undefined,
      row_id: sp.get('row_id') || undefined,
      prefix: sp.get('prefix') || undefined,
      limit: sp.get('limit') || undefined,
      offset: sp.get('offset') || undefined,
    });
    if (!parsed.success) return err(`invalid_params: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const t = parsed.data;
    const res = await accountActivity(t.kind, t.row_id, t.prefix, t.limit, t.offset);
    const httpErr = engineHttpError(res);
    if (httpErr) return err(httpErr, httpErr.startsWith('service_disabled') ? 503 : 504);
    if (!res.data) return err(`engine_error_${res.status}`, res.status >= 400 ? res.status : 502);
    const d = res.data;
    if (d.ok === false) return err(String(d.error || `engine_error_${res.status}`), 502);
    return ok<AccountActivityData>({
      events: Array.isArray(d.events) ? d.events : [],
      total: typeof d.total === 'number' ? d.total : Array.isArray(d.events) ? d.events.length : 0,
      has_more: d.has_more === true,
    });
  },
);
