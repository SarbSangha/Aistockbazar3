"""Simultaneous requests: nobody gets credits twice, pays for nothing, or sees a server error.

These matter most on Postgres, which runs requests truly side by side (see TEST_DATABASE_URL in test_api).
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from test_accounts import XRW, plan_id, signup
from test_api import ADMIN, client  # noqa: F401

from app import billing
from app.db import session_scope
from app.main import app
from app.models import CreditGrant, Licence, Payment, PlanRequest, Subscription, User

N = 6
ROUNDS = range(3)


def together(*calls):
    """Run every call at the same moment, each in its own thread; returns their results."""
    gate = threading.Barrier(len(calls))

    def run(call):
        gate.wait()
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def quiet(cookies=None, headers=XRW):
    """A browser that reports server errors as 500 instead of raising them here."""
    return TestClient(app, headers=headers, cookies=cookies, raise_server_exceptions=False)


def customer(email):
    b = signup(email)
    return b, b.get("/api/auth/me").json()["user"]["id"]


@pytest.fixture(autouse=True)
def no_signup_limit(monkeypatch):
    from app.routers import accounts

    monkeypatch.setattr(accounts.signup_throttle, "limit", 10_000)


@pytest.mark.parametrize("n", ROUNDS)
def test_same_email_signs_up_once(client, n):
    body = {"email": f"twice{n}@example.com", "password": "correct horse 1"}
    codes = [r.status_code for r in together(*[
        (lambda c: lambda: c.post("/api/auth/signup", json=body))(quiet()) for _ in range(N)])]
    assert sorted(codes) == [201] + [409] * (N - 1)


@pytest.mark.parametrize("n", ROUNDS)
def test_renewal_issues_credits_once(client, n):
    b, uid = customer(f"renewrace{n}@example.com")
    client.post(f"/api/admin/customers/{uid}/activate", headers=ADMIN, json={"plan_id": plan_id(client, "monthly"), "periods": 3})
    with session_scope() as db:
        sub = db.scalars(select(Subscription).where(Subscription.user_id == uid)).unique().one()
        for col in ("started_at", "current_period_start", "current_period_end", "paid_until"):
            setattr(sub, col, billing.aware(getattr(sub, col)) - timedelta(days=31))
    codes = [r.status_code for r in together(*[(lambda c: lambda: c.get("/api/account"))(quiet(b.cookies)) for _ in range(N)])]
    assert codes == [200] * N
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(CreditGrant).where(CreditGrant.user_id == uid)) == 2


@pytest.mark.parametrize("n", ROUNDS)
def test_payments_recorded_together_all_count(client, n):
    _, uid = customer(f"payrace{n}@example.com")
    body = {"plan_id": plan_id(client, "monthly"), "periods": 1}
    admin = {**XRW, **ADMIN}
    codes = [r.status_code for r in together(*[
        (lambda c: lambda: c.post(f"/api/admin/customers/{uid}/activate", json=body))(quiet(headers=admin)) for _ in range(4)])]
    assert codes == [200] * 4
    with session_scope() as db:
        sub = db.scalars(select(Subscription).where(Subscription.user_id == uid)).unique().one()  # one subscription
        assert billing.aware(sub.paid_until) >= billing.aware(sub.started_at) + timedelta(days=4 * 28)  # for four months
        assert db.scalar(select(func.count()).select_from(Payment).where(Payment.user_id == uid)) == 4


@pytest.mark.parametrize("n", ROUNDS)
def test_one_request_per_plan(client, n):
    b, uid = customer(f"askrace{n}@example.com")
    codes = [r.status_code for r in together(*[
        (lambda c: lambda: c.post("/api/account/requests", json={"plan": "monthly"}))(quiet(b.cookies)) for _ in range(N)])]
    assert codes == [201] * N
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(PlanRequest).where(PlanRequest.user_id == uid)) == 1


@pytest.mark.parametrize("n", ROUNDS)
def test_last_credit_is_spent_once(client, n):
    b, uid = customer(f"lastcredit{n}@example.com")
    client.post(f"/api/admin/customers/{uid}/credits", headers=ADMIN, json={"delta": 1})
    codes = [i["code"] for i in client.get("/api/images", params={"page_size": N}).json()["items"]]
    got = [r.status_code for r in together(*[
        (lambda c, code: lambda: c.post("/api/account/licences", json={"code": code}))(quiet(b.cookies), code) for code in codes])]
    assert sorted(got) == [200] + [402] * (N - 1)

    client.post(f"/api/admin/customers/{uid}/credits", headers=ADMIN, json={"delta": 5})
    with session_scope() as db:
        held = set(db.scalars(select(Licence.image_id).where(Licence.user_id == uid)))
    new = next(i for i in client.get("/api/images", params={"page_size": 20}).json()["items"] if i["id"] not in held)["code"]
    got = [r.status_code for r in together(*[
        (lambda c: lambda: c.post("/api/account/licences", json={"code": new}))(quiet(b.cookies)) for _ in range(N)])]
    assert got == [200] * N
    assert b.get("/api/account").json()["credits"] == 4  # the same image six times costs one credit


@pytest.mark.parametrize("n", ROUNDS)
def test_removing_credits_together(client, n):
    _, uid = customer(f"removerace{n}@example.com")
    client.post(f"/api/admin/customers/{uid}/credits", headers=ADMIN, json={"delta": 10})
    admin = {**XRW, **ADMIN}
    codes = [r.status_code for r in together(*[
        (lambda c: lambda: c.post(f"/api/admin/customers/{uid}/credits", json={"delta": -3}))(quiet(headers=admin)) for _ in range(5)])]
    assert sorted(codes) == [200] * 3 + [409] * 2
    with session_scope() as db:
        assert billing.credits_left(db, uid) == 1


def test_only_one_first_owner(client):
    bodies = [{"email": f"owner{i}@example.com", "password": "owner pass 123", "token": "secret"} for i in range(N)]
    codes = [r.status_code for r in together(*[
        (lambda c, body: lambda: c.post("/api/admin/setup", json=body))(quiet(), body) for body in bodies])]
    assert sorted(codes) == [201] + [409] * (N - 1)
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.role == "owner")) == 1
