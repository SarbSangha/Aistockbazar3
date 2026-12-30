"""What people do on the site, for the admin's Browsing tab and each customer's timeline.

- Browsing events come from the browser in batches (POST /api/activity) and can only be the
  kinds in BROWSER_KINDS. Sign-ins, plan requests, licences and downloads are recorded by the
  server where they happen, so a browser can't invent them.
- Signed-out visitors are recorded without a name, and are never linked to an account later.
- Staff are not recorded. IP addresses are not stored.
- Events are deleted after ACTIVITY_DAYS.
"""
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.orm import Session

from .config import ACTIVITY_DAYS
from .models import ActivityEvent, CreditGrant, Image, Plan, Subscription, User

BROWSER_KINDS = {
    "page_view", "saved_view", "search", "filter", "category", "collection", "colour_search", "style_match",
    "image_view", "similar", "save", "unsave", "preview_download", "studio", "moodboard", "plans_view", "plan_choose",
    "cart_view", "cart_add", "cart_remove", "compare", "share",
}
GROUPS = {
    "searches": ["search", "filter", "category", "collection", "colour_search", "style_match"],
    "images": ["image_view", "similar", "save", "unsave", "preview_download", "studio", "moodboard",
               "cart_view", "cart_add", "cart_remove", "compare", "share"],
    "plans": ["plans_view", "plan_choose", "plan_request", "plan_withdraw"],
    "licences": ["licence", "download"],
    "account": ["signup", "login", "logout", "password_change"],
    "pages": ["page_view", "saved_view"],
}
IMAGE_KINDS = {"image_view", "similar", "save", "unsave", "preview_download", "studio", "licence", "download",
               "cart_add", "cart_remove", "compare", "share"}
PLAN_KINDS = {"plan_choose", "plan_request", "plan_withdraw"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# --- recording -----------------------------------------------------------------------------

def record(db: Session, user: User | None, kind: str, subject: str = "", *, value: int | None = None,
           detail: str = "", visit_id: str = "", at: datetime | None = None) -> None:
    if user is not None and user.role != "customer":
        return
    db.add(ActivityEvent(user_id=user.id if user else None, visit_id=visit_id[:40], kind=kind, subject=subject[:200],
                         value=value, detail=detail[:300], created_at=at or _now()))


_last_prune = 0.0
_prune_lock = threading.Lock()


def prune(db: Session) -> None:
    """Delete events past the retention period; does the work at most once an hour."""
    global _last_prune
    with _prune_lock:
        if _last_prune and time.monotonic() - _last_prune < 3600:
            return
        _last_prune = time.monotonic()
    db.execute(delete(ActivityEvent).where(ActivityEvent.created_at < _now() - timedelta(days=ACTIVITY_DAYS)))


def device(user_agent: str) -> str:
    """'Chrome on Windows' from a User-Agent header."""
    ua = user_agent or ""
    browser = next((n for k, n in (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                                   ("Firefox/", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"),
                                   ("Chrome/", "Chrome"), ("Safari/", "Safari")) if k in ua), "")
    system = next((n for k, n in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                                  ("Mac OS X", "Mac"), ("CrOS", "ChromeOS"), ("Linux", "Linux")) if k in ua), "")
    return " on ".join(x for x in (browser, system) if x) or "Unknown device"


# --- reading ----------------------------------------------------------------------------------

def users_on_plan(plan_id: int | None = None):
    """Ids of customers with a live subscription or unexpired pack: of this plan, or of any."""
    now = _now()
    subs = select(Subscription.user_id).where(Subscription.status == "active", Subscription.paid_until > now)
    packs = select(CreditGrant.user_id).where(CreditGrant.source == "pack", CreditGrant.starts_at <= now,
                                              CreditGrant.expires_at > now)
    if plan_id is not None:
        subs, packs = subs.where(Subscription.plan_id == plan_id), packs.where(CreditGrant.plan_id == plan_id)
    return subs.union(packs)


def last_seen(db: Session, user_ids: list[int]) -> dict[int, datetime]:
    rows = db.execute(select(ActivityEvent.user_id, func.max(ActivityEvent.created_at))
                      .where(ActivityEvent.user_id.in_(user_ids)).group_by(ActivityEvent.user_id)) if user_ids else []
    return {uid: _aware(at) for uid, at in rows}


def feed(*, user_id: int | None = None, who: str = "all", group: str = "all", plan: str = "any",
         q: str = "", days: int | None = None):
    stmt = select(ActivityEvent)
    if user_id is not None:
        stmt = stmt.where(ActivityEvent.user_id == user_id)
    elif who == "customers" or plan != "any":
        stmt = stmt.where(ActivityEvent.user_id.is_not(None))
    elif who == "guests":
        stmt = stmt.where(ActivityEvent.user_id.is_(None))
    if group != "all":
        stmt = stmt.where(ActivityEvent.kind.in_(GROUPS[group]))
    if plan == "none":
        stmt = stmt.where(ActivityEvent.user_id.not_in(users_on_plan()))
    elif plan != "any":
        stmt = stmt.where(ActivityEvent.user_id.in_(users_on_plan(int(plan))))
    if q.strip():
        term = q.strip().lower()
        people = select(User.id).where(or_(func.lower(User.email).contains(term, autoescape=True),
                                           func.lower(User.name).contains(term, autoescape=True)))
        stmt = stmt.where(or_(func.lower(ActivityEvent.subject).contains(term, autoescape=True),
                              ActivityEvent.user_id.in_(people)))
    if days:
        stmt = stmt.where(ActivityEvent.created_at >= _now() - timedelta(days=days))
    return stmt.order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())


def _images(db: Session, codes) -> dict[str, dict]:
    from .services import image_out

    codes = set(codes)
    if not codes:
        return {}
    out = {}
    for im in db.scalars(select(Image).where(Image.code.in_(codes))).unique():
        full = image_out(im)
        out[im.code] = {k: full[k] for k in ("code", "title", "thumb_url", "color")}
    return out


def events_out(db: Session, rows: list[ActivityEvent]) -> list[dict]:
    images = _images(db, (e.subject for e in rows if e.kind in IMAGE_KINDS))
    slugs = {e.subject for e in rows if e.kind in PLAN_KINDS}
    plans = dict(db.execute(select(Plan.slug, Plan.name).where(Plan.slug.in_(slugs))).all()) if slugs else {}
    return [{
        "id": e.id, "kind": e.kind, "subject": e.subject, "value": e.value, "detail": e.detail, "visit": e.visit_id,
        "created_at": _aware(e.created_at),
        "customer": {"id": e.user.id, "email": e.user.email, "name": e.user.name} if e.user else None,
        "image": images.get(e.subject) if e.kind in IMAGE_KINDS else None,
        "plan": plans.get(e.subject) if e.kind in PLAN_KINDS else None,
    } for e in rows]


def _top(db: Session, kind: str, *where, limit: int = 10, by_words: bool = False) -> list[tuple[str, int]]:
    key = func.lower(ActivityEvent.subject) if by_words else ActivityEvent.subject
    n = func.count()
    return [(s, c) for s, c in db.execute(
        select(key, n).where(ActivityEvent.kind == kind, ActivityEvent.subject != "", *where)
        .group_by(key).order_by(n.desc(), key).limit(limit))]


def _counts(db: Session, *where) -> dict[str, int]:
    return dict(db.execute(select(ActivityEvent.kind, func.count()).where(*where).group_by(ActivityEvent.kind)).all())


def _top_images(db: Session, *where, limit: int = 10) -> list[dict]:
    top = _top(db, "image_view", *where, limit=limit)
    images = _images(db, (c for c, _ in top))
    return [{"code": c, "count": n, "image": images.get(c)} for c, n in top]


def customer_summary(db: Session, user_id: int) -> dict:
    mine = ActivityEvent.user_id == user_id
    first, last, visits = db.execute(select(
        func.min(ActivityEvent.created_at), func.max(ActivityEvent.created_at),
        func.count(func.distinct(case((ActivityEvent.visit_id != "", ActivityEvent.visit_id)))),
    ).where(mine)).one()
    return {
        "first_seen": _aware(first), "last_seen": _aware(last), "visits": visits, "counts": _counts(db, mine),
        "top_searches": [{"q": s, "count": n} for s, n in _top(db, "search", mine, limit=8, by_words=True)],
        "top_images": _top_images(db, mine, limit=8),
    }


OPENED = ("image_view", "similar", "save", "preview_download", "cart_add", "studio", "licence", "download")


def _unopened(db: Session, recent, limit: int = 10) -> list[dict]:
    """Searches that showed images but after which the visitor opened none, before searching again."""
    rows = db.execute(select(ActivityEvent.visit_id, ActivityEvent.kind, func.lower(ActivityEvent.subject), ActivityEvent.value)
                      .where(recent, ActivityEvent.visit_id != "", ActivityEvent.kind.in_(("search", *OPENED)))
                      .order_by(ActivityEvent.id.desc()).limit(50_000)).all()
    opened, tally = set(), {}
    for visit, kind, q, found in rows:  # newest first: what was opened is seen before the search that led to it
        if kind != "search":
            opened.add(visit)
            continue
        if found and visit not in opened:
            tally[q] = tally.get(q, 0) + 1
        opened.discard(visit)
    return [{"q": q, "count": n} for q, n in sorted(tally.items(), key=lambda x: (-x[1], x[0]))[:limit]]


def insights(db: Session, days: int) -> dict:
    recent = ActivityEvent.created_at >= _now() - timedelta(days=days)
    visits, customers = db.execute(select(
        func.count(func.distinct(case((ActivityEvent.visit_id != "", ActivityEvent.visit_id)))),
        func.count(func.distinct(ActivityEvent.user_id)),
    ).where(recent)).one()
    chosen: dict[str, dict] = {}
    for kind, field in (("plan_choose", "chosen"), ("plan_request", "requested")):
        for slug, n in _top(db, kind, recent, limit=50):
            chosen.setdefault(slug, {"slug": slug, "chosen": 0, "requested": 0})[field] = n
    names = dict(db.execute(select(Plan.slug, Plan.name)).all())
    return {
        "days": days, "visits": visits, "active_customers": customers, "counts": _counts(db, recent),
        "top_searches": [{"q": s, "count": n} for s, n in _top(db, "search", recent, by_words=True)],
        "empty_searches": [{"q": s, "count": n}
                           for s, n in _top(db, "search", recent, ActivityEvent.value == 0, by_words=True)],
        "unopened_searches": _unopened(db, recent),
        "top_images": _top_images(db, recent),
        "plans": sorted(({**p, "name": names.get(p["slug"], p["slug"])} for p in chosen.values()),
                        key=lambda p: (-p["requested"], -p["chosen"], p["name"])),
        "retention_days": ACTIVITY_DAYS,
    }
