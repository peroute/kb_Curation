"""Numbers for the Insights page: how healthy one knowledge base is, whether review keeps up, and whether the
automation (web page checks, AI suggestions) earns its keep. Read-only; everything comes from data the app keeps."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import chatbot_kb as cb, servicenow as sn
from .models import CbVersion, Chatbot, SnArticle, SnArticleEvent, SnCategory, SnLink, SnLinkEvent, now
from .users import article_in, fits

LIVE = ("published", "pending_retirement")              # what students can see today
DECISIONS = {"published": "published", "kept_published": "published",   # weekly chart series, by event action
             "sent_back": "sent_back", "discarded": "sent_back", "retired": "retired"}
SUGGESTIONS = ("ai_update", "ai_remove", "proposed_new")
ACCEPTS = {"ai_update": {"published"}, "proposed_new": {"published"}, "ai_remove": {"retired"}}
REJECTS = {"sent_back", "discarded", "kept_published"}
NOT_PEOPLE = {"AI", "system", "ServiceNow import", "Link setup", "Duplicate clean-up", "Label clean-up"}
AGE_BUCKETS = ((7, "Under a week"), (30, "1–4 weeks"), (90, "1–3 months"), (None, "Over 3 months"))
STALE_DAYS = 365


def _sn_time(s: str | None) -> datetime | None:
    """ServiceNow's sys_updated_on ("2025-05-20 14:00:00", UTC)."""
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) if s else None
    except ValueError:
        return None


def _week(d: datetime) -> datetime:
    d = d.astimezone(timezone.utc)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) - timedelta(days=d.weekday())   # Monday 00:00 UTC


def insights(db: Session, bot: Chatbot, cats: set[int] | None, weeks: int = 12, releases: bool = False) -> dict:
    t = now()
    start = _week(t) - timedelta(weeks=weeks - 1)
    arts = db.scalars(select(SnArticle).where(SnArticle.chatbot_id == bot.id, article_in(cats))).all()
    by_id = {a.id: a for a in arts}
    title = lambda a: a.title or a.p_title or a.number or f"Article {a.id}"

    # ── the knowledge base ────────────────────────────────────────────────
    states = Counter(a.status for a in arts)
    live = [a for a in arts if a.status in LIVE]
    stale = []
    for a in live:
        last = max([x for x in (_sn_time(a.sn_updated), a.reviewed_at) if x], default=None)
        if last and (t - last).days > STALE_DAYS:
            stale.append((a, (t - last).days))
    stale.sort(key=lambda x: -x[1])

    # ── To do ─────────────────────────────────────────────────────────────
    todo = [a for a in arts if a.status in ("review", "pending_retirement") or a.p_stage == "review"]
    ages = [(a, max(0, (t - (a.detected_at or a.created_at)).days)) for a in todo]
    buckets = []
    for limit, label in AGE_BUCKETS:
        lo = buckets[-1]["max"] if buckets else 0
        n = sum(1 for _, d in ages if d >= lo and (limit is None or d < limit))
        buckets.append({"label": label, "count": n, "max": limit})
    kinds = Counter((a.p_kind or "import") if a.status != "pending_retirement" else "remove" for a in todo)

    # ── decisions and AI suggestions in the window ────────────────────────
    evs = db.execute(select(SnArticleEvent.article_id, SnArticleEvent.action, SnArticleEvent.actor, SnArticleEvent.created_at)
                     .join(SnArticle, SnArticle.id == SnArticleEvent.article_id)
                     .where(SnArticle.chatbot_id == bot.id, article_in(cats), SnArticleEvent.created_at >= start)
                     .order_by(SnArticleEvent.created_at)).all()
    week_rows = {start + timedelta(weeks=i): Counter() for i in range(weeks)}
    people: Counter = Counter()
    for aid, action, who, at in evs:
        if action in DECISIONS:
            week_rows.setdefault(_week(at), Counter())[DECISIONS[action]] += 1
            if who not in NOT_PEOPLE:
                people[who] += 1
    by_article = defaultdict(list)
    for e in evs:
        by_article[e[0]].append(e)
    outcome, hours = Counter(), []
    for aid, action, _, at in evs:
        if action not in SUGGESTIONS:
            continue
        nxt = next((e for e in by_article[aid] if e[3] > at and (e[1] in ACCEPTS[action] or e[1] in REJECTS)), None)
        if nxt is None:
            outcome["waiting"] += 1
        else:
            outcome["accepted" if nxt[1] in ACCEPTS[action] else "rejected"] += 1
            hours.append((nxt[3] - at).total_seconds() / 3600)
    decided = outcome["accepted"] + outcome["rejected"]

    # ── web pages ─────────────────────────────────────────────────────────
    cmap = {c.id: c for c in db.scalars(select(SnCategory).where(SnCategory.chatbot_id == bot.id))}
    links = [l for l in db.scalars(select(SnLink).where(SnLink.chatbot_id == bot.id)) if fits(cats, l.category_id)]
    lstatus = Counter(l.status for l in links)
    lids = {l.id for l in links}
    lev = db.execute(select(SnLinkEvent.link_id, SnLinkEvent.kind).where(SnLinkEvent.chatbot_id == bot.id, SnLinkEvent.created_at >= start)).all()
    checks = Counter(k for lid, k in lev if lid in lids and k != "baseline")
    fails = Counter(lid for lid, k in lev if lid in lids and k == "error")
    broken = sorted((l for l in links if l.status == "error" or fails[l.id]), key=lambda l: (l.status != "error", -fails[l.id]))[:8]

    # ── coverage: is a published article kept current by a web page? ──────
    linked = {l.category_id for l in links}
    pinned = {l.article_id for l in links if l.article_id}

    def watched(cid: int | None) -> bool:
        seen = set()
        while cid and cid not in seen:
            if cid in linked:
                return True
            seen.add(cid)
            cid = cmap[cid].parent_id if cid in cmap else None
        return False

    covered = {a.id for a in live if a.id in pinned or watched(a.category_id)}
    gaps = Counter(a.category_id for a in live if a.id not in covered and a.category_id)
    gap_list = [{"category_id": cid, "category": cmap[cid].path if cid in cmap else "—", "articles": n} for cid, n in gaps.most_common(6)]

    out = {
        "generated_at": t, "weeks": weeks, "since": start,
        "articles": {s: states.get(s, 0) for s in sn.STATES}, "total": len(arts),
        "live": len(live), "internal": sum(1 for a in live if sn.INTERNAL in (a.labels or [])),
        "stale": {"days": STALE_DAYS, "count": len(stale),
                  "oldest": [{"id": a.id, "title": title(a), "days": d} for a, d in stale[:5]]},
        "todo": {"total": len(todo), "kinds": dict(kinds), "ages": [{"label": b["label"], "count": b["count"]} for b in buckets],
                 "oldest": [{"id": a.id, "title": title(a), "days": d, "kind": (a.p_kind or "import")}
                            for a, d in sorted(ages, key=lambda x: -x[1])[:5]]},
        "decisions": {"total": sum(sum(c.values()) for c in week_rows.values()),
                      "by_week": [{"week": w, **{k: c.get(k, 0) for k in ("published", "sent_back", "retired")}}
                                  for w, c in sorted(week_rows.items()) if w >= start],
                      "people": [{"name": n, "count": c} for n, c in people.most_common(8)]},
        "ai": {"suggested": sum(outcome.values()), "accepted": outcome["accepted"], "rejected": outcome["rejected"],
               "waiting": outcome["waiting"], "accept_rate": round(outcome["accepted"] / decided, 3) if decided else None,
               "median_hours": round(median(hours), 1) if hours else None},
        "pages": {"total": len(links), "ok": lstatus.get("ok", 0), "error": lstatus.get("error", 0),
                  "pending": lstatus.get("pending", 0) + lstatus.get("checking", 0),
                  "checks": {"changed": checks.get("changed", 0), "reviewed": checks.get("audit", 0), "error": checks.get("error", 0)},
                  "last_checked": max((l.last_checked_at for l in links if l.last_checked_at), default=None),
                  "broken": [{"id": l.id, "url": l.url, "title": l.title or l.label or l.url, "status": l.status,
                              "error": l.error, "failures": fails[l.id]} for l in broken]},
        "coverage": {"live": len(live), "covered": len(covered), "gaps": gap_list},
        "releases": None,
    }
    if releases:                                         # releases are for admins only, as elsewhere in the app
        last = cb.latest(db, bot)                        # Chatbot → Publish versions; ServiceNow releases are no longer made
        d = cb.draft(db, bot)
        rows = db.scalars(select(CbVersion).where(CbVersion.chatbot_id == bot.id).order_by(CbVersion.number.desc()).limit(6)).all()
        out["releases"] = {
            "latest": {"number": last.number, "at": last.created_at, "by": last.created_by, "days": (t - last.created_at).days} if last else None,
            "unreleased": len(d["changes"]), "unreleased_counts": d["counts"],
            "recent": [{"number": v.number, "at": v.created_at, "by": v.created_by, "note": v.note, "stats": v.stats} for v in rows],
        }
    return out
