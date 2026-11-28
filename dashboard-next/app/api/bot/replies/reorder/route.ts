import { z } from 'zod';
import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { requireService } from '@/lib/supabase';
import { logAudit } from '@/lib/audit';

export const dynamic = 'force-dynamic';

/**
 * POST /api/bot/replies/reorder — تغيير الترتيب بالسحب (admin+).
 * يُرسل العميل مصفوفة المعرّفات بالترتيب الجديد الكامل؛ sort_order = الموضع.
 * تنفيذ تسلسلي بسيط: عدد الردود صغير (≤200) والعملية نادرة.
 */

const schema = z
  .object({
    ids: z.array(z.number().int().positive()).min(1, 'الترتيب فارغ').max(200),
  })
  .strict();

export const POST = withApi(
  { name: 'bot_replies_reorder', minRole: 'admin', mutating: true, rate: { limit: 12, windowMs: 60000 } },
  async ({ body, email, rid, req }) => {
    const sb = requireService();
    const parsed = schema.safeParse(body);
    if (!parsed.success) return err(`invalid_body: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const { ids } = parsed.data;
    const unique = new Set(ids);
    if (unique.size !== ids.length) return err('duplicate_ids: الترتيب يحتوي معرّفات مكررة', 400);

    let applied = 0;
    for (let i = 0; i < ids.length; i++) {
      const { error } = await sb
        .from('reply_templates')
        .update({ sort_order: i + 1, updated_at: new Date().toISOString() })
        .eq('id', ids[i]);
      if (error) return err(`supabase_error: ${error.message}`, 502);
      applied++;
    }

    await logAudit({
      actor: email,
      action: 'bot_replies_reorder',
      objectType: 'reply_templates',
      after: { applied, order: ids },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '',
      requestId: rid,
    });
    return ok({ applied, order: ids });
  },
);
