"""Browsing activity: the site sends it here, owners read it in admin."""
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import activity
from ..auth import Staff, Throttle, client_ip, optional_user, require_owner
from ..db import get_db
from ..models import User
from .admin import _customer, _page

router = APIRouter(prefix="/api", tags=["activity"])

# Batches per address: generous (offices share one), but stops a script filling the table.
_throttle = Throttle(limit=300, window_s=60)

Group = Literal["all", "searches", "images", "plans", "licences", "account", "pages"]


class EventIn(BaseModel):
    kind: str = Field(max_length=24)
    subject: str = Field(default="", max_length=200)
    value: int | None = Field(default=None, ge=0, le=1_000_000_000)
    detail: str = Field(default="", max_length=300)
    ago_ms: int = Field(default=0, ge=0, description="How long before sending it happened")


class BatchIn(BaseModel):
    visit: str = Field(pattern=r"^[A-Za-z0-9-]{8,40}$")
    events: list[EventIn] = Field(min_length=1, max_length=50)


@router.post("/activity", status_code=204)
def receive(body: BatchIn, request: Request, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    ip = client_ip(request)
    if _throttle.blocked(ip):
        raise HTTPException(status_code=429, detail="Too much activity from here")
    _throttle.fail(ip)
    now = datetime.now(timezone.utc)
    for e in body.events:
        if e.kind in activity.BROWSER_KINDS:  # others are ignored: only the server records those
            at = now - timedelta(milliseconds=min(e.ago_ms, 3_600_000))
            activity.record(db, user, e.kind, re.sub(r"\s+", " ", e.subject).strip(), value=e.value, detail=e.detail.strip(),
                            visit_id=body.visit, at=at)
    activity.prune(db)


@router.get("/admin/browsing")
def browsing(who: Literal["all", "customers", "guests"] = "all", group: Group = "all",
             plan: str = Query(default="any", pattern=r"^(any|none|\d{1,9})$", description="any, none, or a plan id"),
             q: str = Query(default="", max_length=120), days: int = Query(default=30, ge=1, le=3650),
             page: int = Query(default=1, ge=1, le=10000), page_size: int = Query(default=50, ge=1, le=200),
             staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    rows, total = _page(activity.feed(who=who, group=group, plan=plan, q=q, days=days), db, page, page_size)
    return {"items": activity.events_out(db, rows), "total": total, "page": page, "has_more": page * page_size < total}


@router.get("/admin/insights")
def insights(days: int = Query(default=30, ge=1, le=3650), staff: Staff = Depends(require_owner),
             db: Session = Depends(get_db)):
    return activity.insights(db, days)


@router.get("/admin/customers/{user_id}/activity")
def customer_activity(user_id: int, group: Group = "all", page: int = Query(default=1, ge=1, le=10000),
                      page_size: int = Query(default=50, ge=1, le=200), staff: Staff = Depends(require_owner),
                      db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    rows, total = _page(activity.feed(user_id=user.id, group=group), db, page, page_size)
    return {"items": activity.events_out(db, rows), "total": total, "page": page, "has_more": page * page_size < total,
            "summary": activity.customer_summary(db, user.id) if page == 1 else None}
