"use client";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { useApi } from "@/lib/api";
import { useUrlState } from "@/lib/url-state";
import { KIND_LABEL, type SnInsights, type SnKind } from "@/lib/sn";
import { useBot } from "@/components/shell";
import { Card, ErrorNote, Loading, Page, PageHeader, Tabs } from "@/components/ui";
import { Bars, Legend, Meter, SERIES, SegmentedBar, StackedColumns, Tile, type Part } from "@/components/charts";

const RANGES = [{ value: "4", label: "4 weeks" }, { value: "12", label: "12 weeks" }, { value: "26", label: "26 weeks" }] as const;
type Range = (typeof RANGES)[number]["value"];
const DECISIONS = [
  { key: "sent_back", label: "Sent back", color: SERIES.aqua },
  { key: "published", label: "Published", color: SERIES.blue },
  { key: "retired", label: "Retired", color: SERIES.magenta },
];
const day = (s: string) => new Date(s).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : "—");
const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const ago = (days: number) => (days === 0 ? "today" : days === 1 ? "yesterday" : `${days} days ago`);
const duration = (h: number) => (h < 1 ? "under an hour" : h < 48 ? `${Math.round(h)} hours` : `${Math.round(h / 24)} days`);

function Section({ title, sub, action, children, className }: { title: string; sub?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <Card className={`min-w-0 p-5 ${className ?? ""}`}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink">{title}</h2>
          {sub && <p className="mt-0.5 text-xs text-muted">{sub}</p>}
        </div>
        {action}
      </div>
      {children}
    </Card>
  );
}

export default function SnInsightsPage() {
  const bot = useBot();
  const [range, setRange] = useUrlState<Range>("weeks", "12");
  const q = useApi<SnInsights>(`/api/chatbots/${bot}/servicenow/insights?weeks=${range}`);
  const d = q.data;
  return (
    <Page wide>
      <PageHeader title="Insights" description="How healthy this knowledge base is, whether review keeps up, and how the web pages and AI are doing."
        actions={<Tabs value={range} onChange={setRange} items={RANGES.map((r) => ({ value: r.value, label: r.label }))} />} />
      {q.error && <ErrorNote>{q.error}</ErrorNote>}
      {!d ? (!q.error && <Loading />) : <Body d={d} bot={bot} />}
    </Page>
  );
}

function Body({ d, bot }: { d: SnInsights; bot: string }) {
  const [table, setTable] = useState(false);
  const states: Part[] = [
    { key: "published", label: "Published", value: d.articles.published, color: SERIES.blue },
    { key: "review", label: "In review", value: d.articles.review, color: SERIES.orange },
    { key: "draft", label: "Draft", value: d.articles.draft, color: SERIES.aqua },
    { key: "pending_retirement", label: "Pending retirement", value: d.articles.pending_retirement, color: SERIES.yellow },
    { key: "retired", label: "Retired", value: d.articles.retired, color: SERIES.magenta },
  ];
  const ai: Part[] = [
    { key: "accepted", label: "Accepted", value: d.ai.accepted, color: SERIES.blue },
    { key: "waiting", label: "Waiting", value: d.ai.waiting, color: SERIES.orange },
    { key: "rejected", label: "Turned down", value: d.ai.rejected, color: SERIES.aqua },
  ];
  const weeks = d.decisions.by_week.map((w) => ({ key: w.week, label: day(w.week), values: { published: w.published, sent_back: w.sent_back, retired: w.retired } }));
  const every = Math.ceil(weeks.length / 8);
  const oldest = d.todo.oldest[0];
  const rel = d.releases;
  const kinds = Object.entries(d.todo.kinds).sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0));

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Tile label="Live articles" value={d.live.toLocaleString()} sub={`${d.internal.toLocaleString()} internal only`} />
        <Tile label="Waiting in To do" value={d.todo.total.toLocaleString()} sub={oldest ? `Oldest waiting ${plural(oldest.days, "day")}` : "Nothing waiting"} warn={!!oldest && oldest.days > 30} />
        <Tile label={`Decisions, last ${d.weeks} weeks`} value={d.decisions.total.toLocaleString()} sub={d.decisions.people.length ? `By ${plural(d.decisions.people.length, "person", "people")}` : "No decisions yet"} />
        <Tile label="AI suggestions accepted" value={d.ai.accept_rate === null ? "—" : `${Math.round(d.ai.accept_rate * 100)}%`}
          sub={d.ai.suggested ? `${d.ai.accepted} of ${d.ai.accepted + d.ai.rejected} decided · ${d.ai.waiting} waiting` : "No suggestions in this period"} />
        <Tile label="Web pages readable" value={`${d.pages.ok}/${d.pages.total}`} sub={d.pages.error ? `${plural(d.pages.error, "page")} can't be read` : "All readable"} warn={d.pages.error > 0} />
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Section title="Review decisions per week" sub={`Published, sent back and retired, since ${day(d.since)}. Keeping an article published counts as published.`}
          action={<button onClick={() => setTable((t) => !t)} className="shrink-0 text-xs font-medium text-ink underline">{table ? "Show chart" : "Show table"}</button>}>
          {table ? (
            <table className="w-full text-xs">
              <thead><tr className="text-left text-muted"><th className="py-1 font-medium">Week of</th>{DECISIONS.map((s) => <th key={s.key} className="py-1 text-right font-medium">{s.label}</th>)}</tr></thead>
              <tbody>{weeks.map((w) => (
                <tr key={w.key} className="border-t border-line"><td className="py-1">{w.label}</td>
                  {DECISIONS.map((s) => <td key={s.key} className="py-1 text-right tabular-nums">{w.values[s.key as keyof typeof w.values]}</td>)}</tr>
              ))}</tbody>
            </table>
          ) : (
            <>
              <div className="mb-3"><Legend parts={DECISIONS.map((s) => ({ ...s, value: weeks.reduce((n, w) => n + w.values[s.key as keyof typeof w.values], 0) }))} /></div>
              <StackedColumns rows={weeks} series={DECISIONS} xLabel={(i) => (weeks.length - 1 - i) % every === 0} />
            </>
          )}
        </Section>

        <Section title="Knowledge base" sub={`${plural(d.total, "article")} in every state`}
          action={<Link href={`/${bot}/servicenow/kb`} className="shrink-0 text-xs font-medium text-ink underline">Open</Link>}>
          <SegmentedBar parts={states} label="Articles by state" />
          <dl className="mt-5 space-y-2 text-[13px]">
            <div className="flex justify-between"><dt className="text-muted">Internal only (staff, not students)</dt><dd className="tabular-nums">{d.internal}</dd></div>
            <div className="flex justify-between"><dt className="text-muted">Live but not updated in over a year</dt><dd className="tabular-nums">{d.stale.count}</dd></div>
          </dl>
          {d.stale.oldest.length > 0 && (
            <ul className="mt-2 space-y-1 text-xs">
              {d.stale.oldest.slice(0, 3).map((a) => (
                <li key={a.id} className="flex gap-2"><Link href={`/${bot}/servicenow/article/${a.id}`} className="min-w-0 flex-1 truncate hover:underline">{a.title}</Link>
                  <span className="shrink-0 text-muted">{Math.floor(a.days / 365)}+ yr</span></li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <div className="grid gap-5 lg:grid-cols-[repeat(3,minmax(0,1fr))]">
        <Section title="To do by age" sub="How long items have waited for a reviewer"
          action={<Link href={`/${bot}/servicenow`} className="shrink-0 text-xs font-medium text-ink underline">Open To do</Link>}>
          <Bars rows={d.todo.ages.map((a) => ({ label: a.label, value: a.count }))} label="To do by age" />
          {kinds.length > 0 && (
            <div className="mt-5 border-t border-line pt-3">
              <p className="mb-1.5 text-xs font-medium text-muted">What is waiting</p>
              <ul className="space-y-1 text-[13px]">{kinds.map(([k, n]) => (
                <li key={k} className="flex justify-between"><span>{KIND_LABEL[k as SnKind]?.label ?? k}</span><span className="tabular-nums">{n}</span></li>
              ))}</ul>
            </div>
          )}
        </Section>

        <Section title="AI suggestions" sub={`${plural(d.ai.suggested, "suggestion")} from changed web pages, last ${d.weeks} weeks`}>
          {d.ai.suggested ? <SegmentedBar parts={ai} label="AI suggestions by outcome" /> :
            <p className="rounded-xl bg-subtle px-3 py-4 text-center text-xs text-muted">No suggestions yet. They appear when a linked web page changes.</p>}
          <dl className="mt-5 space-y-2 text-[13px]">
            <div className="flex justify-between"><dt className="text-muted">Accepted, of those decided</dt><dd className="tabular-nums">{pct(d.ai.accepted, d.ai.accepted + d.ai.rejected)}</dd></div>
            <div className="flex justify-between"><dt className="text-muted">Typical time to a decision</dt><dd>{d.ai.median_hours === null ? "—" : duration(d.ai.median_hours)}</dd></div>
          </dl>
        </Section>

        <Section title="Kept current by a web page" sub="Live articles whose category, or the article itself, has a linked web page"
          action={<Link href={`/${bot}/servicenow/web-pages`} className="shrink-0 text-xs font-medium text-ink underline">Web pages</Link>}>
          <p className="mb-2 text-[28px] font-semibold leading-none">{pct(d.coverage.covered, d.coverage.live)}</p>
          <Meter value={d.coverage.covered} total={d.coverage.live} />
          <p className="mt-2 text-xs text-muted">{d.coverage.covered} of {plural(d.coverage.live, "live article")}</p>
          {d.coverage.gaps.length > 0 && (
            <div className="mt-4 border-t border-line pt-3">
              <p className="mb-1.5 text-xs font-medium text-muted">Most live articles without a web page</p>
              <ul className="space-y-1 text-[13px]">{d.coverage.gaps.map((g) => (
                <li key={g.category_id} className="flex gap-2"><span className="min-w-0 flex-1 truncate" title={g.category}>{g.category.split(" > ").slice(-2).join(" › ")}</span><span className="shrink-0 tabular-nums">{g.articles}</span></li>
              ))}</ul>
            </div>
          )}
        </Section>
      </div>

      <div className="grid gap-5 lg:grid-cols-[repeat(3,minmax(0,1fr))]">
        <Section title="Web page checks" sub={`In this period. Checks that found no change aren't counted.${d.pages.last_checked ? ` Last check ${new Date(d.pages.last_checked).toLocaleString()}.` : ""}`}>
          <dl className="grid grid-cols-3 gap-2 text-center">
            {[["Page changed", d.pages.checks.changed], ["Full review", d.pages.checks.reviewed], ["Failed", d.pages.checks.error]].map(([l, n]) => (
              <div key={l} className="rounded-xl bg-subtle px-2 py-3"><dd className="text-lg font-semibold tabular-nums">{n}</dd><dt className="text-xs text-muted">{l}</dt></div>
            ))}
          </dl>
          {d.pages.broken.length > 0 ? (
            <div className="mt-4 border-t border-line pt-3">
              <p className="mb-1.5 text-xs font-medium text-muted">Needs attention</p>
              <ul className="space-y-1.5 text-[13px]">{d.pages.broken.map((p) => (
                <li key={p.id}><a href={p.url} target="_blank" rel="noreferrer" className="block truncate hover:underline">{p.title}</a>
                  <span className="text-xs text-orange-700">{p.status === "error" ? "Can't be read now" : "Readable again"}{p.failures > 0 && ` · failed ${plural(p.failures, "time")} in this period`}</span></li>
              ))}</ul>
            </div>
          ) : <p className="mt-4 text-xs text-muted">No page failed in this period.</p>}
        </Section>

        <Section title="Reviewers" sub={`Decisions per person, last ${d.weeks} weeks`}>
          {d.decisions.people.length ? (
            <Bars rows={d.decisions.people.map((p) => ({ label: p.name, value: p.count }))} label="Decisions per person" />
          ) : <p className="text-xs text-muted">No decisions in this period.</p>}
        </Section>

        {rel ? (
          <Section title="Releases" sub="What the chatbot reads"
            action={<Link href={`/${bot}/chatbot/publish`} className="shrink-0 text-xs font-medium text-ink underline">Publish</Link>}>
            {rel.latest ? (
              <p className="text-[13px]">Chatbot KB version <b>{rel.latest.number}</b>, published {ago(rel.latest.days)} by {rel.latest.by}.</p>
            ) : <p className="text-[13px]">Nothing published yet.</p>}
            <p className={`mt-1 text-xs ${rel.unreleased ? "text-orange-700" : "text-muted"}`}>
              {rel.unreleased ? `${plural(rel.unreleased, "approved change")} not published yet` : "Everything approved is published"}
            </p>
            {rel.recent.length > 0 && (
              <ul className="mt-4 space-y-1.5 border-t border-line pt-3 text-[13px]">{rel.recent.map((v) => (
                <li key={v.number} className="flex gap-2"><span className="w-8 shrink-0 font-medium">v{v.number}</span>
                  <span className="min-w-0 flex-1 truncate text-muted" title={v.note}>{v.note || "—"}</span>
                  <span className="shrink-0 text-xs text-muted">{day(v.at)}</span></li>
              ))}</ul>
            )}
          </Section>
        ) : (
          <Section title="Oldest in To do" sub="Waiting the longest">
            <ul className="space-y-1.5 text-[13px]">{d.todo.oldest.map((a) => (
              <li key={a.id} className="flex gap-2"><Link href={`/${bot}/servicenow/article/${a.id}`} className="min-w-0 flex-1 truncate hover:underline">{a.title}</Link>
                <span className="shrink-0 text-xs text-muted">{plural(a.days, "day")}</span></li>
            ))}</ul>
          </Section>
        )}
      </div>
      <p className="text-xs text-muted">Updated {new Date(d.generated_at).toLocaleString()}. Weeks start on Monday (UTC).</p>
    </div>
  );
}
