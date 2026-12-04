"use client";
/* Small charts for the Insights page, drawn in SVG/HTML (no chart library).
   Palette: the validated categorical slots (blue, orange, aqua, yellow, magenta), assigned to an entity and kept
   the same on every chart: Published = blue, In review = orange, Draft / sent back = aqua, Pending retirement =
   yellow, Retired = magenta. The light hues sit under 3:1 on white, so every chart has a legend with numbers and
   a table view. Text never takes a series color. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export const SERIES = { blue: "#257de0", orange: "#f47230", aqua: "#00b894", yellow: "#f2a600", magenta: "#ee7fac" } as const;
const TEXT_ON = (c: string) => (c === SERIES.blue ? "#ffffff" : "#191919");   // a label inside a fill
const GRID = "#ebebeb", AXIS = "#6b6b6b";

export type Part = { key: string; label: string; value: number; color: string };

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

const fmt = (n: number) => n.toLocaleString();
const niceMax = (v: number) => {
  if (v <= 4) return 4;
  const p = 10 ** Math.floor(Math.log10(v));
  return ([1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v) ?? 10 * p);
};

export function Legend({ parts, showValues = true }: { parts: Part[]; showValues?: boolean }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-neutral-600">
      {parts.map((p) => (
        <span key={p.key} className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px]" style={{ background: p.color }} />
          {p.label}{showValues && <span className="tabular-nums text-ink">{fmt(p.value)}</span>}
        </span>
      ))}
    </div>
  );
}

/** One whole split into parts (tall segmented bar): share printed inside a block when it fits. */
export function SegmentedBar({ parts, label }: { parts: Part[]; label: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<string | null>(null);
  const total = parts.reduce((s, p) => s + p.value, 0);
  const shown = parts.filter((p) => p.value > 0);
  const gaps = Math.max(0, shown.length - 1) * 2;
  const h = hover ? parts.find((p) => p.key === hover) : null;
  return (
    <div>
      <div ref={ref} role="img" aria-label={`${label}: ${parts.map((p) => `${p.label} ${p.value}`).join(", ")}`} className="flex h-7 gap-[2px]">
        {total === 0 ? <div className="h-full w-full rounded bg-neutral-100" /> : shown.map((p) => {
          const pw = ((w - gaps) * p.value) / total;
          const share = `${Math.round((p.value / total) * 100)}%`;
          return (
            <div key={p.key} onMouseEnter={() => setHover(p.key)} onMouseLeave={() => setHover(null)}
              className="flex h-full items-center rounded px-2 text-xs font-medium tabular-nums transition-opacity"
              style={{ width: pw, background: p.color, color: TEXT_ON(p.color), opacity: hover && hover !== p.key ? 0.55 : 1 }}>
              {pw > share.length * 7 + 16 && share}
            </div>
          );
        })}
      </div>
      <div className="mt-2 min-h-[18px] text-xs text-muted">
        {h ? <span><span className="font-medium text-ink">{h.label}</span> · {fmt(h.value)} of {fmt(total)} ({Math.round((h.value / Math.max(total, 1)) * 100)}%)</span> : <Legend parts={parts} />}
      </div>
    </div>
  );
}

/** Stacked weekly columns with a hover tooltip. */
export function StackedColumns({ rows, series, xLabel }: {
  rows: { key: string; label: string; values: Record<string, number> }[];
  series: { key: string; label: string; color: string }[];
  xLabel?: (i: number) => boolean;
}) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const H = 200, top = 8, bottom = 24, left = 28;
  const plotW = Math.max(0, w - left), plotH = H - top - bottom;
  const totals = rows.map((r) => series.reduce((s, x) => s + (r.values[x.key] ?? 0), 0));
  const max = niceMax(Math.max(1, ...totals));
  const ticks = [0, max / 2, max];
  const band = rows.length ? plotW / rows.length : 0;
  const bw = Math.min(24, band * 0.6);
  const y = (v: number) => top + plotH - (v / max) * plotH;
  return (
    <div ref={ref} className="relative">
      {w > 0 && (
        <svg width={w} height={H} role="img" aria-label="Decisions per week">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={left} x2={w} y1={y(t)} y2={y(t)} stroke={GRID} />
              <text x={left - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill={AXIS} style={{ fontVariantNumeric: "tabular-nums" }}>{fmt(t)}</text>
            </g>
          ))}
          {rows.map((r, i) => {
            const x = left + i * band + (band - bw) / 2;
            let acc = 0;
            const segs = series.map((s) => ({ s, v: r.values[s.key] ?? 0 })).filter((x) => x.v > 0);
            return (
              <g key={r.key} opacity={hover !== null && hover !== i ? 0.45 : 1}>
                {segs.map(({ s, v }, j) => {
                  const y0 = y(acc), y1 = y(acc + v);
                  acc += v;
                  const last = j === segs.length - 1;
                  const hgt = Math.max(0, y0 - y1 - (last ? 0 : 2));          // 2px surface gap between segments
                  const r4 = last ? Math.min(4, hgt, bw / 2) : 0;
                  const yt = y1 + (last ? 0 : 2);
                  return <path key={s.key} fill={s.color}
                    d={`M${x},${yt + hgt} V${yt + r4} Q${x},${yt} ${x + r4},${yt} H${x + bw - r4} Q${x + bw},${yt} ${x + bw},${yt + r4} V${yt + hgt} Z`} />;
                })}
                {(xLabel ? xLabel(i) : true) && <text x={x + bw / 2} y={H - 6} textAnchor="middle" fontSize={11} fill={AXIS}>{r.label}</text>}
                <rect x={left + i * band} y={top} width={band} height={plotH} fill="transparent"
                  onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
              </g>
            );
          })}
        </svg>
      )}
      {hover !== null && rows[hover] && (
        <div className="pointer-events-none absolute z-10 rounded-lg border border-line bg-white px-3 py-2 text-xs shadow-md"
          style={{ left: Math.min(Math.max(0, left + hover * band + band / 2 - 80), Math.max(0, w - 170)), top: 0, width: 170 }}>
          <p className="mb-1 font-medium text-ink">Week of {rows[hover].label}</p>
          {series.map((s) => (
            <p key={s.key} className="flex items-center gap-1.5 text-neutral-600">
              <span className="size-2 rounded-[2px]" style={{ background: s.color }} />{s.label}
              <span className="ml-auto tabular-nums text-ink">{fmt(rows[hover].values[s.key] ?? 0)}</span>
            </p>
          ))}
          <p className="mt-1 flex border-t border-line pt-1 text-neutral-600">Total<span className="ml-auto tabular-nums text-ink">{fmt(totals[hover])}</span></p>
        </div>
      )}
    </div>
  );
}

/** Horizontal bars, one series: value at the tip. */
export function Bars({ rows, color = SERIES.blue, label }: { rows: { label: string; value: number }[]; color?: string; label: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div role="img" aria-label={`${label}: ${rows.map((r) => `${r.label} ${r.value}`).join(", ")}`} className="space-y-2">
      {rows.map((r) => (
        <div key={r.label} className="grid grid-cols-[110px_1fr] items-center gap-3 text-xs" title={`${r.label}: ${fmt(r.value)}`}>
          <span className="truncate text-neutral-600">{r.label}</span>
          <span className="flex items-center gap-2">
            {r.value > 0 && <span className="h-3.5 rounded-r" style={{ width: `${(r.value / max) * 85}%`, background: color }} />}
            <span className="tabular-nums text-ink">{fmt(r.value)}</span>
          </span>
        </div>
      ))}
    </div>
  );
}

/** Share of a whole on a same-hue track. */
export function Meter({ value, total, color = SERIES.blue }: { value: number; total: number; color?: string }) {
  const p = total ? value / total : 0;
  return (
    <div className="h-2 w-full rounded-full" style={{ background: "#cce3fd" }} role="meter" aria-valuenow={Math.round(p * 100)} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full rounded-full" style={{ width: `${p * 100}%`, background: color }} />
    </div>
  );
}

export function Tile({ label, value, sub, warn }: { label: string; value: ReactNode; sub?: ReactNode; warn?: boolean }) {
  return (
    <div className="rounded-2xl border border-line bg-white p-4">
      <p className="text-[13px] text-muted">{label}</p>
      <p className="mt-1 text-[28px] font-semibold leading-tight text-ink">{value}</p>
      {sub && <p className={cn("mt-1 text-xs", warn ? "text-orange-700" : "text-muted")}>{sub}</p>}
    </div>
  );
}
