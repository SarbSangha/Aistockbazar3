"""Browsing activity: what is recorded, for whom, and who may read it."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from test_accounts import browser, plan_id, signup
from test_api import ADMIN, client  # noqa: F401

from app import activity
from app.db import session_scope
from app.models import ActivityEvent, User

VISIT = "visit-0001"


def send(b, *events, visit=VISIT):
    return b.post("/api/activity", json={"visit": visit, "events": list(events)})


def timeline(client, uid, **params):
    return client.get(f"/api/admin/customers/{uid}/activity", params=params, headers=ADMIN).json()


def uid_of(b):
    return b.get("/api/auth/me").json()["user"]["id"]


def test_customer_timeline(client):
    b = signup("walker@example.com")
    uid = uid_of(b)
    code = client.get("/api/images", params={"page_size": 1}).json()["items"][0]["code"]
    assert send(b, {"kind": "search", "subject": "  Holi   colours ", "value": 0, "ago_ms": 5000},
                {"kind": "image_view", "subject": code, "ago_ms": 1000}, {"kind": "plans_view"}).status_code == 204
    b.post("/api/account/requests", json={"plan": "monthly"})
    client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN, json={"plan_id": plan_id(client, "monthly")})
    b.post("/api/account/licences", json={"code": code})
    b.post("/api/account/licences", json={"code": code})  # already licensed: not a second licence
    b.get(f"/api/account/licences/{code}/download")
    b.post("/api/auth/logout")

    t = timeline(client, uid)
    kinds = [e["kind"] for e in t["items"]]
    assert sorted(kinds) == sorted(["signup", "search", "image_view", "plans_view", "plan_request", "licence", "download", "logout"])
    assert kinds[0] == "logout"
    view = next(e for e in t["items"] if e["kind"] == "image_view")
    assert view["image"]["code"] == code and view["image"]["thumb_url"] and view["customer"]["id"] == uid
    assert next(e for e in t["items"] if e["kind"] == "plan_request")["plan"] == "Subscription"
    s = t["summary"]
    assert s["visits"] == 1 and s["top_searches"] == [{"q": "holi colours", "count": 1}] and s["last_seen"]
    assert [e["kind"] for e in timeline(client, uid, group="searches")["items"]] == ["search"]
    row = next(c for c in client.get("/api/admin/customers", headers=ADMIN).json()["items"] if c["id"] == uid)
    assert row["last_seen"]


def test_browser_cannot_invent_server_events(client):
    b = signup("forger@example.com")
    uid = uid_of(b)
    assert send(b, {"kind": "licence", "subject": "AB-1"}, {"kind": "login"}).status_code == 204
    assert [e["kind"] for e in timeline(client, uid)["items"]] == ["signup"]
    assert send(b, {"kind": "search", "subject": "x" * 201}).status_code == 422
    assert send(b, *[{"kind": "page_view"}] * 51).status_code == 422


def test_guests_stay_anonymous(client):
    b = browser()
    send(b, {"kind": "search", "subject": "Kite festival", "value": 3}, visit="guest-visit-1")
    b.post("/api/auth/signup", json={"email": "later@example.com", "password": "correct horse 1"})
    assert [e["kind"] for e in timeline(client, uid_of(b))["items"]] == ["signup"]  # not linked afterwards
    guests = client.get("/api/admin/browsing", params={"who": "guests"}, headers=ADMIN).json()["items"]
    assert [(e["subject"], e["customer"]) for e in guests] == [("Kite festival", None)]


def test_feed_filters_by_plan_and_words(client):
    paid, free = signup("paid@example.com"), signup("free@example.com")
    pack = plan_id(client, "pack-10")
    client.post(f"/api/admin/customers/{uid_of(paid)}/activate", headers=ADMIN, json={"plan_id": pack})
    send(paid, {"kind": "search", "subject": "monsoon", "value": 0})
    send(free, {"kind": "search", "subject": "100% monsoon", "value": 2})

    def who(**params):
        r = client.get("/api/admin/browsing", params={"group": "searches", **params}, headers=ADMIN)
        assert r.status_code == 200, r.text
        return {e["customer"]["email"] for e in r.json()["items"] if e["customer"]}

    assert who(plan=pack) == {"paid@example.com"}
    assert "free@example.com" in who(plan="none") and "paid@example.com" not in who(plan="none")
    assert who(q="monsoon") == {"paid@example.com", "free@example.com"}
    assert who(q="100%") == {"free@example.com"}  # % is a character, not a wildcard
    assert who(q="free@") == {"free@example.com"}
    i = client.get("/api/admin/insights", headers=ADMIN).json()
    assert {"q": "monsoon", "count": 1} in i["empty_searches"]
    assert i["active_customers"] >= 2 and i["counts"]["search"] >= 3


def test_only_owners_read_it_and_staff_are_not_recorded(client):
    b = signup("nosy@example.com")
    uid = uid_of(b)
    for path in ("/api/admin/browsing", "/api/admin/insights", f"/api/admin/customers/{uid}/activity"):
        assert b.get(path).status_code == 401
    with session_scope() as db:
        db.get(User, uid).role = "contributor"
    assert b.get("/api/admin/browsing").status_code == 403
    send(b, {"kind": "search", "subject": "staff looking"})
    with session_scope() as db:
        assert db.scalars(select(ActivityEvent).where(ActivityEvent.subject == "staff looking")).first() is None


def test_devices_and_remote_sign_out(client):
    b = signup("devices@example.com")
    uid = uid_of(b)
    assert len(client.get(f"/api/admin/customers/{uid}", headers=ADMIN).json()["sessions"]) == 1
    assert client.post(f"/api/admin/customers/{uid}/sign-out", headers=ADMIN).json()["sessions"] == []
    assert b.get("/api/auth/me").json()["user"] is None
    assert activity.device("Mozilla/5.0 (Windows NT 10.0) Chrome/140.0 Safari/537.36 Edg/140.0") == "Edge on Windows"
    assert activity.device("") == "Unknown device"


def test_old_events_are_deleted(client, monkeypatch):
    with session_scope() as db:
        activity.record(db, None, "search", "ancient", at=datetime.now(timezone.utc) - timedelta(days=activity.ACTIVITY_DAYS + 1))
    monkeypatch.setattr(activity, "_last_prune", 0.0)
    send(browser(), {"kind": "page_view", "subject": "/"})
    with session_scope() as db:
        assert db.scalars(select(ActivityEvent).where(ActivityEvent.subject == "ancient")).first() is None
