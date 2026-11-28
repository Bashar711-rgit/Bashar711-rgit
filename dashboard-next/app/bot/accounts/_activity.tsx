'use client';

/**
 * _activity.tsx — لوح سجل نشاط الحساب مع pagination حقيقية عبر /api/bot/accounts/activity
 * (server-side على المحرك: limit ≤ 50، offset ≥ 0). يُستخدم في نافذة مستقلة وداخل نافذة التفاصيل.
 */
import React from 'react';
import { useApi, Btn, Badge, Spinner } from '@/components/ui';
import { fmtEpoch, relFromEpoch } from './_parts';
import type { AccountActivityData, AccountItem } from '@/lib/bot/accounts-flow';

function eventTone(event: string): 'ok' | 'warn' | 'bad' | 'muted' {
  const e = (event || '').toLowerCase();
  if (e.includes('error') || e.includes('fail') || e.includes('exception')) return 'bad';
  if (e.includes('alert') || e.includes('disconnect') || e.includes('rate') || e.includes('relogin')) return 'warn';
  if (e.includes('connect') || e.includes('ready') || e.includes('active') || e.includes('start') || e.includes('spawn')) return 'ok';
  return 'muted';
}

export default function ActivityPanel({
  item,
  limit = 20,
  heightClass = 'max-h-96',
}: {
  item: AccountItem;
  limit?: number;
  heightClass?: string;
}) {
  const [offset, setOffset] = React.useState(0);
  const [switching, setSwitching] = React.useState(false);
  const q =
    item.kind === 'panel'
      ? `kind=panel&row_id=${item.row_id ?? 0}`
      : `kind=env&prefix=${encodeURIComponent(item.prefix || '')}`;
  const { data, error, loading, reload } = useApi<AccountActivityData>(
    `/api/bot/accounts/activity?${q}&limit=${limit}&offset=${offset}`,
  );
  React.useEffect(() => {
    setSwitching(false);
  }, [data]);

  const events = data?.events ?? [];
  const total = data?.total ?? 0;
  const pageNum = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));

  const go = (next: number) => {
    setSwitching(true);
    setOffset(next);
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-panel-muted">
        <span>
          إجمالي الأحداث: <b className="text-panel-text">{data ? total : '—'}</b>
          {data && events.length > 0 ? ` — تُعرض ${offset + 1}–${offset + events.length}` : ''}
        </span>
        <div className="flex items-center gap-2">
          {(loading || switching) && <Spinner />}
          <Btn variant="ghost" onClick={() => { setSwitching(true); reload(); }}>تحديث</Btn>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-panel-bad/40 bg-panel-bad/10 p-2 text-xs text-panel-bad">فشل جلب السجل: {error}</div>
      )}

      {!error && loading && !data ? (
        <div className="text-xs text-panel-muted">جارٍ تحميل السجل من المحرك…</div>
      ) : !error && events.length === 0 ? (
        <div className="text-xs text-panel-muted">لا أحداث مسجلة لهذا الحساب بعد</div>
      ) : (
        <div className={`${heightClass} space-y-1.5 overflow-y-auto rounded-lg border border-panel-border/60 bg-panel-bg p-2`}>
          {events.map((ev) => (
            <div key={ev.id} className="rounded-lg border border-panel-border/40 bg-panel-surface p-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Badge tone={eventTone(ev.event)}>{ev.event}</Badge>
                <span className="text-[11px] text-panel-muted">
                  {fmtEpoch(ev.created_at)} — {relFromEpoch(ev.created_at)}
                </span>
              </div>
              {ev.detail && <div className="mt-1 break-words text-xs text-panel-text">{ev.detail}</div>}
              <div className="mt-1 text-[11px] text-panel-muted">المصدر: {ev.source}</div>
            </div>
          ))}
        </div>
      )}

      <div className="flex items-center justify-between gap-2 text-xs">
        <Btn variant="ghost" disabled={offset === 0 || loading || switching} onClick={() => go(Math.max(0, offset - limit))}>
          السابق
        </Btn>
        <span className="text-panel-muted">
          صفحة {pageNum}/{totalPages} — pagination حقيقية على المحرك
        </span>
        <Btn variant="ghost" disabled={!data?.has_more || loading || switching} onClick={() => go(offset + limit)}>
          التالي
        </Btn>
      </div>
    </div>
  );
}
