"use client";
import { ChevronRight, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button, Card, ErrorNote, inputCls, Label, Loading, Modal, Page, PageHeader, useToast } from "@/components/ui";

type User = { id: number; name: string; is_admin: boolean; kb_ids: number[]; cat_ids: number[] };
type Bot = { id: number; key: string; name: string };
type Cat = { id: number; chatbot_id: number; parent_id: number | null; path: string; depth: number };
type Grant = { kb_ids: number[]; cat_ids: number[] };

/** One checklist per knowledge base: "Whole knowledge base", or some categories (each brings its subcategories). Nothing ticked: no access. */
function Access({ bots, cats, value, onChange }: { bots: Bot[]; cats: Cat[]; value: Grant; onChange: (g: Grant) => void }) {
  const toggle = (ids: number[], id: number, on: boolean) => (on ? [...ids, id] : ids.filter((x) => x !== id));
  const parentTicked = (c: Cat): boolean => {
    const parent = cats.find((p) => p.id === c.parent_id);
    return !!parent && (value.cat_ids.includes(parent.id) || parentTicked(parent));
  };
  // Ticking the last unticked subcategory ticks the parent instead (it covers them all), and so on up the tree
  const tick = (c: Cat, on: boolean) => {
    let ids = toggle(value.cat_ids, c.id, on);
    for (let p = cats.find((x) => x.id === c.parent_id); on && p; p = cats.find((x) => x.id === p!.parent_id)) {
      const kids = cats.filter((k) => k.parent_id === p!.id).map((k) => k.id);
      if (!kids.every((k) => ids.includes(k))) break;
      ids = [...ids.filter((x) => !kids.includes(x)), p.id];
    }
    onChange({ ...value, cat_ids: ids });
  };
  // Parents start collapsed, except those holding a ticked subcategory, so nothing ticked is hidden
  const [open, setOpen] = useState<Set<number>>(() => {
    const s = new Set<number>();
    for (const id of value.cat_ids)
      for (let p = cats.find((x) => x.id === id)?.parent_id; p != null; p = cats.find((x) => x.id === p)?.parent_id) s.add(p);
    return s;
  });
  const hasKids = new Set(cats.map((c) => c.parent_id));
  const hidden = (c: Cat): boolean => {
    const p = cats.find((x) => x.id === c.parent_id);
    return !!p && (!open.has(p.id) || hidden(p));
  };
  const flip = (id: number) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <div className="space-y-3">
      {bots.map((b) => {
        const whole = value.kb_ids.includes(b.id);
        return (
          <div key={b.id} className="rounded-lg border border-line p-2.5">
            <p className="mb-1 text-[13px] font-medium">{b.name}</p>
            <label className="flex items-center gap-1.5 py-0.5 text-[13px]">
              <input type="checkbox" checked={whole} onChange={(e) => onChange({ ...value, kb_ids: toggle(value.kb_ids, b.id, e.target.checked) })} />
              Whole knowledge base
            </label>
            <div className="scroll-thin max-h-48 overflow-y-auto">
              {cats.filter((c) => c.chatbot_id === b.id && !hidden(c)).map((c) => {
                const included = whole || parentTicked(c);   // shown ticked and locked: access comes from above
                const name = c.path.split(" > ").pop();
                return (
                  <div key={c.id} className="flex items-center gap-1 py-0.5 text-[13px]" style={{ paddingLeft: c.depth * 16 }}>
                    {hasKids.has(c.id) ? (
                      <button type="button" aria-expanded={open.has(c.id)} aria-label={`${open.has(c.id) ? "Collapse" : "Expand"} ${name}`} onClick={() => flip(c.id)}
                        className="shrink-0 rounded p-0.5 text-neutral-500 hover:bg-neutral-100 hover:text-ink">
                        <ChevronRight className={cn("size-3.5 transition-transform", open.has(c.id) && "rotate-90")} />
                      </button>
                    ) : <span className="w-[18px] shrink-0" />}
                    <label className={cn("flex items-center gap-1.5", included && "text-muted")}>
                      <input type="checkbox" checked={included || value.cat_ids.includes(c.id)} disabled={included}
                        onChange={(e) => tick(c, e.target.checked)} />
                      {name}
                    </label>
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** What a user can open, in a few words, for the table. */
function summary(u: User, bots: Bot[], cats: Cat[]): string {
  if (u.is_admin) return "All knowledge bases";
  const parts = bots.flatMap((b) => {
    if (u.kb_ids.includes(b.id)) return [`${b.name}: everything`];
    const n = cats.filter((c) => c.chatbot_id === b.id && u.cat_ids.includes(c.id)).length;
    return n ? [`${b.name}: ${n} ${n === 1 ? "category" : "categories"}`] : [];
  });
  return parts.join(" · ") || "No access";
}

/* Replaced by Access (whole KB or some categories):
function KbBoxes({ bots, value, onChange }: { bots: Bot[]; value: number[]; onChange: (ids: number[]) => void }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1">
      {bots.map((b) => (
        <label key={b.id} className="flex items-center gap-1.5 text-[13px]">
          <input type="checkbox" checked={value.includes(b.id)} onChange={(e) => onChange(e.target.checked ? [...value, b.id] : value.filter((x) => x !== b.id))} />
          {b.name}
        </label>
      ))}
    </div>
  );
}
*/

export default function UsersPage() {
  const toast = useToast();
  const { data: users, error, reload } = useApi<User[]>("/api/admin/users");
  const { data: bots } = useApi<Bot[]>("/api/chatbots");
  const { data: cats } = useApi<Cat[]>("/api/admin/categories");
  const { data: me } = useApi<{ id: number }>("/api/me");
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<User | null>(null);

  const patch = async (u: User, body: Partial<User>, done: string) => {
    try { await api(`/api/admin/users/${u.id}`, { method: "PATCH", body }); reload(); toast(done); } catch (e) { toast((e as Error).message, true); }
  };
  const remove = async (u: User) => {
    if (!confirm(`Delete ${u.name}?\n\nThey are signed out everywhere. To give them a new password, add them again with the same name.`)) return;
    try { await api(`/api/admin/users/${u.id}`, { method: "DELETE" }); reload(); toast(`${u.name} deleted.`); } catch (e) { toast((e as Error).message, true); }
  };

  return (
    <Page>
      <PageHeader title="Users" description="Who can sign in, and what each person can open: a whole knowledge base, or only some of its categories. Admins open everything and manage users."
        actions={<Button variant="primary" onClick={() => setAdding(true)}><Plus className="size-4" /> Add user</Button>} />
      {error && <ErrorNote>{error}</ErrorNote>}
      {!error && (!users || !bots || !cats) ? <Loading /> : users && bots && cats && (
        <Card className="overflow-hidden">
          <table className="w-full text-left text-[13px]">
            <thead className="border-b border-line bg-subtle text-xs text-muted">
              <tr><th className="py-2.5 pl-5 pr-3 font-medium">Name</th><th className="px-3 font-medium">Knowledge bases</th><th className="w-24 px-3 font-medium">Admin</th><th className="w-14" /></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {users.map((u) => {
                const self = u.id === me?.id;
                return (
                  <tr key={u.id} className="hover:bg-subtle">
                    <td className="py-3 pl-5 pr-3 font-medium">{u.name}{self && <span className="ml-1.5 text-xs font-normal text-muted">(you)</span>}</td>
                    <td className="px-3 py-3">
                      <span className={cn(u.is_admin && "text-muted")}>{summary(u, bots, cats)}</span>
                      {!u.is_admin && <button onClick={() => setEditing(u)} className="ml-2 text-xs font-medium text-blue-700 hover:underline">Edit</button>}
                    </td>
                    <td className="px-3 py-3">
                      <input type="checkbox" aria-label={`${u.name} is an admin`} checked={u.is_admin} disabled={self}
                        title={self ? "You can't remove your own admin access." : undefined}
                        onChange={(e) => patch(u, { is_admin: e.target.checked }, e.target.checked ? `${u.name} is now an admin.` : `${u.name} is no longer an admin.`)} />
                    </td>
                    <td className="px-3 py-2.5">
                      {!self && <button aria-label={`Delete ${u.name}`} onClick={() => remove(u)} className="rounded-lg p-1.5 text-neutral-400 hover:bg-orange-50 hover:text-orange-600"><Trash2 className="size-3.5" /></button>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      )}
      {editing && bots && cats && (
        <EditAccess user={editing} bots={bots} cats={cats} onClose={() => setEditing(null)}
          onSave={async (g) => { await patch(editing, g, `Access updated for ${editing.name}.`); setEditing(null); }} />
      )}
      {adding && bots && cats && <AddUser bots={bots} cats={cats} onClose={() => setAdding(false)} onDone={(name) => { setAdding(false); reload(); toast(`${name} added.`); }} />}
    </Page>
  );
}

function EditAccess({ user, bots, cats, onClose, onSave }: { user: User; bots: Bot[]; cats: Cat[]; onClose: () => void; onSave: (g: Grant) => Promise<void> }) {
  const [grant, setGrant] = useState<Grant>({ kb_ids: user.kb_ids, cat_ids: user.cat_ids });
  const [busy, setBusy] = useState(false);
  const save = async () => { setBusy(true); try { await onSave(grant); } finally { setBusy(false); } };
  return (
    <Modal title={`Access for ${user.name}`} width="max-w-lg" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={busy} onClick={save}>Save</Button></>}>
      <Access bots={bots} cats={cats} value={grant} onChange={setGrant} />
    </Modal>
  );
}

function AddUser({ bots, cats, onClose, onDone }: { bots: Bot[]; cats: Cat[]; onClose: () => void; onDone: (name: string) => void }) {
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [grant, setGrant] = useState<Grant>({ kb_ids: [], cat_ids: [] });
  const [isAdmin, setIsAdmin] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const u = await api<User>("/api/admin/users", { body: { name, password, is_admin: isAdmin, ...grant } });
      onDone(u.name);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Modal title="Add user" width="max-w-lg" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" busy={busy} disabled={!name.trim() || password.length < 8} onClick={save}>Add user</Button></>}>
      <Label>Name</Label>
      <input autoFocus className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Jane Doe" />
      <div className="h-3" />
      <Label>Starting password</Label>
      <input type="password" autoComplete="new-password" className={inputCls} value={password} onChange={(e) => setPassword(e.target.value)} />
      <p className="mt-1.5 text-xs text-muted">At least 8 characters. Give it to them; they can change it in Settings.</p>
      <div className="h-4" />
      <label className="flex items-center gap-1.5 text-[13px] font-medium"><input type="checkbox" checked={isAdmin} onChange={(e) => setIsAdmin(e.target.checked)} /> Admin</label>
      {!isAdmin && <><div className="h-3" /><Label>Access</Label><Access bots={bots} cats={cats} value={grant} onChange={setGrant} /></>}
      {err && <p className="mt-3 text-sm text-orange-600">{err}</p>}
    </Modal>
  );
}
