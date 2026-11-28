import { z } from 'zod';
import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { requireService } from '@/lib/supabase';
import { logAudit } from '@/lib/audit';

export const dynamic = 'force-dynamic';

/**
 * POST /api/bot/replies/toggle — تفعيل/تعطيل عبارة (admin+).
 * العبارة المعطلة تختفي من قائمة المشرفين في تيليجرام فوراً
 * (المحرك يقرأ is_active=TRUE عند كل فتح — بلا كاش).
 */

const schema = z
  .object({
    id: z.number().int().positive(),
    is_active: z.boolean(),
  })
  .strict();

export const POST = withApi(
  { name: 'bot_replies_toggle', minRole: 'admin', mutating: true, rate: { limit: 30, windowMs: 60000 } },
  async ({ body, email, rid, req }) => {
    const sb = requireService();
    const parsed = schema.safeParse(body);
    if (!parsed.success) return err(`invalid_body: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const { id, is_active } = parsed.data;

    const { data, error } = await sb
      .from('reply_templates')
      .update({ is_active, updated_at: new Date().toISOString() })
      .eq('id', id)
      .select('id,text,category,is_active,sort_order')
      .single();
    if (error) return err(`supabase_error: ${error.message}`, 502);
    if (!data) return err('not_found: لا توجد عبارة بهذا المعرّف', 404);

    await logAudit({
      actor: email,
      action: is_active ? 'bot_replies_enable' : 'bot_replies_disable',
      objectType: 'reply_templates',
      objectId: id,
      after: { is_active },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '',
      requestId: rid,
    });
    return ok({ row: data });
  },
);
