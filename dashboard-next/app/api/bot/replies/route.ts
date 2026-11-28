import { z } from 'zod';
import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { requireService } from '@/lib/supabase';
import { logAudit } from '@/lib/audit';

export const dynamic = 'force-dynamic';

/**
 * /api/bot/replies — إدارة الردود الجاهزة (جدول reply_templates حصراً).
 * نفس أسلوب وحدة الحسابات: withApi (جلسة + RBAC حي + CSRF + rate limit)
 * + Zod strict + audit. أي تعديل يظهر للمشرف في القائمة عند الضغط التالي
 * (المحرك يقرأ PG عند كل فتح — لا إعادة تشغيل مطلوبة).
 */

const textSchema = z.string().min(1, 'النص مطلوب').max(2000, 'النص طويل جداً (الحد 2000)');

const createSchema = z
  .object({
    action: z.literal('create'),
    text: textSchema,
    category: z.string().max(60).default(''),
    sort_order: z.number().int().min(0).max(9999).optional(),
  })
  .strict();

const updateSchema = z
  .object({
    action: z.literal('update'),
    id: z.number().int().positive(),
    text: textSchema.optional(),
    category: z.string().max(60).optional(),
    sort_order: z.number().int().min(0).max(9999).optional(),
  })
  .strict();

const deleteSchema = z
  .object({ action: z.literal('delete'), id: z.number().int().positive() })
  .strict();

const schema = z.discriminatedUnion('action', [createSchema, updateSchema, deleteSchema]);

type ReplyRow = {
  id: number;
  text: string;
  category: string | null;
  is_active: boolean;
  sort_order: number | null;
  created_by: number | null;
  created_at: string | null;
  updated_at: string | null;
};

function service() {
  try {
    return requireService();
  } catch {
    return null;
  }
}

/** GET /api/bot/replies — قائمة الردود كاملة (بترتيب sort_order). */
export const GET = withApi(
  { name: 'bot_replies_list', minRole: 'viewer', mutating: false, rate: { limit: 60, windowMs: 60000 } },
  async ({ req, email, rid }) => {
    const sb = service();
    if (!sb) return err('supabase_not_configured', 503);
    const sp = req.nextUrl.searchParams;
    const category = (sp.get('category') || '').trim();
    let q = sb
      .from('reply_templates')
      .select('id,text,category,is_active,sort_order,created_by,created_at,updated_at')
      .order('sort_order', { ascending: true })
      .order('id', { ascending: true })
      .limit(200);
    if (category) q = q.eq('category', category);
    const { data, error } = await q;
    if (error) return err(`supabase_error: ${error.message}`, 502);
    const rows = (data || []) as ReplyRow[];
    await logAudit({
      actor: email,
      action: 'bot_replies_list',
      objectType: 'reply_templates',
      after: { count: rows.length },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '',
      requestId: rid,
    });
    return ok({ rows, total: rows.length });
  },
);

/** POST /api/bot/replies — create | update | delete (عقد واحد بـaction). */
export const POST = withApi(
  { name: 'bot_replies_mutate', minRole: 'admin', mutating: true, rate: { limit: 20, windowMs: 60000 } },
  async ({ body, email, rid, req }) => {
    const sb = service();
    if (!sb) return err('supabase_not_configured', 503);
    const parsed = schema.safeParse(body);
    if (!parsed.success) return err(`invalid_body: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const cmd = parsed.data;
    const ip = (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim();

    if (cmd.action === 'create') {
      const { data, error } = await sb
        .from('reply_templates')
        .insert({
          text: cmd.text,
          category: cmd.category || '',
          is_active: true,
          ...(cmd.sort_order !== undefined ? { sort_order: cmd.sort_order } : {}),
        })
        .select('id,text,category,is_active,sort_order')
        .single();
      if (error) return err(`supabase_error: ${error.message}`, 502);
      await logAudit({
        actor: email, action: 'bot_replies_create', objectType: 'reply_templates',
        objectId: (data as { id?: number } | null)?.id ?? null,
        after: { chars: cmd.text.length, category: cmd.category },
        ip, userAgent: req.headers.get('user-agent') || '', requestId: rid,
      });
      return ok({ row: data });
    }

    if (cmd.action === 'update') {
      const patch: Record<string, unknown> = { updated_at: new Date().toISOString() };
      if (cmd.text !== undefined) patch.text = cmd.text;
      if (cmd.category !== undefined) patch.category = cmd.category;
      if (cmd.sort_order !== undefined) patch.sort_order = cmd.sort_order;
      const { data, error } = await sb
        .from('reply_templates')
        .update(patch)
        .eq('id', cmd.id)
        .select('id,text,category,is_active,sort_order')
        .single();
      if (error) return err(`supabase_error: ${error.message}`, 502);
      if (!data) return err('not_found: لا توجد عبارة بهذا المعرّف', 404);
      await logAudit({
        actor: email, action: 'bot_replies_update', objectType: 'reply_templates',
        objectId: cmd.id, after: { fields: Object.keys(patch).filter((k) => k !== 'updated_at') },
        ip, userAgent: req.headers.get('user-agent') || '', requestId: rid,
      });
      return ok({ row: data });
    }

    // delete — التأكيد من الواجهة؛ الحذف هنا نهائي
    const { data, error } = await sb
      .from('reply_templates')
      .delete()
      .eq('id', cmd.id)
      .select('id')
      .single();
    if (error) return err(`supabase_error: ${error.message}`, 502);
    if (!data) return err('not_found: لا توجد عبارة بهذا المعرّف', 404);
    await logAudit({
      actor: email, action: 'bot_replies_delete', objectType: 'reply_templates',
      objectId: cmd.id, after: { deleted: true },
      ip, userAgent: req.headers.get('user-agent') || '', requestId: rid,
    });
    return ok({ deleted: cmd.id });
  },
);

/** PUT /api/bot/replies — تحديث مباشر (توافق مع العملاء). */
export const PUT = withApi(
  { name: 'bot_replies_put', minRole: 'admin', mutating: true, rate: { limit: 20, windowMs: 60000 } },
  async ({ body, email, rid, req }) => {
    const sb = service();
    if (!sb) return err('supabase_not_configured', 503);
    const parsed = updateSchema.safeParse(body);
    if (!parsed.success) return err(`invalid_body: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const cmd = parsed.data;
    const patch: Record<string, unknown> = { updated_at: new Date().toISOString() };
    if (cmd.text !== undefined) patch.text = cmd.text;
    if (cmd.category !== undefined) patch.category = cmd.category;
    if (cmd.sort_order !== undefined) patch.sort_order = cmd.sort_order;
    const { data, error } = await sb
      .from('reply_templates')
      .update(patch)
      .eq('id', cmd.id)
      .select('id,text,category,is_active,sort_order')
      .single();
    if (error) return err(`supabase_error: ${error.message}`, 502);
    if (!data) return err('not_found: لا توجد عبارة بهذا المعرّف', 404);
    await logAudit({
      actor: email, action: 'bot_replies_update', objectType: 'reply_templates',
      objectId: cmd.id, after: { via: 'PUT', fields: Object.keys(patch).filter((k) => k !== 'updated_at') },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '', requestId: rid,
    });
    return ok({ row: data });
  },
);

/** DELETE /api/bot/replies?id=N — حذف نهائي (admin+). */
export const DELETE = withApi(
  { name: 'bot_replies_delete', minRole: 'admin', mutating: true, rate: { limit: 20, windowMs: 60000 } },
  async ({ req, email, rid }) => {
    const sb = service();
    if (!sb) return err('supabase_not_configured', 503);
    const id = parseInt(req.nextUrl.searchParams.get('id') || '0', 10);
    if (!id || id <= 0) return err('invalid_id', 400);
    const { data, error } = await sb
      .from('reply_templates')
      .delete()
      .eq('id', id)
      .select('id')
      .single();
    if (error) return err(`supabase_error: ${error.message}`, 502);
    if (!data) return err('not_found: لا توجد عبارة بهذا المعرّف', 404);
    await logAudit({
      actor: email, action: 'bot_replies_delete', objectType: 'reply_templates',
      objectId: id, after: { deleted: true, via: 'DELETE' },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '', requestId: rid,
    });
    return ok({ deleted: id });
  },
);
