"use client";
import { ChevronDown, Plus, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import type { CbArticle, CbCategories, CbCategory } from "@/lib/cb";
import { useBot } from "@/components/shell";
import { Badge, Button, Card, ErrorNote, Loading, Page, PageHeader, useToast } from "@/components/ui";
import { cn } from "@/lib/utils";

export default function ChatbotLinksPage() {
  const bot = useBot();
  const toast = useToast();
  const q = useApi<CbCategories>(`/api/chatbots/${bot}/chatbot/categories`);
  const [open, setOpen] = useState<number | null>(null);
  const missing = useApi<CbArticle[]>(open ? `/api/chatbots/${bot}/chatbot/categories/${open}/missing` : null);
  const [busy, setBusy] = useState<string>("");
  const d = q.data;

  const save = async (c: CbCategory, body: { name?: string; sn_category_ids?: number[] }) => {
    setBusy(`c${c.id}`);
    try {
      await api(`/api/chatbots/${bot}/chatbot/categories/${c.id}`, { method: "PATCH", body });
      q.reload();
      if (open === c.id) missing.reload();
    } catch (e) { toast((e as Error).message, true); } finally { setBusy(""); }
  };
  const rename = (c: CbCategory) => {
    const name = window.prompt("Category name", c.name);
    if (name && name.trim() && name.trim() !== c.name) save(c, { name: name.trim() });
  };
  const add = async (a: CbArticle) => {
    setBusy(`a${a.id}`);
    try {
      await api(`/api/chatbots/${bot}/chatbot/suggest`, { body: { article_id: a.id } });
      toast("Sent to Chatbot review");
      missing.reload();
      q.reload();
    } catch (e) { toast((e as Error).message, true); } finally { setBusy(""); }
  };

  const unlinked = d?.categories.filter((c) => c.links.length === 0).length ?? 0;
  return (
    <Page wide>
      <PageHeader title="Categories and links" description="Each chatbot category follows one or more KB Curation categories. When an article in them is published, changed or retired, the chatbot KB gets a change to review." />
      {q.error && <ErrorNote>{q.error}</ErrorNote>}
      {!d ? (!q.error && <Loading />) : d.categories.length === 0 ? (
        <Card className="p-6 text-sm text-muted">No categories yet. Load the chatbot&apos;s document in <Link href={`/${bot}/chatbot`} className="font-medium text-ink underline">Chatbot knowledge base</Link> first.</Card>
      ) : (
        <>
          <p className="mb-3 text-[13px] text-muted">
            {d.categories.length} categories, linked automatically (by matching article titles, and by AI for the rest).
            {unlinked > 0 ? <span className="text-orange-700"> {unlinked} {unlinked === 1 ? "has" : "have"} no link, so nothing flows into {unlinked === 1 ? "it" : "them"}.</span> : " All are linked."}
          </p>
          <Card className="divide-y divide-line">
            {d.categories.map((c) => {
              const free = d.curation_categories.filter((x) => !c.links.some((l) => l.id === x.id));
              return (
                <div key={c.id} className="px-5 py-4">
                  <div className="flex items-start gap-4">
                    <div className="w-[300px] shrink-0">
                      <button onClick={() => rename(c)} title="Rename" className="text-left text-sm font-medium hover:underline">{c.name}</button>
                      <p className="mt-0.5 text-xs text-muted">
                        {c.entries} {c.entries === 1 ? "entry" : "entries"}{c.waiting > 0 && <> · <Link href={`/${bot}/chatbot/review`} className="font-medium text-brand">{c.waiting} in review</Link></>}
                        {" · "}{c.origin === "document" ? "Grouped from the chatbot document" : "Mirrors a KB Curation category"}
                      </p>
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="mb-1.5 text-xs text-muted">Follows in KB Curation <span className="text-neutral-400">· linked by {c.linked_by === "Title match" ? "matching titles" : c.linked_by}</span></p>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {c.links.length === 0 && <Badge tone="orange">Not linked</Badge>}
                        {c.links.map((l) => (
                          <span key={l.id} className="inline-flex items-center gap-1 rounded-full bg-neutral-100 py-0.5 pl-2.5 pr-1 text-xs">
                            {l.path}
                            <button aria-label={`Stop following ${l.path}`} onClick={() => save(c, { sn_category_ids: c.links.filter((x) => x.id !== l.id).map((x) => x.id) })}
                              className="rounded-full p-0.5 text-neutral-500 hover:bg-neutral-200 hover:text-ink"><X className="size-3" /></button>
                          </span>
                        ))}
                        <select aria-label={`Add a KB Curation category to ${c.name}`} value="" disabled={busy === `c${c.id}`}
                          onChange={(e) => e.target.value && save(c, { sn_category_ids: [...c.links.map((l) => l.id), Number(e.target.value)] })}
                          className="h-7 max-w-[220px] rounded-full border border-dashed border-neutral-300 bg-white px-2 text-xs text-neutral-600">
                          <option value="">+ Add a category</option>
                          {free.map((x) => <option key={x.id} value={x.id}>{x.path}</option>)}
                        </select>
                      </div>
                    </div>
                    {c.not_in_chatbot > 0 && (
                      <button onClick={() => setOpen(open === c.id ? null : c.id)} className="flex shrink-0 items-center gap-1 text-xs font-medium text-ink hover:underline">
                        {c.not_in_chatbot} not in the chatbot KB <ChevronDown className={cn("size-3.5 transition-transform", open === c.id && "rotate-180")} />
                      </button>
                    )}
                  </div>
                  {open === c.id && (
                    <div className="mt-3 rounded-xl bg-subtle p-3">
                      <p className="mb-2 text-xs text-muted">Published in the linked KB Curation categories, but not in the chatbot KB. Adding one sends it to Chatbot review.</p>
                      {!missing.data ? <Loading /> : (
                        <ul className="divide-y divide-line rounded-lg border border-line bg-white">
                          {missing.data.map((a) => (
                            <li key={a.id} className="flex items-center gap-3 px-3 py-2 text-[13px]">
                              <div className="min-w-0 flex-1">
                                <Link href={`/${bot}/servicenow/article/${a.id}`} className="block truncate font-medium hover:underline">{a.title}</Link>
                                <span className="block truncate text-xs text-muted">{a.number} · {a.category}</span>
                              </div>
                              <Button size="sm" busy={busy === `a${a.id}`} onClick={() => add(a)}><Plus className="size-3.5" /> Add</Button>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </Card>
        </>
      )}
    </Page>
  );
}
