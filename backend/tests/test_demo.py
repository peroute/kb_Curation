"""The demo data: fills every screen, and refuses to touch a database that is not on this machine."""
from __future__ import annotations

from conftest import needs_db


def test_only_runs_on_a_local_database() -> None:
    from app.demo import is_local

    assert is_local("postgresql+psycopg://kb:pw@localhost:5432/kb_curation")
    assert is_local("postgresql+psycopg://kb:pw@127.0.0.1/kb_curation")
    assert not is_local("postgresql+psycopg://kb:pw@db:5432/kb_curation")           # the Docker / server database
    assert not is_local("postgresql+psycopg://kb:pw@kb.ttu.edu:5432/kb_curation")


def test_demo_uses_its_own_database() -> None:
    """Same server and login, only the database name changes: the demo never touches the real local data."""
    from app.demo import demo_url

    url = demo_url("postgresql+psycopg://kb:pw@localhost:5432/kb_curation")
    assert url == "postgresql+psycopg://kb:pw@localhost:5432/kb_curation_demo"
    assert demo_url(url) == url


@needs_db
def test_seed_fills_every_screen(env) -> None:
    from sqlalchemy import func, select

    from app import demo
    from app.models import Activity, Chatbot, SnArticle, SnLink, SnLinkEvent, SnVersion, User

    s, _, sn = env
    s.add(Chatbot(key="ttu-online", name="TTU Online", description=""))
    s.commit()
    demo.seed(s)
    for bot in s.scalars(select(Chatbot)):
        arts = s.scalars(select(SnArticle).where(SnArticle.chatbot_id == bot.id)).all()
        assert {a.status for a in arts} == set(sn.STATES), bot.key                    # every Knowledge base tab has articles
        assert {a.p_kind for a in arts if sn.in_todo(a)} >= {"edit", "written", "new", "update", "remove"}   # every kind in To do
        assert any(a.status == "published" and a.p_stage == "draft" for a in arts)     # an edit not sent for review yet
        assert any("Internal only" in (a.labels or []) for a in arts)
        assert s.scalar(select(func.count()).select_from(SnVersion).where(SnVersion.chatbot_id == bot.id)) >= 1
        assert sn.draft(s, bot)["changes"], "something waits for the next release"
        links = s.scalars(select(SnLink).where(SnLink.chatbot_id == bot.id)).all()
        assert {l.status for l in links} == {"ok", "error"} and all(l.next_run_at is not None for l in links)   # shows the next check
        assert any(l.last_changed_at for l in links)                                     # the table shows a change date
        assert s.scalar(select(func.count()).select_from(SnLinkEvent).where(SnLinkEvent.chatbot_id == bot.id, SnLinkEvent.kind == "changed"))
        assert s.scalar(select(func.count()).select_from(Activity).where(Activity.chatbot_id == bot.id)) > 5
    names = set(s.scalars(select(User.name)))
    assert {"Demo Admin", "Demo Editor", "Demo Finance", "Demo Scholarships", "Demo Online Tech"} <= names
