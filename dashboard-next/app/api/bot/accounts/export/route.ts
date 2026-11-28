import { NextResponse } from 'next/server';
import { z } from 'zod';
import { withApi } from '@/lib/api';
import { err } from '@/lib/result';
import { accountsExport, engineHttpError } from '@/lib/bot/accounts-flow';
import { logAudit } from '@/lib/audit';

export const dynamic = 'force-dynamic';

const qsSchema = z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('panel'), row_id: z.coerce.number().int().positive() }).strict(),
  z.object({ kind: z.literal('all') }).strict(),
]);

/**
 * GET /api/bot/accounts/export?kind=panel&row_id=7 — أو ?kind=all (admin فقط).
 * يلف /service/accounts/export على المحرك — أعمدة آمنة فقط (لا جلسات ولا api_hash ولا أسرار).
 * الرد JSON مع Content-Disposition: attachment للتنزيل المباشر، والواجهة أيضاً
 * تعرضه في نافذة نسخ/تنزيل. التصدير يُسجَّل في التدقيق.
 */
export const GET = withApi(
  { name: 'bot_accounts_export', minRole: 'admin', mutating: false, rate: { limit: 10, windowMs: 60000 } },
  async ({ req, email, rid }) => {
    const sp = req.nextUrl.searchParams;
    const raw = sp.get('kind') === 'all' ? { kind: 'all' } : { kind: 'panel', row_id: sp.get('row_id') || '' };
    const parsed = qsSchema.safeParse(raw);
    if (!parsed.success) return err(`invalid_params: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const t = parsed.data;

    const res = await accountsExport(t.kind, t.kind === 'panel' ? t.row_id : undefined);
    const httpErr = engineHttpError(res);
    if (httpErr) return err(httpErr, httpErr.startsWith('service_disabled') ? 503 : 504);
    if (!res.data) return err(`engine_error_${res.status}`, res.status >= 400 ? res.status : 502);
    const d = res.data;
    if (d.ok === false) return err(String(d.error || `engine_error_${res.status}`), 502);

    const accounts = Array.isArray(d.export?.accounts) ? d.export.accounts : [];
    await logAudit({
      actor: email,
      action: 'bot_accounts_export',
      objectType: 'panel_accounts',
      objectId: t.kind === 'panel' ? t.row_id : 'all',
      after: { outcome: 'ok', kind: t.kind, count: accounts.length },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '',
      requestId: rid,
    });

    const payload = {
      export: { accounts },
      generated_at: typeof d.generated_at === 'number' ? d.generated_at : Math.floor(Date.now() / 1000),
    };
    const filename = `br7_accounts_${t.kind}${t.kind === 'panel' ? `_${t.row_id}` : ''}.json`;
    return new NextResponse(JSON.stringify({ ok: true as const, data: payload }), {
      status: 200,
      headers: {
        'Content-Type': 'application/json; charset=utf-8',
        'Content-Disposition': `attachment; filename="${filename}"`,
        'Cache-Control': 'no-store',
      },
    });
  },
);
