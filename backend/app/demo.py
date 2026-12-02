"""Demo database for trying the app: every ServiceNow screen filled, plus users with each kind of access.

    python -m app.demo          # build it (again)
    python -m app.demo serve    # run the API on it, port 8010

Local only and gitignored: committed code stays production only, so nothing in the app knows this file exists.

Its own database (kb_curation_demo, next to the one in DATABASE_URL), dropped and built fresh on every run through
the app's own functions, so the real local data is never touched. Refuses to run unless that server is this machine.
Demo web pages check "only when I check", so the running API never fetches real sites or calls the AI by itself.
"""
from __future__ import annotations

import hashlib
import sys
from datetime import timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from . import servicenow as sn
from .diffing import line_diff
from .config import DATABASE_URL
from .db import Base
from .models import Chatbot, SnArticle, SnCategory, SnLink, SnLinkEvent, User, now
from .users import hash_password

PASSWORD = "demopass123"
BOTS = (("k12", "TTU K-12", "Texas Tech K-12 chatbot for families, students and schools"),       # as main.seed makes them
        ("ttu-online", "TTU Online", "Texas Tech Online chatbot for prospective and current online students"))
ADMIN = "Demo Admin"

# Category tree, then two articles per subcategory: (title, one-line summary). Same tree in both KBs.
TREE = {
    "Admissions": {
        "Applying": [("How to apply", "submit the online application, pay the fee and send your documents"),
                     ("Application deadlines", "find the dates for fall, spring and summer start terms")],
        "Transcripts": [("Sending your transcripts", "ask each school you attended to send an official transcript"),
                        ("Transcript evaluation", "learn how long evaluation takes and how to check its status")],
    },
    "Financial Aid": {
        "Scholarships": [("Finding scholarships", "search the scholarship portal and filter by your program"),
                         ("Scholarship renewal", "keep your GPA and credit hours to renew each year")],
        "Refunds": [("Refund schedule", "see how much is refunded when you drop a course"),
                    ("Getting your refund", "set up direct deposit to receive refunds faster")],
        "Payment Plans": [("Payment plan options", "split tuition into monthly payments for a small fee"),
                          ("Missed payments", "what happens when a payment is late and how to fix it")],
    },
    "Courses": {
        "Enrollment": [("Enrolling in a course", "pick a course, check prerequisites and enroll online"),
                       ("Dropping a course", "drop before the deadline to avoid a grade on your record")],
        "Exams": [("Scheduling a proctored exam", "book your exam at least three days ahead"),
                  ("Exam accommodations", "request extra time or a quiet room through Student Disability Services")],
    },
    "Technology": {
        "Blackboard": [("Logging in to Blackboard", "use your eRaider name and password at the login page"),
                       ("Submitting assignments", "upload your file and check for the confirmation receipt")],
        "Email & Accounts": [("Setting up your TTU email", "activate your account and sign in on your phone"),
                             ("Resetting your password", "reset it online with your eRaider and security questions")],
    },
}


def demo_url(url: str) -> str:
    """The demo database: same server and login as DATABASE_URL, its own database, so it never touches real data."""
    return make_url(url).set(database="kb_curation_demo").render_as_string(hide_password=False)


def is_local(url: str) -> bool:
    """True when the database is on this machine: the only place demo data may replace real data."""
    return make_url(url).host in ("localhost", "127.0.0.1", "::1")


def _sid(*parts: str) -> str:
    return hashlib.md5("-".join(parts).encode()).hexdigest()


def _body(title: str, summary: str) -> str:
    """An article written in the app (the app's own text format, not ServiceNow's HTML)."""
    return (f"## Overview\n{summary[0].upper()}{summary[1:]}.\n\n## Steps\n1. Sign in to the student portal.\n"
            f"2. Open **{title}**.\n3. Follow the instructions on the page.\n\n"
            "## Need help?\nContact the support center or open a ticket.")


def _html(title: str, summary: str) -> str:
    """The same article as ServiceNow exports it: HTML, which the import turns into the app's text."""
    return (f"<h2>Overview</h2><p>{summary[0].upper()}{summary[1:]}.</p><h2>Steps</h2><ol><li>Sign in to the student portal.</li>"
            f"<li>Open <strong>{title}</strong>.</li><li>Follow the instructions on the page.</li></ol>"
            "<h2>Need help?</h2><p>Contact the support center or open a ticket.</p>")


def _import(db: Session, bot: Chatbot) -> None:
    """The ServiceNow import, with articles in every ServiceNow state and one with a newer draft version."""
    cats, arts, n = [], [], 0
    for parent, kids in TREE.items():
        cats.append({"sys_id": _sid(bot.key, parent), "label": parent, "parent": None, "active": True})
        for kid, items in kids.items():
            cats.append({"sys_id": _sid(bot.key, kid), "label": kid, "parent": _sid(bot.key, parent), "active": True})
            for title, summary in items:
                n += 1
                number = f"KB{bot.id}{n:04d}"
                state = {6: "draft", 9: "review", 13: "retired"}.get(n, "published")   # articles the steps below leave alone
                rec = {"sys_id": _sid(bot.key, number, "1"), "number": number, "title": title, "state": state,
                       "category": _sid(bot.key, kid), "template": "kb_template_how_to", "valid_to": "2100-01-01",
                       "version": "1.0", "latest": True, "updated": "2026-10-01 09:00:00", "parts": [],
                       "can_read": ["Students"] if n == 7 else ["Public view"],          # one internal-only article
                       "text": _html(title, summary)}
                arts.append(rec)
                if n == 1:                                    # a newer version still being written in ServiceNow
                    arts.append({**rec, "sys_id": _sid(bot.key, number, "2"), "version": "2.0", "state": "draft",
                                 "updated": "2026-11-01 09:00:00", "text": rec["text"] + "<p>Updated for next year.</p>"})
    sn.import_kb(db, bot, {"categories": cats, "articles": arts}, "ServiceNow import")
    db.commit()


def _act(db: Session, a: SnArticle, action: str, actor: str, note: str = "") -> None:
    """A review action, with its History line, the way the API does it."""
    sn.record(db, a.chatbot_id, action, actor, f"{action.replace('_', ' ').capitalize()} “{a.p_title or a.title}”", article_id=a.id)
    sn.ACTIONS[action](db, a, actor, note)


def _edit(db: Session, a: SnArticle, actor: str, extra: str) -> None:
    sn.edit(db, a, actor, content=(a.p_content or a.content) + extra)
    sn.record(db, a.chatbot_id, "edited", actor, f"Edited “{a.p_title or a.title}”", article_id=a.id)


def _changes(db: Session, bot: Chatbot, by: dict[str, SnArticle], cat: dict[str, SnCategory]) -> None:
    """After the release: work in every stage, so To do, the KB tabs and the next release all have something."""
    _edit(db, by["Getting your refund"], "Demo Finance", "\n\nRefunds now arrive within 5 business days.")    # edit, not sent yet
    _edit(db, by["Refund schedule"], "Demo Finance", "\n\nThe 100% refund window is now the first 5 days.")
    _act(db, by["Refund schedule"], "send_for_review", "Demo Finance")                                         # edit in review
    _edit(db, by["Logging in to Blackboard"], "Demo Editor", "\n\nTwo-step verification is now required.")
    _act(db, by["Logging in to Blackboard"], "send_for_review", "Demo Editor")
    _act(db, by["Logging in to Blackboard"], "publish", ADMIN)                                                 # modified, not released
    a = sn.create_article(db, bot, "Demo Scholarships", title="Emergency grants",
                          content=_body("Emergency grants", "apply for a one-time grant when an emergency affects your studies"),
                          category_id=cat["Scholarships"].id, flags=[], review=True)                          # new, in review
    sn.record(db, bot.id, "created", "Demo Scholarships", f"Created “{a.p_title}” and sent it for review", article_id=a.id)
    a = sn.create_article(db, bot, "Demo Editor", title="Exam day checklist",
                          content=_body("Exam day checklist", "bring your ID and arrive 15 minutes early"),
                          category_id=cat["Exams"].id, flags=[], review=False)                                # new, draft
    sn.record(db, bot.id, "created", "Demo Editor", f"Created “{a.p_title}” as a draft", article_id=a.id)
    _act(db, by["Missed payments"], "suggest_retire", "Demo Finance", "Replaced by the new payment plan page.")  # pending retirement
    _act(db, by["Dropping a course"], "suggest_retire", "Demo Editor")
    _act(db, by["Dropping a course"], "retire", ADMIN)                                                         # retired, not released
    sn.set_flags(db, by["Exam accommodations"], ADMIN, ["Internal only"])
    sn.record(db, bot.id, "flags", ADMIN, "Set the flags of “Exam accommodations” to: Internal only",
              article_id=by["Exam accommodations"].id)
    db.commit()


def _web_pages(db: Session, bot: Chatbot, by: dict[str, SnArticle], cat: dict[str, SnCategory]) -> None:
    """Three watched pages: one changed (the AI proposed an edit and a new article), one audited (it proposed a
    retirement), one that can't be read. Made directly: adding one through the app would fetch the real site."""
    old = now() - timedelta(days=3)

    def page(category: str, url: str, title: str, text: str, status: str = "ok", error: str | None = None) -> SnLink:
        l = SnLink(chatbot_id=bot.id, category_id=cat[category].id, url=url, title=title, text=text, status=status, error=error,
                   last_checked_at=now(), created_by=ADMIN, created_at=old, content_hash=hashlib.sha256(text.encode()).hexdigest())
        db.add(l)
        db.flush()
        l.schedule_hours = None      # after the insert: passed to SnLink() it counts as unset and the default (24 h) applies
        db.add(SnLinkEvent(chatbot_id=bot.id, link_id=l.id, kind="baseline", trigger="manual", actor=ADMIN, created_at=old,
                           summary="First read of the page"))
        sn.record(db, bot.id, "link_added", ADMIN, f"Added the link {url} to “{cat[category].path}”", category=cat[category].path)
        return l

    before = "Scholarships\nApply by March 1.\nAwards range from $500 to $2,000."
    after = "Scholarships\nApply by February 15.\nAwards range from $500 to $2,500.\nNew: emergency grants for current students."
    l = page("Scholarships", "https://www.depts.ttu.edu/scholarships/", "Scholarships | Texas Tech", after)
    diff, added, removed = line_diff(before, after)
    ev = SnLinkEvent(chatbot_id=bot.id, link_id=l.id, kind="changed", trigger="schedule", actor="system", added=added,
                     removed=removed, diff=diff, summary="The deadline moved and a new grant was added.")
    db.add(ev)
    db.flush()
    target = by["Finding scholarships"]
    ev.decisions = sn.apply_decisions(db, l, ev, [
        {"action": "update", "article_id": target.id, "title": target.title,
         "content": target.content + "\n\nThe application deadline is now **February 15**.", "reason": "The page moved the deadline."},
        {"action": "new", "title": "Emergency grants for current students",
         "content": _body("Emergency grants", "current students can apply for emergency grants"), "reason": "The page added a new program."},
    ])
    l.last_changed_at = now()

    l = page("Blackboard", "https://www.depts.ttu.edu/elearning/blackboard/", "Blackboard Help | Texas Tech",
             "Blackboard Help\nSubmit assignments from the course menu.")
    ev = SnLinkEvent(chatbot_id=bot.id, link_id=l.id, kind="audit", trigger="manual", actor=ADMIN,
                     summary="Compared the articles with the page.")
    db.add(ev)
    db.flush()
    target = by["Submitting assignments"]
    ev.decisions = sn.apply_decisions(db, l, ev, [
        {"action": "remove", "article_id": target.id, "title": target.title, "reason": "The page now covers this itself."}])

    l = page("Transcripts", "https://www.depts.ttu.edu/transcripts/old-page", "", "", status="error",
             error="404 Not Found: the page has moved.")
    db.add(SnLinkEvent(chatbot_id=bot.id, link_id=l.id, kind="error", trigger="schedule", actor="system", error=l.error))
    db.commit()


def _users(db: Session) -> None:
    """One demo user per kind of access, all with the same password."""
    bots = {b.key: b for b in db.scalars(select(Chatbot))}
    path_ids = {(c.chatbot_id, c.path): c.id for c in db.scalars(select(SnCategory))}
    k12, online = bots.get("k12"), bots.get("ttu-online")
    grants = {ADMIN: (True, [], []),
              "Demo Editor": (False, [k12.id] if k12 else [], []),
              "Demo Finance": (False, [], [path_ids[(k12.id, "Financial Aid")]] if k12 else []),
              "Demo Scholarships": (False, [], [path_ids[(k12.id, "Financial Aid > Scholarships")]] if k12 else []),
              "Demo Online Tech": (False, [], [path_ids[(online.id, "Technology")]] if online else [])}
    for name, (admin, kb_ids, cat_ids) in grants.items():
        db.add(User(name=name, password_hash=hash_password(PASSWORD), is_admin=admin, kb_ids=kb_ids, cat_ids=cat_ids))
    db.commit()


def seed(db: Session) -> None:
    """Fill a database that has only its chatbots with the demo data, and make the demo users."""
    for bot in db.scalars(select(Chatbot).order_by(Chatbot.id)).all():
        _import(db, bot)
        sn.publish_version(db, bot, "First release", ADMIN)
        cat = {c.name: c for c in db.scalars(select(SnCategory).where(SnCategory.chatbot_id == bot.id))}
        by = {a.title or a.p_title: a for a in db.scalars(select(SnArticle).where(SnArticle.chatbot_id == bot.id))}
        if bot.key == "k12":                                  # a second release, so Past releases has a history
            _edit(db, by["Application deadlines"], ADMIN, "\n\nSpring applications now close on November 1.")
            _act(db, by["Application deadlines"], "send_for_review", ADMIN)
            _act(db, by["Application deadlines"], "publish", ADMIN)
            db.commit()
            sn.publish_version(db, bot, "Spring deadline update", ADMIN)
        _changes(db, bot, by, cat)
        _web_pages(db, bot, by, cat)
    _users(db)


if __name__ == "__main__":
    url = make_url(demo_url(DATABASE_URL))
    if not is_local(url.render_as_string(hide_password=False)):
        sys.exit(f"Refusing: the database server is {url.host}, not this machine. The demo database is only made locally.")
    if sys.argv[1:] == ["serve"]:
        import os

        import uvicorn

        os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)   # beats .env: load_dotenv never overrides
        uvicorn.run("app.main:app", port=8010, reload=True, reload_dirs=["app"])
        sys.exit()
    with create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT").connect() as con:   # start from empty
        con.exec_driver_sql(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')      # FORCE: a running demo API lets go
        con.exec_driver_sql(f'CREATE DATABASE "{url.database}"')
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(Chatbot(key=k, name=n, description=d) for k, n, d in BOTS)
        session.commit()
        seed(session)
    engine.dispose()
    print(f"Demo database {url.database} ready. Run the API on it: python -m app.demo serve. Sign in as {ADMIN}, Demo Editor, "
          f"Demo Finance, Demo Scholarships or Demo Online Tech (password: {PASSWORD}).")
