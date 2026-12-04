"""The chatbot's own knowledge base, kept in step with KB Curation.

Import: the chatbot's Word document becomes entries, each filed under a chatbot category. An entry whose title
matches a published KB Curation article follows that article and sits in a category that mirrors the article's
category; the rest are grouped by the AI and their groups linked to the KB Curation categories on the same subject.

Flow: when a person publishes or retires an article in KB Curation, the entries that follow it get a proposed change
(or a new entry is proposed). Nothing in the chatbot KB changes until a reviewer approves it here. Publishing saves a
numbered snapshot inside the app; the live chatbot is not touched."""
from __future__ import annotations

import difflib
import json
import re

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import publish as web_publish, sn_ai
from .cb_docx import parse
from .models import Activity, CbCategory, CbEntry, CbEntryEvent, CbVersion, Chatbot, SnArticle, SnCategory, now

LIVE_ARTICLE = ("published", "pending_retirement")       # an article students can see today
INTERNAL = "Internal only"
IN_KB = ("live",)                                         # entry states that are part of the chatbot KB
OTHER = "Other (from the chatbot document)"
UNFILED = "No category"
CLOSE = 0.86                                              # how alike two titles must be to count as the same article
IMG = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$")


class CbError(Exception):
    pass


def record(db: Session, bot_id: int, action: str, actor: str, summary: str, **detail) -> None:
    db.add(Activity(chatbot_id=bot_id, area="chatbot", action=action, actor=actor, summary=summary, detail=detail))


def log(db: Session, e: CbEntry, action: str, actor: str = "system", **detail) -> None:
    db.add(CbEntryEvent(entry_id=e.id, action=action, actor=actor, detail=detail))


def norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def article_text(a: SnArticle) -> tuple[str, str]:
    """The article's published text as the chatbot would get it: no image lines (the chatbot KB is text only)."""
    lines = [ln for ln in (a.content or "").split("\n") if not IMG.match(ln.strip())]
    return (a.title or "").strip(), "\n".join(lines).strip()


def is_internal(a: SnArticle) -> bool:
    return INTERNAL in (a.labels or [])


def has_proposal(e: CbEntry) -> bool:
    return e.p_kind is not None


def clear_proposal(e: CbEntry) -> None:
    e.p_kind = e.p_title = e.p_content = e.p_reason = e.p_source_title = e.p_source_content = None
    e.p_edited = False


def todo_clause():
    return CbEntry.p_kind.is_not(None) & CbEntry.status.in_(("live", "proposed"))


def waiting(db: Session, bot_id: int) -> int:
    return db.scalar(select(func.count()).select_from(CbEntry).where(CbEntry.chatbot_id == bot_id, todo_clause())) or 0


# ── carrying a change in an article over to the entry that follows it ────────────────────────────────────────────

def _key(line: str) -> str:
    return norm(re.sub(r"^\s*(?:#{2,3} |- |\d+\. )", "", line))


def merge_delta(entry: str, old: str | None, new: str) -> tuple[str, bool]:
    """Apply what changed between two versions of an article (old → new) to the entry's own text.
    Returns (text, True) when every changed passage was found in the entry, so its other wording stays as it is;
    otherwise (new, False): the entry and the article have drifted apart, and the article's text is proposed whole."""
    if old is None:
        return new, False
    E, O, N = entry.split("\n"), old.split("\n"), new.split("\n")
    ek, ok = [_key(x) for x in E], [_key(x) for x in O]

    def locate(keys: list[str]) -> int | None:
        if not any(keys):
            return None
        hits = [i for i in range(len(ek) - len(keys) + 1) if ek[i:i + len(keys)] == keys]
        return hits[0] if len(hits) == 1 else None

    edits: list[tuple[int, int, list[str]]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, O, N, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag in ("replace", "delete"):
            at = locate(ok[i1:i2])
            if at is None:
                return new, False
            edits.append((at, at + (i2 - i1), N[j1:j2]))
        else:                                             # insert: anchor on the line before it, else the line after
            before = locate([ok[i1 - 1]]) if i1 > 0 else None
            after = locate([ok[i1]]) if i1 < len(O) else None
            if before is not None:
                edits.append((before + 1, before + 1, N[j1:j2]))
            elif after is not None:
                edits.append((after, after, N[j1:j2]))
            else:
                return new, False
    edits.sort()
    if any(a[1] > b[0] for a, b in zip(edits, edits[1:])):
        return new, False
    for start, end, lines in reversed(edits):
        E[start:end] = lines
    return "\n".join(E).strip(), True


# ── categories ───────────────────────────────────────────────────────────────────────────────────────────────────

def _sn_cats(db: Session, bot_id: int) -> dict[int, SnCategory]:
    return {c.id: c for c in db.scalars(select(SnCategory).where(SnCategory.chatbot_id == bot_id))}


def _ancestors(cats: dict[int, SnCategory], cid: int | None) -> list[int]:
    """The category and its parents, nearest first."""
    out: list[int] = []
    while cid in cats and cid not in out:
        out.append(cid)
        cid = cats[cid].parent_id
    return out


def target_category(db: Session, bot: Chatbot, sn_category_id: int | None, actor: str = "Auto") -> CbCategory:
    """The chatbot category an article of this KB Curation category belongs in: the one linked to it (or to its
    nearest parent); a new category mirroring it when none is linked yet."""
    rows = list(db.scalars(select(CbCategory).where(CbCategory.chatbot_id == bot.id).order_by(CbCategory.position, CbCategory.id)))
    cats = _sn_cats(db, bot.id)
    for cid in _ancestors(cats, sn_category_id):
        linked = [r for r in rows if cid in (r.sn_category_ids or [])]
        if linked:
            return sorted(linked, key=lambda r: (r.origin != "curation", r.position, r.id))[0]
    if sn_category_id not in cats:
        row = next((r for r in rows if r.name == UNFILED), None)
        name, links = UNFILED, []
    else:
        row, name, links = None, cats[sn_category_id].path, [sn_category_id]
    if row is None:
        row = CbCategory(chatbot_id=bot.id, name=name, origin="curation", sn_category_ids=links, linked_by=actor,
                         position=max((r.position for r in rows), default=-1) + 1)
        db.add(row)
        db.flush()
    return row


GROUP_PROMPT = (
    "You organise a university chatbot's knowledge base. You get its entries that are not filed yet (id, title, how the "
    "text starts) and the categories of the official knowledge base (id, path). Put every entry in exactly one group.\n"
    "- If an entry clearly belongs under one official category, group it under that category: set \"name\" to that "
    "category's path exactly and list its id in \"curation_category_ids\".\n"
    "- Otherwise group entries by what they are (for example \"Graduate certificates\", \"Master's degrees\", "
    "\"Bachelor's degrees\", \"Doctoral degrees\"), with a short plain name, and list the ids of the official categories "
    "that cover the same subject (so a change there should reach this group). Use an empty list when none fits. "
    "Do not invent ids.\n"
    "- Prefer a few meaningful groups over many tiny ones.\n"
    'Answer with JSON: {"groups": [{"name": "...", "curation_category_ids": [1], "entry_ids": [1, 2]}]}'
)


def group_with_ai(entries: list[dict], sn_cats: dict[int, SnCategory]) -> list[dict]:
    """[{name, sn_category_ids, idx: [entry indexes]}] for entries no article matched. Without the AI: one unlinked group."""
    fallback = [{"name": OTHER, "sn_category_ids": [], "idx": [e["i"] for e in entries], "by": "system"}]
    if not entries or not sn_ai.enabled():
        return fallback if entries else []
    try:
        ans = sn_ai._chat(GROUP_PROMPT, json.dumps({
            "official_categories": [{"id": c.id, "path": c.path} for c in sorted(sn_cats.values(), key=lambda c: c.path.lower()) if c.active],
            "entries": [{"id": e["i"], "title": e["title"], "starts": re.sub(r"\s+", " ", e["content"])[:240]} for e in entries]}, ensure_ascii=False))
    except sn_ai.AIError:
        return fallback
    known, seen, out = {e["i"] for e in entries}, set(), []
    for g in ans.get("groups") or []:
        idx = [i for i in g.get("entry_ids") or [] if i in known and i not in seen]
        if not idx or not str(g.get("name") or "").strip():
            continue
        seen.update(idx)
        out.append({"name": re.sub(r"\s+", " ", str(g["name"])).strip()[:120], "idx": idx, "by": "AI",
                    "sn_category_ids": [c for c in dict.fromkeys(g.get("curation_category_ids") or []) if c in sn_cats]})
    rest = [i for i in sorted(known) if i not in seen]
    if rest:
        out.append({"name": OTHER, "sn_category_ids": [], "idx": rest, "by": "system"})
    return out


# ── import ───────────────────────────────────────────────────────────────────────────────────────────────────────

def match_articles(parsed: list[dict], articles: list[SnArticle]) -> list[tuple[SnArticle | None, str | None]]:
    """For each parsed entry: the live article with the same title (exactly, or very nearly), and how it matched."""
    by: dict[str, SnArticle] = {}
    for a in articles:
        by.setdefault(norm(a.title), a)
    titles = list(by)
    out = []
    for p in parsed:
        k = norm(p["title"])
        if k in by:
            out.append((by[k], "exact"))
            continue
        near = difflib.get_close_matches(k, titles, n=1, cutoff=CLOSE)
        out.append((by[near[0]], "close") if near else (None, None))
    return out


def import_document(db: Session, bot: Chatbot, data: bytes, actor: str, replace: bool = False) -> dict:
    """Load the chatbot's Word document. Only into an empty chatbot KB, unless replace=True (which starts it over;
    published versions are kept)."""
    have = db.scalar(select(func.count()).select_from(CbEntry).where(CbEntry.chatbot_id == bot.id)) or 0
    if have and not replace:
        raise CbError("The chatbot KB already has entries. Start over to load the document again.")
    parsed = parse(data)
    if have:
        db.execute(delete(CbEntry).where(CbEntry.chatbot_id == bot.id))
        db.execute(delete(CbCategory).where(CbCategory.chatbot_id == bot.id))
        db.flush()
    sn_cats = _sn_cats(db, bot.id)
    articles = list(db.scalars(select(SnArticle).where(SnArticle.chatbot_id == bot.id, SnArticle.status.in_(LIVE_ARTICLE),
                                                       SnArticle.content.is_not(None)).order_by(SnArticle.id)))
    matches = match_articles(parsed, articles)
    stats = {"entries": len(parsed), "matched": 0, "matched_close": 0, "grouped_by_ai": 0, "unlinked": 0, "categories": 0}
    rows: list[CbEntry] = []
    loose = []
    for i, (p, (a, how)) in enumerate(zip(parsed, matches)):
        e = CbEntry(chatbot_id=bot.id, status="live", title=p["title"], content=p["content"], doc_content=p["content"], position=p["position"])
        if a is not None:
            e.sn_article_id, e.match = a.id, how
            e.synced_title, e.synced_content = article_text(a)           # in step as of now: only later changes flow
            e.category_id = target_category(db, bot, a.category_id, "Title match").id
            stats["matched"] += 1
            stats["matched_close"] += how == "close"
        else:
            loose.append({"i": i, "title": p["title"], "content": p["content"]})
        rows.append(e)
    existing = {c.name.lower(): c for c in db.scalars(select(CbCategory).where(CbCategory.chatbot_id == bot.id))}
    pos = max((c.position for c in existing.values()), default=-1)
    for g in group_with_ai(loose, sn_cats):
        mirror = sn_cats.get(g["sn_category_ids"][0]) if len(g["sn_category_ids"]) == 1 else None
        if mirror is not None and norm(mirror.path) == norm(g["name"]):
            cat = target_category(db, bot, mirror.id, "AI")               # the AI filed them under an official category
        else:
            cat = existing.get(g["name"].lower())
            if cat is None:
                pos += 1
                cat = CbCategory(chatbot_id=bot.id, name=g["name"], origin="document", sn_category_ids=g["sn_category_ids"], linked_by=g["by"], position=pos)
                db.add(cat)
                db.flush()
                existing[g["name"].lower()] = cat
        for i in g["idx"]:
            rows[i].category_id = cat.id
        stats["grouped_by_ai" if g["by"] == "AI" else "unlinked"] += len(g["idx"])
    db.add_all(rows)
    db.flush()
    for e in rows:
        log(db, e, "imported", actor, match=e.match, article_id=e.sn_article_id)
    # order the categories the way their first entry appears in the document
    first: dict[int, int] = {}
    for e in rows:
        if e.category_id is not None:
            first.setdefault(e.category_id, e.position)
    for n, (cid, _) in enumerate(sorted(first.items(), key=lambda x: x[1])):
        db.get(CbCategory, cid).position = n
    stats["categories"] = len(first)
    record(db, bot.id, "import", actor, f"Loaded the chatbot document: {stats['entries']} entries in {stats['categories']} categories; "
           f"{stats['matched']} follow a KB Curation article", **stats)
    db.commit()
    return stats


# ── changes arriving from KB Curation ────────────────────────────────────────────────────────────────────────────

def _propose(e: CbEntry, kind: str, title: str | None, content: str | None, reason: str, src: tuple[str, str] | None) -> None:
    e.p_kind, e.p_title, e.p_content, e.p_reason, e.p_edited = kind, title, content, reason, False
    e.p_source_title, e.p_source_content = src if src else (None, None)
    e.detected_at = now()


def article_changed(db: Session, a: SnArticle, actor: str = "KB Curation", allow_new: bool = True) -> list[CbEntry]:
    """Call after an article's published text or state changed. Proposes the matching change for the chatbot KB:
    an update to the entries that follow it, a new entry when none does, a removal when it was retired."""
    bot = db.get(Chatbot, a.chatbot_id)
    entries = list(db.scalars(select(CbEntry).where(CbEntry.sn_article_id == a.id).order_by(CbEntry.id)))
    touched: list[CbEntry] = []
    if a.status == "retired":
        for e in entries:
            if e.status == "live" and e.p_kind != "remove":
                _propose(e, "remove", None, None, "The article was retired in KB Curation.", None)
                log(db, e, "proposed_remove", actor, article_id=a.id)
                touched.append(e)
            elif e.status == "proposed":                  # a new entry nobody approved yet: nothing to remove
                e.status = "declined"
                clear_proposal(e)
                log(db, e, "withdrawn", actor, article_id=a.id)
        return touched
    if a.status not in LIVE_ARTICLE or a.content is None:
        return touched
    title, content = article_text(a)
    if not entries:
        if allow_new and not is_internal(a) and content:
            e = CbEntry(chatbot_id=bot.id, status="proposed", sn_article_id=a.id, match="new",
                        category_id=target_category(db, bot, a.category_id).id, position=1_000_000 + a.id)
            _propose(e, "new", title, content, "Published in KB Curation; not in the chatbot KB yet.", (title, content))
            db.add(e)
            db.flush()
            log(db, e, "proposed_new", actor, article_id=a.id)
            touched.append(e)
        return touched
    for e in entries:
        if e.status in ("removed", "declined"):
            continue                                      # a reviewer said no: only "Suggest adding" brings it back
        if e.status == "proposed":
            if not e.p_edited:
                _propose(e, "new", title, content, e.p_reason or "Published in KB Curation.", (title, content))
                touched.append(e)
            continue
        if e.p_kind == "remove":                          # retired, then published again
            clear_proposal(e)
            log(db, e, "removal_withdrawn", actor, article_id=a.id)
        if (e.synced_title, e.synced_content) == (title, content):
            continue
        merged, kept = merge_delta(e.content or "", e.synced_content, content)
        new_title = title if (e.synced_title or "") != title else e.title
        if (new_title, merged) == (e.title, e.content):   # the change is already in the entry (or does not touch it)
            e.synced_title, e.synced_content = title, content
            if has_proposal(e) and not e.p_edited:
                clear_proposal(e)
            continue
        if has_proposal(e) and e.p_edited:                # keep what the reviewer typed; remember the newer source
            e.p_source_title, e.p_source_content = title, content
            continue
        _propose(e, "update", new_title, merged,
                 "The article changed in KB Curation." if kept else
                 "The article changed in KB Curation. This entry's wording differs from the article, so the article's text is proposed in full.",
                 (title, content))
        log(db, e, "proposed_update", actor, article_id=a.id, kept_wording=kept)
        touched.append(e)
    return touched


def sync_all(db: Session, bot: Chatbot, actor: str) -> dict:
    """Compare every entry that follows an article with that article now (covers changes that came in without a
    person publishing, such as a ServiceNow import)."""
    ids = set(db.scalars(select(CbEntry.sn_article_id).where(CbEntry.chatbot_id == bot.id, CbEntry.sn_article_id.is_not(None))))
    n = 0
    for a in db.scalars(select(SnArticle).where(SnArticle.id.in_(ids))):
        n += len(article_changed(db, a, actor, allow_new=False))
    record(db, bot.id, "sync", actor, f"Checked the chatbot KB against KB Curation: {n} change{'s' if n != 1 else ''} to review", proposals=n)
    db.commit()
    return {"checked": len(ids), "proposals": n}


def suggest_article(db: Session, bot: Chatbot, a: SnArticle, actor: str) -> CbEntry:
    """A person asks for a KB Curation article to be added to the chatbot KB (it goes to review like any other change)."""
    if a.chatbot_id != bot.id or a.status not in LIVE_ARTICLE or a.content is None:
        raise CbError("Only a published article can be added.")
    old = list(db.scalars(select(CbEntry).where(CbEntry.sn_article_id == a.id)))
    if any(e.status in ("live", "proposed") for e in old):
        raise CbError("That article is already in the chatbot KB or waiting for review.")
    title, content = article_text(a)
    e = old[0] if old else CbEntry(chatbot_id=bot.id, sn_article_id=a.id, match="new", position=1_000_000 + a.id)
    e.status, e.category_id = "proposed", target_category(db, bot, a.category_id).id
    _propose(e, "new", title, content, f"Added by {actor} from KB Curation.", (title, content))
    db.add(e)
    db.flush()
    log(db, e, "proposed_new", actor, article_id=a.id)
    db.commit()
    return e


# ── review ───────────────────────────────────────────────────────────────────────────────────────────────────────

def approve(db: Session, e: CbEntry, actor: str, note: str = "") -> None:
    if not has_proposal(e):
        raise CbError("Nothing is waiting for review on this entry.")
    kind = e.p_kind
    if kind == "remove":
        old = {"old_title": e.title, "old_content": e.content}
        e.status = "removed"
    else:
        if not (e.p_content or "").strip():
            raise CbError("The entry has no text.")
        old = {"old_title": e.title, "old_content": e.content} if e.content is not None else {}
        e.title, e.content = (e.p_title or e.title or "Untitled").strip(), e.p_content.strip()
        if e.p_source_content is not None:
            e.synced_title, e.synced_content = e.p_source_title, e.p_source_content
        e.status, e.revision = "live", e.revision + 1
    clear_proposal(e)
    e.reviewer, e.reviewed_at = actor, now()
    log(db, e, {"update": "approved_update", "new": "approved_new", "remove": "approved_remove"}[kind], actor, note=note, **old)
    record(db, e.chatbot_id, "approved", actor, {"update": "Approved an update to", "new": "Added", "remove": "Removed"}[kind] + f" “{e.title}”",
           entry_id=e.id, kind=kind)
    db.commit()


def reject(db: Session, e: CbEntry, actor: str, note: str = "") -> None:
    if not has_proposal(e):
        raise CbError("Nothing is waiting for review on this entry.")
    kind, title = e.p_kind, e.title or e.p_title
    if kind == "remove":
        e.sn_article_id, e.match = None, None              # stays in the chatbot KB on its own
    else:
        if e.p_source_content is not None:                 # don't propose this same version again
            e.synced_title, e.synced_content = e.p_source_title, e.p_source_content
        if kind == "new":
            e.status = "declined"
            e.title = e.title or e.p_title
    clear_proposal(e)
    e.reviewer, e.reviewed_at = actor, now()
    log(db, e, {"update": "rejected_update", "new": "rejected_new", "remove": "kept"}[kind], actor, note=note)
    record(db, e.chatbot_id, "rejected", actor, {"update": "Turned down an update to", "new": "Did not add", "remove": "Kept"}[kind] + f" “{title}”",
           entry_id=e.id, kind=kind)
    db.commit()


def edit_proposal(db: Session, e: CbEntry, title: str, content: str, actor: str) -> None:
    if e.p_kind not in ("update", "new"):
        raise CbError("Only a proposed update or new entry can be edited.")
    if not content.strip():
        raise CbError("The entry needs some text.")
    e.p_title, e.p_content, e.p_edited = title.strip() or e.p_title, content.strip(), True
    log(db, e, "edited", actor)
    db.commit()


# ── publish: a snapshot kept in the app ──────────────────────────────────────────────────────────────────────────

def live_items(db: Session, bot: Chatbot) -> list[dict]:
    cats = {c.id: c for c in db.scalars(select(CbCategory).where(CbCategory.chatbot_id == bot.id))}
    rows = db.scalars(select(CbEntry).where(CbEntry.chatbot_id == bot.id, CbEntry.status.in_(IN_KB), CbEntry.content.is_not(None))).all()
    key = lambda e: (cats[e.category_id].position if e.category_id in cats else 10**6, e.position, e.id)
    return [{"entry_id": e.id, "revision": e.revision, "title": e.title, "content": e.content,
             "category": cats[e.category_id].name if e.category_id in cats else UNFILED, "article_id": e.sn_article_id,
             "source_url": None, "labels": [], "secondary": []} for e in sorted(rows, key=key)]


def latest(db: Session, bot: Chatbot) -> CbVersion | None:
    return db.scalar(select(CbVersion).where(CbVersion.chatbot_id == bot.id).order_by(CbVersion.number.desc()).limit(1))


def draft(db: Session, bot: Chatbot) -> dict:
    last = latest(db, bot)
    items = live_items(db, bot)
    changes = web_publish.compare(last.items if last else [], items)
    return {"base_version": last.number if last else None, "next_version": (last.number if last else 0) + 1, "changes": changes,
            "counts": web_publish.counts(changes), "total": len(items), "waiting_review": waiting(db, bot.id)}


def publish_version(db: Session, bot: Chatbot, note: str, actor: str) -> CbVersion:
    d = draft(db, bot)
    if not d["changes"]:
        raise CbError("Nothing has changed since the last published version.")
    items = live_items(db, bot)
    v = CbVersion(chatbot_id=bot.id, number=d["next_version"], note=note.strip(), created_by=actor, items=items, changes=d["changes"],
                  stats={**d["counts"], "total": len(items)})
    db.add(v)
    st = v.stats
    record(db, bot.id, "published", actor, f"Published chatbot KB version {v.number}: {st['added']} added, {st['modified']} modified, "
           f"{st['removed']} removed ({st['total']} entries)", version=v.number)
    db.commit()
    return v
