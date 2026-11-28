'use client';

/**
 * _parts.tsx — مساعدات وحدة إدارة الحسابات (ملف خاص داخل app/bot/accounts، ليس مساراً).
 * كل الرسم هنا SVG/CSS يدوي — لا مكتبات رسوم جديدة، وكل لون من نظام panel الموجود.
 */
import React from 'react';
import { Badge } from '@/components/ui';
import { Row } from '@/components/bot';
import type {
  AccountItem,
  AccountsStats,
  Stats24Bucket,
  Stats24Distribution,
  Stats24PerAccount,
} from '@/lib/bot/accounts-flow';

// ── الحالات الموحدة: أخضر/أخضر فاتح/أصفر/برتقالي/أحمر/رمادي — ألوان CSS/SVG فقط ──
export const STATUS_COLORS: Record<string, string> = {
  active: '#16a34a',
  ready: '#4ade80',
  stopped: '#eab308',
  needs_relogin: '#f97316',
  error: '#dc2626',
  disabled: '#8b98a9',
};

export const STATUS_LABELS_AR: Record<string, string> = {
  active: 'نشط',
  ready: 'جاهز',
  stopped: 'متوقف',
  needs_relogin: 'يحتاج إعادة مصادقة',
  error: 'خطأ',
  disabled: 'معطّل',
};

const STATUS_ORDER = ['active', 'ready', 'stopped', 'needs_relogin', 'error', 'disabled'];

export function statusLabel(s: string): string {
  return STATUS_LABELS_AR[s] || s;
}

export function statusColor(s: string): string {
  return STATUS_COLORS[s] || '#8b98a9';
}

export function statusBadgeTone(s: string): 'ok' | 'warn' | 'bad' | 'muted' {
  if (s === 'active' || s === 'ready') return 'ok';
  if (s === 'stopped' || s === 'needs_relogin') return 'warn';
  if (s === 'error') return 'bad';
  return 'muted';
}

export function isActiveStatus(s: string): boolean {
  return s === 'active' || s === 'ready';
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusBadgeTone(status)}>{statusLabel(status)}</Badge>;
}

export function ConnCell({ connected }: { connected: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`inline-block h-2.5 w-2.5 rounded-full ${connected ? 'bg-panel-ok' : 'bg-panel-muted'}`} />
      <span className={connected ? 'text-panel-ok' : 'text-panel-muted'}>{connected ? 'متصلة' : 'غير متصلة'}</span>
    </span>
  );
}

export function itemKey(it: AccountItem): string {
  return it.kind === 'panel' ? `panel:${it.row_id ?? 0}` : `env:${it.prefix ?? ''}`;
}

// ── الأوقات: مطلق بالـlocale العربي + نسبي «منذ…» ──
export function relAge(seconds?: number | null): string {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 5) return 'الآن';
  if (seconds < 60) return `منذ ${Math.floor(seconds)} ثانية`;
  const m = Math.floor(seconds / 60);
  if (m < 60) return `منذ ${m} دقيقة`;
  const h = Math.floor(m / 60);
  if (h < 24) return `منذ ${h} ساعة`;
  const d = Math.floor(h / 24);
  return `منذ ${d} يوم`;
}

export function relFromEpoch(epoch?: number | null): string {
  if (!epoch || epoch <= 0) return '—';
  return relAge(Math.max(0, Math.floor(Date.now() / 1000) - epoch));
}

export function fmtEpoch(epoch?: number | null): string {
  if (!epoch || epoch <= 0) return '—';
  return new Date(epoch * 1000).toLocaleString('ar');
}

export function fmtEpochTime(epoch?: number | null): string {
  if (!epoch || epoch <= 0) return '—';
  return new Date(epoch * 1000).toLocaleTimeString('ar');
}

// ── قيم الأقسام الديناميكية من /detail — {label:value} مع دعم null ──
export function formatDetailValue(k: string, v: unknown): React.ReactNode {
  if (v === null || v === undefined) return <span className="text-panel-muted">—</span>;
  if (typeof v === 'boolean') return v ? 'نعم' : 'لا';
  if (typeof v === 'number') {
    // طوابع زمنية (ثوانٍ epoch) للمفاتيح الزمنية فقط — الباقي أعداد تُعرض كما هي
    if (v >= 1_000_000_000 && /(_at$|_ts$|time$|since$|وقت|آخر|أُضيف|في\b)/.test(k)) return fmtEpoch(v);
    return String(v);
  }
  if (typeof v === 'string') return v === '' ? <span className="text-panel-muted">—</span> : v;
  return JSON.stringify(v);
}

export function DetailSection({ title, data }: { title: string; data?: Record<string, string | number | boolean | null> }) {
  const entries = data && typeof data === 'object' ? Object.entries(data) : [];
  return (
    <div className="rounded-xl border border-panel-border bg-panel-bg p-3">
      <h4 className="mb-1 text-xs font-bold text-panel-accent">{title}</h4>
      {entries.length === 0 ? (
        <div className="text-xs text-panel-muted">لا بيانات في هذا القسم</div>
      ) : (
        entries.map(([k, v]) => (
          <Row key={k} k={k}>
            {formatDetailValue(k, v)}
          </Row>
        ))
      )}
    </div>
  );
}

// ── اشتقاق صادق من القائمة الحية عندما لا ترد stats/distribution من المحرك ──
export function deriveStats(items: AccountItem[]): AccountsStats {
  return {
    total: items.length,
    active: items.filter((i) => isActiveStatus(i.status)).length,
    connected: items.filter((i) => i.connected).length,
    disconnected: items.filter((i) => !i.connected).length,
    stopped: items.filter((i) => i.status === 'stopped').length,
    needs_relogin: items.filter((i) => i.status === 'needs_relogin').length,
    error: items.filter((i) => i.status === 'error').length,
    monitoring_on: items.filter((i) => i.monitoring_enabled === true).length,
    need_attention: items.filter((i) => i.status === 'needs_relogin' || i.status === 'error').length,
  };
}

export function sortDistribution(dist: Stats24Distribution[]): Stats24Distribution[] {
  return [...dist].sort((a, b) => {
    const ia = STATUS_ORDER.indexOf(a.status);
    const ib = STATUS_ORDER.indexOf(b.status);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });
}

export function deriveDistribution(items: AccountItem[]): Stats24Distribution[] {
  const counts = new Map<string, number>();
  for (const it of items) counts.set(it.status, (counts.get(it.status) || 0) + 1);
  return sortDistribution(Array.from(counts.entries()).map(([status, count]) => ({ status, count })));
}

// ── شريط توزيع الحالات الأفقي (CSS خالص) ──
export function DistributionBar({ dist }: { dist: Stats24Distribution[] }) {
  const total = dist.reduce((s, d) => s + d.count, 0);
  if (!total) return <div className="text-xs text-panel-muted">لا بيانات توزيع بعد</div>;
  return (
    <div>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-panel-border/40" role="img" aria-label="توزيع حالات الحسابات">
        {dist
          .filter((d) => d.count > 0)
          .map((d) => (
            <div
              key={d.status}
              style={{ width: `${(d.count / total) * 100}%`, backgroundColor: statusColor(d.status) }}
              title={`${statusLabel(d.status)}: ${d.count}`}
            />
          ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-panel-muted">
        {dist.map((d) => (
          <span key={d.status} className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: statusColor(d.status) }} />
            {statusLabel(d.status)}: {d.count} ({Math.round((d.count / total) * 100)}%)
          </span>
        ))}
      </div>
    </div>
  );
}

// ── مخطط أعمدة مصغّر SVG لنشاط 24 ساعة — أعمدة مكدسة بأربع سلاسل ──
const ACTIVITY_SERIES: Array<{ key: keyof Pick<Stats24Bucket, 'connected' | 'disconnected' | 'alerts' | 'errors'>; color: string; label: string }> = [
  { key: 'connected', color: '#16a34a', label: 'متصلة' },
  { key: 'disconnected', color: '#f97316', label: 'انقطاعات' },
  { key: 'alerts', color: '#eab308', label: 'تنبيهات' },
  { key: 'errors', color: '#dc2626', label: 'أخطاء' },
];

export function ActivityBars({ buckets }: { buckets: Stats24Bucket[] }) {
  if (!buckets.length) return <div className="text-xs text-panel-muted">لا بيانات نشاط 24 ساعة بعد</div>;
  const W = 760;
  const H = 170;
  const padL = 8;
  const padR = 8;
  const padT = 10;
  const padB = 22;
  const iw = W - padL - padR;
  const ih = H - padT - padB;
  const max = Math.max(1, ...buckets.map((b) => b.connected + b.disconnected + b.alerts + b.errors));
  const bw = iw / buckets.length;
  return (
    <div dir="ltr">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-44 w-full" role="img" aria-label="نشاط آخر 24 ساعة">
        <line x1={padL} y1={H - padB} x2={W - padR} y2={H - padB} stroke="#1e2a3a" strokeWidth="1" />
        {buckets.map((b, i) => {
          let y = H - padB;
          const x = padL + i * bw + Math.min(2, bw * 0.15);
          const w = Math.max(1, bw - Math.min(4, bw * 0.3));
          return (
            <g key={`${b.bucket}-${i}`}>
              {ACTIVITY_SERIES.map((s) => {
                const h = (b[s.key] / max) * ih;
                y -= h;
                if (h <= 0) return null;
                return (
                  <rect key={s.key} x={x} y={y} width={w} height={h} fill={s.color}>
                    <title>{`${s.label}: ${b[s.key]} (${b.bucket})`}</title>
                  </rect>
                );
              })}
              {i % 6 === 0 && (
                <text x={x + w / 2} y={H - padB + 15} fill="#8b98a9" fontSize="10" textAnchor="middle">
                  {b.bucket}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <div className="mt-1 flex flex-wrap justify-center gap-x-4 gap-y-1 text-[11px] text-panel-muted" dir="rtl">
        {ACTIVITY_SERIES.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: s.color }} />
            {s.label}
          </span>
        ))}
      </div>
    </div>
  );
}

// ── قائمة أعلى الحسابات نشاطاً — شرطات تقدم ملونة ──
export function PerAccountBars({ rows }: { rows: Stats24PerAccount[] }) {
  const top = [...rows].sort((a, b) => b.events - a.events).slice(0, 8);
  if (!top.length) return <div className="text-xs text-panel-muted">لا نشاط مسجل بعد</div>;
  const max = Math.max(1, ...top.map((r) => r.events));
  return (
    <div className="space-y-2.5">
      {top.map((r) => {
        const color = r.errors > 0 ? '#dc2626' : r.alerts > 0 ? '#eab308' : '#16a34a';
        const parts: string[] = [`${r.events} حدث`];
        if (r.alerts > 0) parts.push(`${r.alerts} تنبيه`);
        if (r.errors > 0) parts.push(`${r.errors} خطأ`);
        return (
          <div key={r.name}>
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate text-panel-text">{r.name}</span>
              <span className="shrink-0 text-panel-muted">{parts.join(' · ')}</span>
            </div>
            <div className="mt-1 h-2 overflow-hidden rounded-full bg-panel-border/40">
              <div className="h-full rounded-full" style={{ width: `${Math.max(2, (r.events / max) * 100)}%`, backgroundColor: color }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}
