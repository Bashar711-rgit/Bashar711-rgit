'use client';

import React from 'react';
import { useApi, useMe, Card, Btn, Modal, Gate, Input, TextArea, Badge, Spinner } from '@/components/ui';
import { OkText, ErrorText } from '@/components/bot';

/**
 * إدارة الردود الجاهزة (زر «رد» في التنبيهات) — جدول reply_templates حصراً.
 * عرض متعدد الأسطر صحيح + إضافة/تعديل/حذف (بتأكيد) + تفعيل/تعطيل +
 * تغيير الترتيب بالسحب + تصنيفات + بحث. أي تعديل يظهر للمشرفين في
 * تيليجرام عند الضغط التالي (المحرك يقرأ القاعدة بلا كاش).
 */

type ReplyRow = {
  id: number;
  text: string;
  category: string | null;
  is_active: boolean;
  sort_order: number | null;
  created_at: string | null;
  updated_at: string | null;
};

type Mode = { kind: 'create' } | { kind: 'edit'; row: ReplyRow } | null;

/** أزرار السحب: عناصر HTML الأصلية (draggable) — بلا مكتبات إضافية. */
function useDragReorder(
  rows: ReplyRow[],
  onCommit: (orderedIds: number[]) => Promise<void>,
) {
  const [dragId, setDragId] = React.useState<number | null>(null);
  const [overId, setOverId] = React.useState<number | null>(null);

  const onDragStart = (id: number) => setDragId(id);
  const onDragEnter = (id: number) => {
    if (dragId !== null && id !== dragId) setOverId(id);
  };
  const onDragEnd = async () => {
    const from = dragId;
    const to = overId;
    setDragId(null);
    setOverId(null);
    if (from === null || to === null || from === to) return;
    const ids = rows.map((r) => r.id);
    const fromIdx = ids.indexOf(from);
    const toIdx = ids.indexOf(to);
    if (fromIdx < 0 || toIdx < 0) return;
    ids.splice(toIdx, 0, ids.splice(fromIdx, 1)[0]);
    await onCommit(ids);
  };
  return { dragId, overId, onDragStart, onDragEnter, onDragEnd };
}

export default function BotAlertsReplies() {
  const { me } = useMe();
  const canEdit = me && ['admin', 'super_admin'].includes(me.role);
  const { data, error, reload, loading } = useApi<{ rows: ReplyRow[]; total: number }>(
    '/api/bot/replies',
    60000,
  );
  const rows = data?.rows || [];

  const [mode, setMode] = React.useState<Mode>(null);
  const [deleting, setDeleting] = React.useState<ReplyRow | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [okMsg, setOkMsg] = React.useState<string | null>(null);
  const [errMsg, setErrMsg] = React.useState<string | null>(null);
  const [search, setSearch] = React.useState('');
  const [category, setCategory] = React.useState('');
  const [form, setForm] = React.useState<{ text: string; category: string }>({
    text: '',
    category: '',
  });

  const commitReorder = async (orderedIds: number[]) => {
    setBusy(true);
    setErrMsg(null);
    setOkMsg(null);
    try {
      const res = await fetch('/api/bot/replies/reorder', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: orderedIds }),
      });
      const j = await res.json();
      if (!res.ok || !j.ok) {
        setErrMsg(j.error || 'فشل حفظ الترتيب');
        await reload();
      } else {
        setOkMsg('تم حفظ الترتيب الجديد');
        await reload();
      }
    } catch (e) {
      setErrMsg(String(e));
    } finally {
      setBusy(false);
    }
  };

  const { dragId, overId, onDragStart, onDragEnter, onDragEnd } = useDragReorder(rows, commitReorder);

  const filtered = rows.filter((r) => {
    if (category && (r.category || '') !== category) return false;
    if (search && !r.text.includes(search.trim())) return false;
    return true;
  });

  const categories = Array.from(new Set(rows.map((r) => (r.category || '').trim()).filter(Boolean)));

  const openCreate = () => {
    setForm({ text: '', category: category || '' });
    setMode({ kind: 'create' });
  };
  const openEdit = (row: ReplyRow) => {
    setForm({ text: row.text, category: row.category || '' });
    setMode({ kind: 'edit', row });
  };

  const submit = async () => {
    if (!mode) return;
    setBusy(true);
    setErrMsg(null);
    setOkMsg(null);
    try {
      const body =
        mode.kind === 'create'
          ? { action: 'create', text: form.text, category: form.category }
          : { action: 'update', id: mode.row.id, text: form.text, category: form.category };
      const res = await fetch('/api/bot/replies', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const j = await res.json();
      if (!res.ok || !j.ok) {
        setErrMsg(j.error || 'فشل الحفظ');
        return;
      }
      setOkMsg(mode.kind === 'create' ? 'أُضيفت العبارة — تظهر للمشرفين فوراً' : 'حُفظ التعديل — يظهر للمشرفين فوراً');
      setMode(null);
      await reload();
    } catch (e) {
      setErrMsg(String(e));
    } finally {
      setBusy(false);
    }
  };

  const toggle = async (row: ReplyRow) => {
    setBusy(true);
    setErrMsg(null);
    setOkMsg(null);
    try {
      const res = await fetch('/api/bot/replies/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: row.id, is_active: !row.is_active }),
      });
      const j = await res.json();
      if (!res.ok || !j.ok) setErrMsg(j.error || 'فشل التغيير');
      else {
        setOkMsg(row.is_active ? 'عُطّلت العبارة — اختفت من قائمة المشرفين' : 'فُعّلت العبارة');
        await reload();
      }
    } catch (e) {
      setErrMsg(String(e));
    } finally {
      setBusy(false);
    }
  };

  const doDelete = async () => {
    if (!deleting) return;
    setBusy(true);
    setErrMsg(null);
    try {
      const res = await fetch(`/api/bot/replies?id=${deleting.id}`, { method: 'DELETE' });
      const j = await res.json();
      if (!res.ok || !j.ok) setErrMsg(j.error || 'فشل الحذف');
      else {
        setOkMsg('حُذفت العبارة نهائياً');
        setDeleting(null);
        await reload();
      }
    } catch (e) {
      setErrMsg(String(e));
    } finally {
      setBusy(false);
    }
  };

  const activeCount = rows.filter((r) => r.is_active).length;

  return (
    <main className="mx-auto max-w-5xl px-4 py-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-black text-panel-text">الردود الجاهزة — زر «رد»</h1>
          <p className="mt-1 text-xs text-panel-muted">
            العبارات التي تظهر للمشرفين عند الضغط على زر «رد» في التنبيهات.
            التفعيل والتعديل يظهران فوراً دون إعادة تشغيل المحرك.
          </p>
        </div>
        <Gate role={me?.role} min="admin">
          <Btn onClick={openCreate} disabled={busy}>+ إضافة عبارة</Btn>
        </Gate>
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Badge tone="ok">فعّالة: {activeCount}</Badge>
        <Badge tone="muted">الإجمالي: {rows.length}</Badge>
        <Badge tone={dragId !== null ? 'warn' : 'muted'}>
          اسحب الصفوف لتغيير الترتيب
        </Badge>
        <div className="ms-auto flex flex-wrap items-center gap-2">
          <Input
            placeholder="بحث في النصوص…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-44"
            aria-label="بحث في الردود"
          />
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-lg border border-panel-border bg-panel-surface px-2 py-1.5 text-xs text-panel-text"
            aria-label="تصفية التصنيف"
          >
            <option value="">كل التصنيفات</option>
            {categories.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </div>
      </div>

      {okMsg && <div className="mb-3"><OkText>{okMsg}</OkText></div>}
      {errMsg && <div className="mb-3"><ErrorText>{errMsg}</ErrorText></div>}
      {error && <div className="mb-3"><ErrorText>{error}</ErrorText></div>}

      <Card title={`القائمة (${filtered.length})`}>
        {loading && !rows.length ? (
          <div className="flex justify-center py-8"><Spinner /></div>
        ) : filtered.length === 0 ? (
          <p className="py-8 text-center text-sm text-panel-muted">
            لا توجد عبارات {search || category ? 'مطابقة للبحث' : 'بعد'}.
          </p>
        ) : (
          <ul className="flex flex-col gap-2" role="list" aria-label="قائمة الردود الجاهزة">
            {filtered.map((row, idx) => (
              <li
                key={row.id}
                draggable={Boolean(canEdit)}
                onDragStart={() => onDragStart(row.id)}
                onDragEnter={() => onDragEnter(row.id)}
                onDragOver={(e) => e.preventDefault()}
                onDragEnd={onDragEnd}
                className={`flex items-start gap-3 rounded-xl border p-3 transition-colors ${
                  dragId === row.id
                    ? 'border-panel-accent bg-panel-accent/10'
                    : overId === row.id
                      ? 'border-panel-accent/60 bg-panel-accent/5'
                      : 'border-panel-border bg-panel-surface'
                }`}
                aria-label={`رد ${idx + 1}`}
              >
                <span
                  className="mt-1 cursor-grab select-none text-panel-muted"
                  title="اسحب لتغيير الترتيب"
                  aria-hidden="true"
                >
                  ⠿
                </span>
                <span className="mt-1 min-w-8 rounded-md bg-panel-accent/10 px-2 py-0.5 text-center text-xs font-black text-panel-accent">
                  {row.sort_order ?? '—'}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="whitespace-pre-wrap break-words text-sm leading-6 text-panel-text">
                    {row.text}
                  </p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-panel-muted">
                    {row.category ? <Badge tone="muted">{row.category}</Badge> : null}
                    <Badge tone={row.is_active ? 'ok' : 'bad'}>
                      {row.is_active ? 'فعّالة' : 'معطّلة'}
                    </Badge>
                    {row.updated_at ? (
                      <span>آخر تعديل: {new Date(row.updated_at).toLocaleString('ar')}</span>
                    ) : null}
                  </div>
                </div>
                {canEdit && (
                  <div className="flex shrink-0 flex-col gap-1">
                    <Btn onClick={() => openEdit(row)} disabled={busy} variant="ghost">تعديل</Btn>
                    <Btn
                      onClick={() => toggle(row)}
                      disabled={busy}
                      variant={row.is_active ? 'ghost' : 'ok'}
                    >
                      {row.is_active ? 'تعطيل' : 'تفعيل'}
                    </Btn>
                    <Btn onClick={() => setDeleting(row)} disabled={busy} variant="danger">حذف</Btn>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Modal
        open={mode !== null}
        title={mode?.kind === 'edit' ? 'تعديل عبارة' : 'إضافة عبارة جديدة'}
        onClose={() => setMode(null)}
      >
        <div className="flex flex-col gap-3">
          <label className="text-xs text-panel-muted">
            نص العبارة (متعدد الأسطر — يظهر للمشرف كما هو)
            <TextArea
              rows={6}
              value={form.text}
              onChange={(e) => setForm((f) => ({ ...f, text: e.target.value }))}
              placeholder={'السلام عليكم\nتبشر نسوي لك…'}
              className="mt-1 w-full"
            />
          </label>
          <label className="text-xs text-panel-muted">
            التصنيف (اختياري — للتنظيم في اللوحة فقط)
            <Input
              value={form.category}
              onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}
              placeholder="مثال: بحث"
              className="mt-1 w-full"
            />
          </label>
          <div className="flex items-center justify-end gap-2">
            <Btn onClick={() => setMode(null)} disabled={busy} variant="ghost">إلغاء</Btn>
            <Btn
              onClick={submit}
              disabled={busy || !form.text.trim()}
              variant="ok"
            >
              {busy ? 'جارٍ الحفظ…' : 'حفظ'}
            </Btn>
          </div>
        </div>
      </Modal>

      <Modal open={deleting !== null} title="تأكيد الحذف" onClose={() => setDeleting(null)}>
        <p className="text-sm text-panel-text">
          حذف نهائي للعبارة:
        </p>
        <p className="mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap rounded-lg border border-panel-border p-2 text-sm text-panel-muted">
          {deleting?.text}
        </p>
        <p className="mt-2 text-xs text-panel-muted">لا يمكن التراجع عن الحذف.</p>
        <div className="mt-4 flex items-center justify-end gap-2">
          <Btn onClick={() => setDeleting(null)} disabled={busy} variant="ghost">تراجع</Btn>
          <Btn onClick={doDelete} disabled={busy} variant="danger">
            {busy ? 'جارٍ الحذف…' : 'حذف نهائي'}
          </Btn>
        </div>
      </Modal>
    </main>
  );
}
