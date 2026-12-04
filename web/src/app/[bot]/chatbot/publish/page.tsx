"use client";
import { CheckCircle2, Download, Info, Rocket } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { API, api, useApi } from "@/lib/api";
import type { CbDraft, CbOverview, CbVersion } from "@/lib/cb";
import { useBot } from "@/components/shell";
import { ChangeList } from "@/components/changes";
import { Badge, Button, Card, Empty, ErrorNote, Loading, Page, PageHeader, Tabs, useToast } from "@/components/ui";
import { cn, dateTime } from "@/lib/utils";

type Kind = "all" | "added" | "modified" | "removed";

export default function ChatbotPublishPage() {
  const bot = useBot();
  const toast = useToast();
  const draft = useApi<CbDraft>(`/api/chatbots/${bot}/chatbot/draft`);
  const versions = useApi<CbVersion[]>(`/api/chatbots/${bot}/chatbot/versions`);
  const o = useApi<CbOverview>(`/api/chatbots/${bot}/chatbot/overview`);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState<Kind>("all");
  const [limit, setLimit] = useState(40);
  const d = draft.data;
  const admin = !!o.data?.is_admin;

  const publish = async () => {
    setBusy(true);
    try {
      const v = await api<CbVersion>(`/api/chatbots/${bot}/chatbot/publish`, { body: { note } });
      toast(`Chatbot KB version ${v.number} is published`);
      setNote("");
      draft.reload();
      versions.reload();
    } catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
  };
  const summary = d ? [[d.counts.added, "new"], [d.counts.modified, "changed"], [d.counts.removed, "removed"]].filter(([n]) => n).map(([n, w]) => `${n} ${w}`).join(", ") : "";
  const shown = d?.changes.filter((c) => kind === "all" || c.change === kind) ?? [];

  return (
    <Page>
      <PageHeader title="Publish the chatbot KB" description="Saves the approved chatbot knowledge base as a numbered version." />
      <div className="mb-5 flex gap-2.5 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-[13px] text-blue-900">
        <Info className="mt-0.5 size-4 shrink-0" />
        <p>Published versions are kept here in KB Curation. <b>The live chatbot is not connected yet</b>, so publishing does not change what students see. You can download any version.</p>
      </div>
      {draft.error && <ErrorNote>{draft.error}</ErrorNote>}
      {!d ? (!draft.error && <Loading />) : (
        <div className="grid grid-cols-[minmax(0,1fr)_320px] items-start gap-6">
          <div className="min-w-0">
            {d.changes.length === 0 ? (
              <Card>
                <Empty icon={<CheckCircle2 className="size-5" />} title={d.base_version ? `Everything approved is in version ${d.base_version}` : "Nothing to publish yet"}
                  action={d.waiting_review > 0 && <Link href={`/${bot}/chatbot/review`}><Button variant="primary">Open Chatbot review ({d.waiting_review})</Button></Link>}>
                  {d.total === 0 ? "Load the chatbot's document first." : "Approve changes in Chatbot review, then come back to publish a new version."}
                </Empty>
              </Card>
            ) : (
              <>
                <div className="mb-3 flex items-center justify-between">
                  <Tabs value={kind} onChange={(v) => { setKind(v); setLimit(40); }} items={[{ value: "all", label: "All changes", count: d.changes.length }, { value: "added", label: "Added", count: d.counts.added }, { value: "modified", label: "Modified", count: d.counts.modified }, { value: "removed", label: "Removed", count: d.counts.removed }]} />
                  <span className="text-xs text-muted">{d.base_version ? `Compared with version ${d.base_version}` : "First version"}</span>
                </div>
                <ChangeList changes={shown.slice(0, limit)} openFirst={d.changes.length > 12 ? 0 : 3} />
                {shown.length > limit && <button onClick={() => setLimit((l) => l + 100)} className="mt-3 w-full rounded-xl border border-line py-2.5 text-[13px] font-medium text-neutral-600 hover:bg-subtle">Show more ({shown.length - limit} remaining)</button>}
              </>
            )}

            <h2 className="mb-2 mt-8 text-sm font-semibold">Version history</h2>
            {!versions.data ? <Loading /> : versions.data.length === 0 ? <p className="text-[13px] text-muted">No version published yet.</p> : (
              <Card className="divide-y divide-line">
                {versions.data.map((v, i) => (
                  <div key={v.id} className="flex items-center gap-4 px-5 py-3.5">
                    <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold", i === 0 ? "bg-ink text-white" : "bg-neutral-100 text-neutral-600")}>v{v.number}</span>
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-2 truncate text-[13px] font-medium">{v.note || `Version ${v.number}`} {i === 0 && <Badge tone="green" dot>Latest</Badge>}</p>
                      <p className="text-xs text-muted">{dateTime(v.created_at)} · {v.created_by} · {v.stats.total ?? 0} entries</p>
                    </div>
                    <div className="flex shrink-0 gap-1.5 text-xs">
                      {(["docx", "md", "json"] as const).map((f) => (
                        <a key={f} href={`${API}/api/chatbots/${bot}/chatbot/export?format=${f}&version=${v.number}`} target="_blank" rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-line px-2 py-1 font-medium hover:bg-subtle"><Download className="size-3" />{f === "docx" ? "Word" : f === "md" ? "Markdown" : "JSON"}</a>
                      ))}
                    </div>
                  </div>
                ))}
              </Card>
            )}
          </div>

          <Card className="p-5">
            <p className="text-[11px] font-medium uppercase tracking-wider text-muted">Next version</p>
            <p className="mt-1 text-3xl font-semibold tracking-tight">v{d.next_version}</p>
            <p className="mt-2 text-[13px]">{summary || "No changes"}</p>
            <div className="mt-3 flex justify-between border-t border-line pt-3 text-[13px]"><span className="text-muted">Entries after publishing</span><span className="font-semibold tabular-nums">{d.total}</span></div>
            {d.waiting_review > 0 && (
              <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">{d.waiting_review} {d.waiting_review === 1 ? "change is" : "changes are"} still in <Link href={`/${bot}/chatbot/review`} className="underline">Chatbot review</Link> and {d.waiting_review === 1 ? "isn't" : "aren't"} included.</p>
            )}
            <textarea className="mt-4 h-20 w-full resize-none rounded-[10px] border border-line px-3 py-2 text-[13px] outline-none placeholder:text-neutral-400 focus:border-neutral-400" placeholder="What is in this version? (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
            <Button variant="primary" className="mt-3 w-full" busy={busy} disabled={!admin || d.changes.length === 0} onClick={publish}>
              <Rocket className="size-4" /> {d.changes.length === 0 ? "Nothing new to publish" : `Publish version ${d.next_version}`}
            </Button>
            <p className="mt-2 text-center text-xs text-muted">{admin ? "Creates a permanent, read-only version." : "Only admins can publish."}</p>
          </Card>
        </div>
      )}
    </Page>
  );
}
