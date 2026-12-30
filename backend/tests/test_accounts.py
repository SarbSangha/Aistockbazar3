"""Accounts, plans, subscriptions, credits, licences and staff roles.

Shares the throwaway database set up by test_api. Each "browser" is its own TestClient so
cookies (sessions) don't leak between people.
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_api import ADMIN, client, make_jpeg  # noqa: F401  (client: module fixture that runs startup)

from app import billing
from app.db import session_scope
from app.main import app
from app.models import CreditGrant, Subscription, User

XRW = {"X-Requested-With": "test"}


def browser() -> TestClient:
    return TestClient(app, headers=XRW)


def signup(email: str, password: str = "correct horse 1") -> TestClient:
    b = browser()
    r = b.post("/api/auth/signup", json={"email": email, "password": password, "name": "Asha"})
    assert r.status_code == 201, r.text
    return b


def plan_id(c, slug: str) -> int:
    return next(p["id"] for p in c.get("/api/admin/plans", headers=ADMIN).json() if p["slug"] == slug)


def test_signup_signin_signout(client):
    b = signup("Asha@Example.com")
    me = b.get("/api/auth/me").json()["user"]
    assert me["email"] == "asha@example.com" and me["role"] == "customer" and not me["staff"]
    assert browser().post("/api/auth/signup", json={"email": "asha@example.com", "password": "another pass 9"}).status_code == 409
    assert browser().post("/api/auth/signup", json={"email": "weak@example.com", "password": "12345678"}).status_code == 422

    b.post("/api/auth/logout")
    assert b.get("/api/auth/me").json()["user"] is None
    assert b.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong password"}).status_code == 401
    assert b.post("/api/auth/login", json={"email": " ASHA@example.com", "password": "correct horse 1"}).status_code == 200
    assert b.get("/api/account").status_code == 200
    # A customer is not staff.
    assert b.get("/api/admin/customers").status_code == 401


def test_session_changes_need_the_csrf_header(client):
    b = signup("csrf@example.com")
    bare = TestClient(app, cookies=b.cookies)  # same session, no X-Requested-With
    r = bare.post("/api/account/requests", json={"plan": "monthly"})
    assert r.status_code == 403
    assert b.post("/api/account/requests", json={"plan": "monthly"}).status_code == 201


def test_plans_are_public_and_editable(client):
    plans = client.get("/api/plans").json()
    assert [p["slug"] for p in plans["plans"]] == ["monthly", "pack-10"]
    assert plans["single_from_inr"] == 999
    pid = plan_id(client, "monthly")
    r = client.patch(f"/api/admin/plans/{pid}", json={"price_inr": 8999}, headers=ADMIN)
    assert r.json()["price_inr"] == 8999
    client.patch(f"/api/admin/plans/{pid}", json={"price_inr": 9999}, headers=ADMIN)
    new = client.post("/api/admin/plans", headers=ADMIN, json={
        "name": "Yearly", "kind": "subscription", "price_inr": 99999, "credits": 25, "interval_months": 12,
        "active": False})
    assert new.status_code == 201 and new.json()["slug"] == "yearly"
    assert "yearly" not in [p["slug"] for p in client.get("/api/plans").json()["plans"]]  # inactive: hidden


def test_request_activate_license_download(client):
    b = signup("buyer@example.com")
    assert b.post("/api/account/requests", json={"plan": "monthly", "message": "UPI tonight"}).status_code == 201
    pending = client.get("/api/admin/requests", headers=ADMIN).json()["items"]
    req = next(r for r in pending if r["customer"]["email"] == "buyer@example.com")
    uid = req["customer"]["id"]

    # Nothing to spend yet.
    code = client.get("/api/images", params={"page_size": 3}).json()["items"][0]["code"]
    assert b.post("/api/account/licences", json={"code": code}).status_code == 402

    detail = client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN, json={
        "plan_id": plan_id(client, "monthly"), "periods": 3, "method": "upi", "reference": "UTR123"}).json()
    assert detail["subscription"]["plan"]["slug"] == "monthly" and detail["credits"] == 25
    assert detail["payments"][0]["amount_inr"] == 3 * 9999 and detail["payments"][0]["reference"] == "UTR123"
    assert detail["requests"] == []  # the request is closed by activating

    acct = b.get("/api/account").json()
    assert acct["credits"] == 25 and acct["subscription"]["next_credits_at"]

    r = b.post("/api/account/licences", json={"code": code}).json()
    assert r["spent"] and r["credits"] == 24
    again = b.post("/api/account/licences", json={"code": code}).json()
    assert not again["spent"] and again["credits"] == 24  # licensed already: free

    dl = b.get(f"/api/account/licences/{code}/download")
    assert dl.status_code == 200 and dl.headers["content-type"].startswith("image/") and len(dl.content) > 1000
    other = client.get("/api/images", params={"page_size": 3}).json()["items"][1]["code"]
    assert b.get(f"/api/account/licences/{other}/download").status_code == 403
    assert b.get("/api/account/licences").json()["total"] == 1

    # A licensed image can't be deleted.
    assert client.delete(f"/api/images/{code}", headers=ADMIN).status_code == 409

    # Activating a different subscription while one is active is refused.
    yearly = plan_id(client, "yearly")
    assert client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN,
                       json={"plan_id": yearly, "periods": 1}).status_code == 409

    # Take all but one credit away, use it, then run out.
    left = client.post(f"/api/admin/customers/{uid}/credits", headers=ADMIN, json={"delta": -23, "note": "test"}).json()
    assert left["credits"] == 1
    assert b.post("/api/account/licences", json={"code": other}).json()["credits"] == 0
    third = client.get("/api/images", params={"page_size": 3}).json()["items"][2]["code"]
    assert b.post("/api/account/licences", json={"code": third}).status_code == 402

    log = [e["action"] for e in client.get("/api/admin/activity", headers=ADMIN).json()["items"]]
    assert "subscription.activate" in log and "credits.adjust" in log


def test_periods_renew_roll_over_and_expire(client):
    b = signup("renew@example.com")
    uid = b.get("/api/auth/me").json()["user"]["id"]
    client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN,
                json={"plan_id": plan_id(client, "monthly"), "periods": 2, "method": "bank"})

    # Jump a month ahead: the second period starts and issues 25 more; the first 25 roll over.
    with session_scope() as db:
        sub = db.scalars(select(Subscription).where(Subscription.user_id == uid)).unique().one()
        shift = timedelta(days=31)
        for col in ("started_at", "current_period_start", "current_period_end", "paid_until"):
            setattr(sub, col, billing.aware(getattr(sub, col)) - shift)
        for g in db.scalars(select(CreditGrant).where(CreditGrant.user_id == uid)).unique():
            g.starts_at, g.expires_at = billing.aware(g.starts_at) - shift, billing.aware(g.expires_at) - shift
    acct = b.get("/api/account").json()
    assert acct["credits"] == 50 and len(acct["grants"]) == 2

    # Jump past what was paid: the subscription ends, rolled-over credits remain until they expire.
    with session_scope() as db:
        sub = db.scalars(select(Subscription).where(Subscription.user_id == uid)).unique().one()
        shift = timedelta(days=40)
        for col in ("started_at", "current_period_start", "current_period_end", "paid_until"):
            setattr(sub, col, billing.aware(getattr(sub, col)) - shift)
        for g in db.scalars(select(CreditGrant).where(CreditGrant.user_id == uid)).unique():
            g.starts_at, g.expires_at = billing.aware(g.starts_at) - shift, billing.aware(g.expires_at) - shift
    acct = b.get("/api/account").json()
    assert acct["subscription"] is None
    assert acct["credits"] == 25  # the second period's credits roll over for one more month


def test_pack_and_cancel(client):
    b = signup("pack@example.com")
    uid = b.get("/api/auth/me").json()["user"]["id"]
    d = client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN,
                    json={"plan_id": plan_id(client, "pack-10"), "periods": 2, "method": "invoice", "reference": "INV-7"}).json()
    assert d["credits"] == 20 and d["subscription"] is None and d["payments"][0]["amount_inr"] == 2 * 7999

    client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN,
                json={"plan_id": plan_id(client, "monthly"), "periods": 6, "method": "free"})
    d = client.post(f"/api/admin/customers/{uid}/subscription/cancel", headers=ADMIN, json={"when": "period_end"}).json()
    assert d["subscription"]["next_credits_at"] is None and d["credits"] == 45  # ends after this period
    d = client.post(f"/api/admin/customers/{uid}/subscription/cancel", headers=ADMIN, json={"when": "now"}).json()
    assert d["subscription"] is None and d["credits"] == 20  # the pack stays, subscription credits go


def test_admin_setup_roles_and_team(client):
    # Setup needs the server's token, and only works once.
    b = browser()
    assert b.post("/api/admin/setup", json={"email": "owner@example.com", "password": "owner pass 123", "token": "nope"}).status_code == 401
    r = b.post("/api/admin/setup", json={"email": "owner@example.com", "password": "owner pass 123", "token": "secret"})
    assert r.status_code == 201 and r.json()["user"]["role"] == "owner"
    assert browser().post("/api/admin/setup", json={"email": "x@example.com", "password": "another 123", "token": "secret"}).status_code == 409
    s = b.get("/api/admin/session").json()
    assert s["ok"] and s["role"] == "owner" and s["user"]["email"] == "owner@example.com"

    # The owner adds a contributor, who can upload but not see customers.
    added = b.post("/api/admin/team", json={"email": "uploader@example.com", "role": "contributor"}).json()
    c = browser()
    assert c.post("/api/auth/login", json={"email": "uploader@example.com", "password": added["temporary_password"]}).status_code == 200
    assert c.get("/api/admin/session").json()["role"] == "contributor"
    assert c.get("/api/admin/customers").status_code == 403
    up = c.post("/api/images", files={"file": ("c.jpg", make_jpeg(700, 500, (1, 2, 250)), "image/jpeg")},
                data={"title": "Contributor upload", "category": "travel"})
    assert up.status_code == 201
    assert c.delete(f"/api/images/{up.json()['code']}").status_code == 204

    # The last owner can't be demoted.
    owner_id = r.json()["user"]["id"]
    assert b.patch(f"/api/admin/team/{owner_id}", json={"role": "contributor"}).status_code == 409
    events = {(e["action"], e["actor"]) for e in b.get("/api/admin/activity").json()["items"]}
    assert ("team.add", "owner@example.com") in events
    assert ("image.upload", "uploader@example.com") in events
    assert ("image.delete", "uploader@example.com") in events

    # A disabled contributor is signed out.
    cid = added["member"]["id"]
    b.patch(f"/api/admin/team/{cid}", json={"status": "disabled"})
    assert c.get("/api/admin/session").json()["ok"] is False


def test_google_sign_in_needs_setup(client):
    assert client.get("/api/auth/config").json()["google_client_id"] is None
    assert browser().post("/api/auth/google", json={"credential": "x.y.z"}).status_code == 404


def test_login_throttle(client):
    signup("slow@example.com")
    b = browser()
    codes = [b.post("/api/auth/login", json={"email": "slow@example.com", "password": f"bad {i}"}).status_code for i in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429  # 8 wrong passwords per email
    # Once blocked, even the right password waits.
    assert b.post("/api/auth/login", json={"email": "slow@example.com", "password": "correct horse 1"}).status_code == 429


def test_team_accounts_cannot_request_plans(client):
    b = signup("joined-team@example.com")
    uid = b.get("/api/auth/me").json()["user"]["id"]
    for role in ("contributor", "owner"):
        with session_scope() as db:
            db.get(User, uid).role = role
        assert b.post("/api/account/requests", json={"plan": "monthly"}).status_code == 403
    assert b.get("/api/account").json()["requests"] == []


def test_set_password_from_the_command_line(client, monkeypatch, capsys):
    from app import cli
    email = "lockedout@example.com"
    headers = {"X-Requested-With": "aisb"}
    with TestClient(app) as c:
        assert c.post("/api/auth/signup", headers=headers, json={"email": email, "password": "first-pass-1", "name": "Lo"}).status_code == 201
        typed = iter(["short", "second-pass-2", "different-3", "second-pass-2", "second-pass-2"])
        monkeypatch.setattr(cli.getpass, "getpass", lambda _: next(typed))
        assert cli.main(["set-password", "nobody@example.com"]) == 1
        assert cli.main(["set-password", email]) == 1  # too short
        assert cli.main(["set-password", email]) == 1  # not the same twice
        assert cli.main(["set-password", email.upper()]) == 0
        assert "second-pass-2" not in capsys.readouterr().out
        assert c.get("/api/auth/me").json().get("user") is None
        assert c.post("/api/auth/login", headers=headers, json={"email": email, "password": "first-pass-1"}).status_code == 401
        assert c.post("/api/auth/login", headers=headers, json={"email": email, "password": "second-pass-2"}).status_code == 200
