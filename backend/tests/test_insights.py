"""Insights: the numbers behind the Insights page, and that they respect category access."""
from __future__ import annotations

from datetime import timedelta

import pytest

from conftest import needs_db

pytestmark = needs_db


@pytest.fixture()
def kb(env):
    """Finance (with a web page) and Housing (without), articles in several states, AI suggestions and decisions."""
    from app.models import SnArticle, SnArticleEvent, SnCategory, SnLink, SnLinkEvent, now

    s, bot, _ = env
    t = now()
    fin = SnCategory(chatbot_id=bot.id, sys_id="f" * 32, name="Finance", path="Finance")
    hou = SnCategory(chatbot_id=bot.id, sys_id="h" * 32, name="Housing", path="Housing")
    s.add_all([fin, hou])
    s.flush()
    A = lambda **kw: SnArticle(chatbot_id=bot.id, title=kw.pop("title", "A"), content="x", sn_content="x", **kw)
    arts = {
        "fee": A(status="published", category_id=fin.id, sn_updated="2020-01-01 00:00:00"),          # stale
        "aid": A(status="published", category_id=fin.id, labels=["Internal only"], reviewed_at=t),
        "dorm": A(status="published", category_id=hou.id, sn_updated=(t - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")),
        "move": A(status="review", category_id=hou.id, p_kind="import", detected_at=t - timedelta(days=100)),
        "old": A(status="pending_retirement", category_id=fin.id, detected_at=t - timedelta(days=3)),
        "gone": A(status="retired", category_id=fin.id),
        "wip": A(status="draft", category_id=hou.id),
    }
    s.add_all(arts.values())
    link = SnLink(chatbot_id=bot.id, category_id=fin.id, url="https://x.edu/fees", status="error", error="404", last_checked_at=t)
    s.add(link)
    s.flush()
    E = lambda a, action, who, hours_ago: SnArticleEvent(article_id=arts[a].id, action=action, actor=who, created_at=t - timedelta(hours=hours_ago))
    s.add_all([
        E("fee", "ai_update", "AI", 30), E("fee", "published", "Pat", 6),        # accepted after 24 h
        E("dorm", "ai_update", "AI", 20), E("dorm", "sent_back", "Sam", 10),     # rejected
        E("old", "ai_remove", "AI", 5),                                          # still waiting
        E("aid", "published", "Pat", 2), E("gone", "retired", "Sam", 1),
        E("dorm", "imported", "ServiceNow import", 400),                         # not a decision
    ])
    s.add_all([SnLinkEvent(chatbot_id=bot.id, link_id=link.id, kind="error", created_at=t - timedelta(hours=1)),
               SnLinkEvent(chatbot_id=bot.id, link_id=link.id, kind="changed", created_at=t - timedelta(days=2))])
    s.commit()
    return {"s": s, "bot": bot, "fin": fin, "hou": hou, "arts": arts}


def test_insights_numbers(kb) -> None:
    from app.insights import insights

    d = insights(kb["s"], kb["bot"], None, weeks=4, releases=True)
    assert d["articles"] == {"draft": 1, "review": 1, "published": 3, "pending_retirement": 1, "retired": 1}
    assert d["live"] == 4 and d["internal"] == 1
    assert d["stale"]["count"] == 1 and d["stale"]["oldest"][0]["id"] == kb["arts"]["fee"].id
    assert d["todo"]["total"] == 2 and d["todo"]["kinds"] == {"import": 1, "remove": 1}
    assert [b["count"] for b in d["todo"]["ages"]] == [1, 0, 0, 1]
    assert d["todo"]["oldest"][0]["id"] == kb["arts"]["move"].id
    assert d["decisions"]["total"] == 4
    assert sum(w["published"] for w in d["decisions"]["by_week"]) == 2
    assert sum(w["sent_back"] for w in d["decisions"]["by_week"]) == 1
    assert sum(w["retired"] for w in d["decisions"]["by_week"]) == 1
    assert len(d["decisions"]["by_week"]) == 4
    assert {p["name"]: p["count"] for p in d["decisions"]["people"]} == {"Pat": 2, "Sam": 2}
    assert d["ai"] == {"suggested": 3, "accepted": 1, "rejected": 1, "waiting": 1, "accept_rate": 0.5, "median_hours": 17.0}
    assert d["pages"]["total"] == 1 and d["pages"]["error"] == 1
    assert d["pages"]["checks"] == {"changed": 1, "reviewed": 0, "error": 1}
    assert d["pages"]["broken"][0]["failures"] == 1
    # Finance has a web page; Housing's published article is the gap
    assert d["coverage"]["live"] == 4 and d["coverage"]["covered"] == 3
    assert d["coverage"]["gaps"] == [{"category_id": kb["hou"].id, "category": "Housing", "articles": 1}]
    assert d["releases"]["latest"] is None and d["releases"]["unreleased"] == 0   # the chatbot KB is empty


def test_releases_are_chatbot_kb_versions(kb, env) -> None:
    """Insights and the To do line show Chatbot → Publish versions; old ServiceNow releases are ignored."""
    from fastapi.testclient import TestClient

    from app import chatbot_kb as cb
    from app.db import get_db
    from app.insights import insights
    from app.main import app
    from app.models import CbEntry, SnVersion, User
    from app.users import current_user

    s, bot = kb["s"], kb["bot"]
    s.add_all([SnVersion(chatbot_id=bot.id, number=7, created_by="Old"), CbEntry(chatbot_id=bot.id, status="live", title="Fees", content="Pay by May.")])
    s.commit()
    rel = insights(s, bot, None, weeks=4, releases=True)["releases"]
    assert rel["latest"] is None and rel["unreleased"] == 1 and rel["recent"] == []

    cb.publish_version(s, bot, "first", "Pat")
    rel = insights(s, bot, None, weeks=4, releases=True)["releases"]
    assert rel["latest"]["number"] == 1 and rel["latest"]["by"] == "Pat" and rel["unreleased"] == 0
    assert [v["number"] for v in rel["recent"]] == [1]

    app.dependency_overrides[get_db] = lambda: env[0]
    app.dependency_overrides[current_user] = lambda: User(id=1, name="Pat", password_hash="x", is_admin=True, kb_ids=[], cat_ids=[])
    try:
        assert TestClient(app).get("/api/chatbots/k12/servicenow/overview").json()["published"]["number"] == 1
    finally:
        app.dependency_overrides.clear()


def test_insights_respect_category_access(kb) -> None:
    from app.insights import insights

    d = insights(kb["s"], kb["bot"], {kb["hou"].id}, weeks=4)
    assert d["articles"] == {"draft": 1, "review": 1, "published": 1, "pending_retirement": 0, "retired": 0}
    assert d["pages"]["total"] == 0                      # the Finance web page is not theirs
    assert d["ai"]["suggested"] == 1 and d["ai"]["rejected"] == 1
    assert d["releases"] is None


def test_insights_route_and_release_access(kb, env) -> None:
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app
    from app.models import User
    from app.users import current_user

    app.dependency_overrides[get_db] = lambda: env[0]
    try:
        app.dependency_overrides[current_user] = lambda: User(id=1, name="Pat", password_hash="x", is_admin=True, kb_ids=[], cat_ids=[])
        r = TestClient(app).get("/api/chatbots/k12/servicenow/insights?weeks=999")
        assert r.status_code == 200 and r.json()["weeks"] == 52 and r.json()["releases"] is not None
        app.dependency_overrides[current_user] = lambda: User(id=2, name="Sam", password_hash="x", is_admin=False,
                                                              kb_ids=[kb["bot"].id], cat_ids=[])
        r = TestClient(app).get("/api/chatbots/k12/servicenow/insights")
        assert r.status_code == 200 and r.json()["releases"] is None
        app.dependency_overrides[current_user] = lambda: User(id=3, name="Out", password_hash="x", is_admin=False, kb_ids=[], cat_ids=[])
        assert TestClient(app).get("/api/chatbots/k12/servicenow/insights").status_code == 404
    finally:
        app.dependency_overrides.clear()
