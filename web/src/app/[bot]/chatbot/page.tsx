"use client";
import { BookOpenCheck, FileUp, Link2, RefreshCw, Search } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { API, api, useApi } from "@/lib/api";
import type { CbCategories, CbEntry, CbOverview } from "@/lib/cb";
import { useUrlState } from "@/lib/url-state";
import { useBot } from "@/components/shell";
import { Badge, Button, Card, Empty, ErrorNote, inputCls, Loading, Page, PageHeader, useToast } from "@/components/ui";
import { cn } from "@/lib/utils";

export default function ChatbotKbPage() {
  const bot = useBot();
  const toast = useToast();
  const [cat, setCat] = useUrlState<string>("category", "");
  const [q, setQ] = useUrlState<string>("q", "");
  const o = useApi<CbOverview>(`/api/chatbots/${bot}/chatbot/overview`);
  const cats = useApi<CbCategories>(`/api/chatbots/${bot}/chatbot/categories`);
  const list = useApi<CbEntry[]>(`/api/chatbots/${bot}/chatbot/entries?view=kb${cat ? `&category_id=${cat}` : ""}${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`);
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<"" | "load" | "sync">("");
  const d = o.data;
  const reload = () => { o.reload(); cats.reload(); list.reload(); };

  const load = async (f: File, replace: boolean) => {
    setBusy("load");
    try {
      const r = await fetch(`${API}/api/chatbots/${bot}/chatbot/import${replace ? "?replace=true" : ""}`, { method: "POST", body: f, credentials: "include",
        headers: { "Content-Type": "application/octet-stream" } });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : `Could not load the document (${r.status})`);
      toast(`Loaded ${j.entries} entries in ${j.categories} categories; ${j.matched} follow a KB Curation article`);
      setCat("");
      reload();
    } catch (e) { toast((e as Error).message, true); } finally { setBusy(""); if (file.current) file.current.value = ""; }
  };
  const sync = async () => {
    setBusy("sync");
    try {
      const r = await api<{ checked: number; proposals: number }>(`/api/chatbots/${bot}/chatbot/sync`, { body: {} });
      toast(r.proposals ? `${r.proposals} ${r.proposals === 1 ? "change" : "changes"} to review` : `Checked ${r.checked} articles. The chatbot KB is in step.`);
      reload();
    } catch (e) { toast((e as Error).message, true); } finally { setBusy(""); }
  };
  const pick = (replace: boolean) => {
    if (replace && !window.confirm("Start the chatbot KB over from a new document? Its entries, categories and links are replaced. Published versions are kept.")) return;
    if (file.current) { file.current.dataset.replace = replace ? "1" : ""; file.current.click(); }
  };

  const empty = d && d.entries === 0 && d.waiting === 0 && !d.imported;
  return (
    <Page wide>
      <PageHeader title="Chatbot knowledge base" description="What the chatbot answers from, by category. It follows KB Curation: a change published there shows up here for review."
        actions={d && !empty && (
          <div className="flex gap-2">
            <Button onClick={sync} busy={busy === "sync"}><RefreshCw className="size-4" /> Check against KB Curation</Button>
            {d.is_admin && <Button onClick={() => pick(true)} busy={busy === "load"}><FileUp className="size-4" /> Load a new document</Button>}
          </div>
        )} />
      <input ref={file} type="file" accept=".docx" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) load(f, e.target.dataset.replace === "1"); }} />
      {(o.error || list.error) && <ErrorNote>{o.error || list.error}</ErrorNote>}
      {!d ? (!o.error && <Loading />) : empty ? (
        <Card>
          <Empty icon={<BookOpenCheck className="size-5" />} title="The chatbot KB is empty"
            action={d.is_admin ? <Button variant="primary" onClick={() => pick(false)} busy={busy === "load"}><FileUp className="size-4" /> Load the chatbot&apos;s Word document</Button> : undefined}>
            {d.is_admin ? "Load the Word document the chatbot uses today. Each \"If asked questions about …\" block becomes an entry, filed under a category and linked to KB Curation automatically."
              : "An admin needs to load the chatbot's Word document first."}
          </Empty>
        </Card>
      ) : (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-4">
            {[["Entries", d.entries, null], ["Follow a KB Curation article", d.follows_article, null],
              ["Waiting for review", d.waiting, `/${bot}/chatbot/review`], ["Not published yet", d.unpublished, `/${bot}/chatbot/publish`]].map(([l, n, href]) => {
              const body = <><p className="text-xs text-muted">{l}</p><p className="mt-0.5 text-xl font-semibold tabular-nums">{n}</p></>;
              return href ? <Link key={l as string} href={href as string} className="rounded-2xl border border-line bg-white px-4 py-3 hover:border-neutral-300">{body}</Link>
                : <div key={l as string} className="rounded-2xl border border-line bg-white px-4 py-3">{body}</div>;
            })}
          </div>
          <div className="grid grid-cols-[280px_minmax(0,1fr)] items-start gap-5">
            <Card className="p-2">
              <button onClick={() => setCat("")} className={cn("flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-[13px] font-medium", !cat ? "bg-ink text-white" : "hover:bg-neutral-100")}>
                All <span className="tabular-nums opacity-70">{d.entries}</span>
              </button>
              {cats.data?.categories.map((c) => (
                <button key={c.id} onClick={() => setCat(String(c.id))} title={c.links.length ? `Follows: ${c.links.map((l) => l.path).join("; ")}` : "Not linked to KB Curation"}
                  className={cn("mt-0.5 flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-[13px]", cat === String(c.id) ? "bg-ink text-white" : "hover:bg-neutral-100")}>
                  <span className="min-w-0 flex-1 truncate">{c.name.split(" > ").slice(-2).join(" › ")}</span>
                  {c.waiting > 0 && <span className="rounded-full bg-brand px-1.5 text-[11px] font-semibold text-white">{c.waiting}</span>}
                  {c.links.length === 0 && <span className={cn("size-1.5 shrink-0 rounded-full", cat === String(c.id) ? "bg-white" : "bg-orange-400")} />}
                  <span className="shrink-0 tabular-nums opacity-70">{c.entries}</span>
                </button>
              ))}
              <Link href={`/${bot}/chatbot/links`} className="mt-2 flex items-center gap-1.5 border-t border-line px-3 pb-1 pt-3 text-xs font-medium text-ink hover:underline">
                <Link2 className="size-3.5" /> Categories and links
              </Link>
            </Card>
            <div className="min-w-0">
              <div className="relative mb-3">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-neutral-400" />
                <input className={cn(inputCls, "pl-9")} placeholder="Search the chatbot KB" value={q} onChange={(e) => setQ(e.target.value)} />
              </div>
              {!list.data ? <Loading /> : list.data.length === 0 ? (
                <Card><Empty icon={<Search className="size-5" />} title="No entries">{q ? "Try another search." : "Nothing in this category yet."}</Empty></Card>
              ) : (
                <Card className="divide-y divide-line">
                  {list.data.map((e) => (
                    <Link key={e.id} href={`/${bot}/chatbot/entry/${e.id}`} className="block px-5 py-4 hover:bg-subtle">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        {e.title}
                        {e.kind && <Badge tone="amber">Change in review</Badge>}
                        {e.article?.internal && <Badge tone="orange">Internal only in KB Curation</Badge>}
                      </p>
                      <p className="mt-0.5 text-xs text-muted">
                        {e.category}{e.article ? <> · Follows {e.article.number ?? "an article"}</> : <> · Not linked to an article</>}
                      </p>
                      <p className="mt-1.5 line-clamp-2 text-[13px] text-neutral-600">{e.excerpt}</p>
                    </Link>
                  ))}
                </Card>
              )}
            </div>
          </div>
        </>
      )}
    </Page>
  );
}
