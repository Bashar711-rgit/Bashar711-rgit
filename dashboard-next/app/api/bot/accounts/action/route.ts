import { z } from 'zod';
import { withApi } from '@/lib/api';
import { ok, err } from '@/lib/result';
import { accountAction } from '@/lib/bot/accounts-flow';
import type { AccountActionBody, AccountActionResultData, AccountActionName, AccountKind } from '@/lib/bot/accounts-flow';
import { logAudit } from '@/lib/audit';

export const dynamic = 'force-dynamic';

const panelRef = { kind: z.literal('panel'), row_id: z.number().int().positive() };
const envRef = { kind: z.literal('env'), prefix: z.string().min(1).max(100).regex(/^[\w.\-]+$/, 'prefix غير صالح') };

/**
 * Zod strict discriminated union — كل فرع يقفل الشكل بالكامل:
 * panel ⇒ row_id إلزامي وبلا prefix، env ⇒ prefix إلزامي وبلا row_id،
 * وكل فعل يفرض حقوله الإلزامية (enable للـtoggle، value للأولوية/الوصف…).
 */
const schema = z.discriminatedUnion('action', [
  z.object({ ...panelRef, action: z.literal('toggle'), enable: z.boolean() }).strict(),
  z.object({ ...panelRef, action: z.literal('stop') }).strict(),
  z.object({ ...panelRef, action: z.literal('reconnect') }).strict(),
  z.object({ ...panelRef, action: z.literal('test') }).strict(),
  z.object({ ...panelRef, action: z.literal('set_main'), value: z.boolean().optional() }).strict(),
  z.object({ ...panelRef, action: z.literal('set_priority'), value: z.number().int().min(0).max(100) }).strict(),
  z.object({ ...panelRef, action: z.literal('set_description'), value: z.string().max(500) }).strict(),
  z.object({ ...envRef, action: z.literal('toggle'), enable: z.boolean() }).strict(),
  z.object({ ...envRef, action: z.literal('stop') }).strict(),
  z.object({ ...envRef, action: z.literal('reconnect') }).strict(),
  z.object({ ...envRef, action: z.literal('test') }).strict(),
  z.object({ ...envRef, action: z.literal('set_main'), value: z.boolean().optional() }).strict(),
  z.object({ ...envRef, action: z.literal('set_priority'), value: z.number().int().min(0).max(100) }).strict(),
  z.object({ ...envRef, action: z.literal('set_description'), value: z.string().max(500) }).strict(),
]);

type ParsedAction = {
  kind: AccountKind;
  row_id?: number;
  prefix?: string;
  action: AccountActionName;
  enable?: boolean;
  value?: number | string;
};

type EngineActionRes = {
  ok?: boolean;
  result?: { success?: boolean; message?: string; data?: unknown };
  error?: string;
};

/**
 * POST /api/bot/accounts/action — أفعال تشغيلية فورية على حساب محدد (admin+).
 * يلف /service/accounts/action على المحرك عبر بوابة الخدمة، مع تدقيق لكل فعل
 * في audit_logs (القيم النصية تُموه آلياً بواسطة logAudit/maskValue).
 * toggle/stop/reconnect/test/set_main/set_priority/set_description — كلها admin
 * (super_admin غير مطلوب هنا)، والحذف يبقى في مسار /row الموجود.
 */
export const POST = withApi(
  { name: 'bot_accounts_action', minRole: 'admin', mutating: true, rate: { limit: 30, windowMs: 60000 } },
  async ({ body, email, rid, req }) => {
    const parsed = schema.safeParse(body);
    if (!parsed.success) return err(`invalid_body: ${parsed.error.issues[0]?.message || 'validation'}`, 400);
    const cmd = parsed.data as ParsedAction;

    const engineBody: AccountActionBody = {
      kind: cmd.kind,
      action: cmd.action,
      ...(cmd.kind === 'panel' ? { row_id: cmd.row_id } : { prefix: cmd.prefix }),
      ...(cmd.enable !== undefined ? { enable: cmd.enable } : {}),
      ...(cmd.value !== undefined ? { value: cmd.value } : {}),
    };

    const res = await accountAction(engineBody);
    const d = (res.data || {}) as EngineActionRes;
    const unreachable = res.status === 0 || Boolean(res.error);

    // التدقيق: الناتج فقط — القيم النصية (وصف) تُموه آلياً في logAudit
    const outcome = unreachable
      ? `unreachable:${res.error || 'timeout'}`
      : d.ok
        ? d.result?.success === true
          ? 'ok'
          : `failed:${d.result?.message || 'unknown'}`
        : String(d.error || `engine_${res.status}`);
    await logAudit({
      actor: email,
      action: `bot_accounts_action_${cmd.action}`,
      objectType: cmd.kind === 'panel' ? 'panel_accounts' : 'engine_env_account',
      objectId: cmd.kind === 'panel' ? cmd.row_id : cmd.prefix,
      after: {
        outcome,
        ...(cmd.enable !== undefined ? { enable: cmd.enable } : {}),
        ...(cmd.value !== undefined ? { value: cmd.value } : {}),
      },
      ip: (req.headers.get('x-forwarded-for') || 'local').split(',')[0].trim(),
      userAgent: req.headers.get('user-agent') || '',
      requestId: rid,
    });

    if (unreachable) {
      const disabled = Boolean(res.error && res.error.startsWith('service_disabled'));
      return err(disabled ? res.error as string : `engine_unreachable: ${res.error || 'timeout'}`, disabled ? 503 : 504);
    }
    if (!res.data) return err(`engine_error_${res.status}`, res.status >= 400 ? res.status : 502);
    if (d.ok === false) return err(String(d.error || `engine_error_${res.status}`), 400);

    return ok<AccountActionResultData>({
      success: d.result?.success === true,
      message: d.result?.message || (d.result?.success === true ? 'نُفّذ على المحرك' : 'رفض المحرك العملية'),
      data: d.result?.data ?? null,
    });
  },
);
