"""Category access: a user who has only some categories of a KB sees and changes only those (and their subcategories)."""
from __future__ import annotations

import pytest

from conftest import needs_db

pytestmark = needs_db


@pytest.fixture()
def world(env):
    """KB with Finance > Refunds and a separate Housing category, one article in each, one uncategorized, a link in each."""
    from app.models import SnArticle, SnCategory, SnLink, User

    s, bot, _ = env
    fin = SnCategory(chatbot_id=bot.id, sys_id="f" * 32, name="Finance", path="Finance", position=0)
    s.add(fin)
    s.flush()
    ref = SnCategory(chatbot_id=bot.id, sys_id="r" * 32, parent_id=fin.id, name="Refunds", path="Finance > Refunds", position=1)
    hou = SnCategory(chatbot_id=bot.id, sys_id="h" * 32, name="Housing", path="Housing", position=2)
    s.add_all([ref, hou])
    s.flush()
    arts = {}
    for name, cat in (("refund", ref.id), ("housing", hou.id), ("none", None)):
        arts[name] = SnArticle(chatbot_id=bot.id, status="published", title=name, content=name, sn_content=name, category_id=cat)
        s.add(arts[name])
    links = {"refund": SnLink(chatbot_id=bot.id, category_id=ref.id, url="https://x.edu/r"),
             "housing": SnLink(chatbot_id=bot.id, category_id=hou.id, url="https://x.edu/h")}
    s.add_all(links.values())
    s.commit()
    return {"bot": bot, "fin": fin, "ref": ref, "hou": hou, "arts": arts, "links": links, "User": User, "s": s}


def client_as(env, user):
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app
    from app.users import current_user

    app.dependency_overrides[get_db] = lambda: env[0]
    app.dependency_overrides[current_user] = lambda: user
    return TestClient(app)


@pytest.fixture()
def finance_user(env, world):
    """Has Finance only (so Refunds too, as its subcategory)."""
    from app.main import app

    u = world["User"](id=2, name="Fin", password_hash="x", is_admin=False, kb_ids=[], cat_ids=[world["fin"].id])
    yield client_as(env, u)
    app.dependency_overrides.clear()


def test_allowed_cats_rules(env, world) -> None:
    from app.users import allowed_cats

    s, bot, U = world["s"], world["bot"], world["User"]
    assert allowed_cats(s, U(is_admin=True, kb_ids=[], cat_ids=[]), bot.id) is None            # admin: everything
    assert allowed_cats(s, U(is_admin=False, kb_ids=[bot.id], cat_ids=[]), bot.id) is None     # whole KB
    assert allowed_cats(s, U(is_admin=False, kb_ids=[], cat_ids=[]), bot.id) == set()          # nothing picked: no access
    assert allowed_cats(s, U(is_admin=False, kb_ids=[], cat_ids=[world["fin"].id]), bot.id) == {world["fin"].id, world["ref"].id}


def test_no_categories_means_no_kb(env, world) -> None:
    from app.main import app

    c = client_as(env, world["User"](id=3, name="No", password_hash="x", is_admin=False, kb_ids=[], cat_ids=[]))
    try:
        assert c.get("/api/chatbots").json() == []
        assert c.get("/api/chatbots/k12/servicenow/articles?status=published").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_lists_show_only_my_categories(finance_user, world) -> None:
    c = finance_user
    titles = [a["title"] for a in c.get("/api/chatbots/k12/servicenow/articles?status=published").json()["articles"]]
    assert titles == ["refund"]
    assert [x["name"] for x in c.get("/api/chatbots/k12/servicenow/categories").json()["categories"]] == ["Finance", "Refunds"]
    assert sorted(l["url"] for l in c.get("/api/chatbots/k12/servicenow/links").json()) == ["https://x.edu/h", "https://x.edu/r"]  # all links
    assert c.get("/api/chatbots/k12/servicenow/review-summary").json()["status"]["published"] == 1


def test_subcategory_alone_shows_its_parent_as_a_folder(env, world) -> None:
    """With only Refunds, Finance comes back as a folder (open: False) so the tree can reach Refunds, without opening Finance."""
    from app.main import app

    c = client_as(env, world["User"](id=4, name="Ref", password_hash="x", is_admin=False, kb_ids=[], cat_ids=[world["ref"].id]))
    try:
        cats = c.get("/api/chatbots/k12/servicenow/categories").json()["categories"]
        assert [(x["name"], x["parent_id"], x["open"]) for x in cats] == [("Finance", None, False), ("Refunds", world["fin"].id, True)]
        # the folder lists only what is inside the user's categories
        r = c.get(f"/api/chatbots/k12/servicenow/articles?status=published&category={world['fin'].id}&sub=true").json()
        assert [a["title"] for a in r["articles"]] == ["refund"]
        assert c.post("/api/chatbots/k12/servicenow/articles", json={"title": "t", "content": "c", "category_id": world["fin"].id}).status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_other_category_items_are_not_found(finance_user, world) -> None:
    c, a, l = finance_user, world["arts"], world["links"]
    assert c.get(f"/api/servicenow/articles/{a['refund'].id}").status_code == 200
    assert c.get(f"/api/servicenow/articles/{a['housing'].id}").status_code == 404
    assert c.get(f"/api/servicenow/articles/{a['none'].id}").status_code == 404
    assert c.patch(f"/api/servicenow/articles/{a['housing'].id}", json={"title": "x"}).status_code == 404


def test_cannot_move_or_create_outside_my_categories(finance_user, world) -> None:
    c, a = finance_user, world["arts"]
    r = c.patch(f"/api/servicenow/articles/{a['refund'].id}", json={"category_id": world["hou"].id})
    assert r.status_code == 403
    assert c.post("/api/chatbots/k12/servicenow/articles", json={"title": "t", "content": "c", "category_id": world["hou"].id}).status_code == 403
    assert c.post("/api/chatbots/k12/servicenow/articles", json={"title": "t", "content": "c"}).status_code == 403
    assert c.post("/api/chatbots/k12/servicenow/articles", json={"title": "t", "content": "c", "category_id": world["ref"].id}).status_code == 200


def test_only_admins_change_web_links(env, world, finance_user) -> None:
    """Everyone sees every web link; only admins add, edit or remove them."""
    from app.main import app

    l = world["links"]["refund"]                 # in the user's own category: still not theirs to change
    whole = client_as(env, world["User"](id=5, name="Whole", password_hash="x", is_admin=False, kb_ids=[world["bot"].id], cat_ids=[]))
    try:
        for c in (finance_user, whole):
            assert c.post("/api/chatbots/k12/servicenow/links", json={"category_id": world["ref"].id, "url": "https://x.edu/z"}).status_code == 403
            assert c.patch(f"/api/servicenow/links/{l.id}", json={"label": "x"}).status_code == 403
            assert c.delete(f"/api/servicenow/links/{l.id}").status_code == 403
        assert world["s"].get(type(l), l.id) is not None      # not deleted
        admin = client_as(env, world["User"](id=1, name="Pat", password_hash="x", is_admin=True))
        assert admin.post("/api/chatbots/k12/servicenow/links", json={"category_id": world["hou"].id, "url": "https://x.edu/z"}).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_releases_are_admin_only(env, world, finance_user) -> None:
    from app.main import app

    whole = client_as(env, world["User"](id=5, name="Whole", password_hash="x", is_admin=False, kb_ids=[world["bot"].id], cat_ids=[]))
    try:
        for c in (finance_user, whole):     # category-only and whole-KB non-admins alike
            for path in ("draft", "versions", "export?scope=everything"):
                assert c.get(f"/api/chatbots/k12/servicenow/{path}").status_code == 403
            assert c.post("/api/chatbots/k12/servicenow/publish", json={}).status_code == 403
            assert c.get("/api/chatbots/k12/servicenow/overview").json()["releases"] is False
            assert c.get("/api/chatbots/k12/servicenow/review-summary").json()["releases"] is False
        admin = client_as(env, world["User"](id=1, name="Pat", password_hash="x", is_admin=True))
        assert admin.get("/api/chatbots/k12/servicenow/draft").status_code == 200
        assert admin.get("/api/chatbots/k12/servicenow/overview").json()["releases"] is True
    finally:
        app.dependency_overrides.clear()


def test_history_shows_only_my_articles(finance_user, world) -> None:
    from app import servicenow as sn

    s, a = world["s"], world["arts"]
    sn.record(s, world["bot"].id, "edited", "Pat", "edited refund", article_id=a["refund"].id)
    sn.record(s, world["bot"].id, "edited", "Pat", "edited housing", article_id=a["housing"].id)
    s.commit()
    items = finance_user.get("/api/chatbots/k12/activity").json()["items"]
    assert [i["summary"] for i in items] == ["edited refund"]


def test_admin_saves_category_picks(api_client, world) -> None:
    r = api_client.post("/api/admin/users", json={"name": "Cat", "password": "12345678", "cat_ids": [world["ref"].id]})
    assert r.status_code == 200 and r.json()["cat_ids"] == [world["ref"].id]
    assert api_client.post("/api/admin/users", json={"name": "Bad", "password": "12345678", "cat_ids": [999999]}).status_code == 400
    cats = api_client.get("/api/admin/categories").json()
    assert {c["path"] for c in cats} == {"Finance", "Finance > Refunds", "Housing"}
