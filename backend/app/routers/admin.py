"""Admin: staff sign-in, plans, customers and their subscriptions, plan requests, payments,
licences, the team, and the activity log. Plans, customers and the team need an owner."""
import secrets
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import activity, billing, describe, imaging, services
from ..auth import (
    STAFF_ROLES, Staff, audit, end_all_sessions, has_owner, hash_password, optional_staff, password_problem,
    require_admin, require_owner, start_session, _token_ok,
)
from ..config import ADMIN_TOKEN, MAX_UPLOAD_BYTES
from ..db import get_db
from ..models import (
    AuditEvent, AuthSession, Category, CreditGrant, Image, Licence, Payment, Plan, PlanRequest, Subscription, User,
)
from .accounts import clean_email, licence_out, user_out

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _page(stmt, db: Session, page: int, page_size: int):
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.scalars(stmt.limit(page_size).offset((page - 1) * page_size)).unique().all()
    return rows, total


def temp_password() -> str:
    return secrets.token_urlsafe(9)  # 12 characters, shown once to the admin


# --- session and first-time setup ------------------------------------------------------------

@router.get("/session")
def admin_session(response: Response, staff: Staff | None = Depends(optional_staff), db: Session = Depends(get_db)):
    """Who is signed in to admin, what they may do, and the upload limits."""
    response.headers["Cache-Control"] = "private, no-store"
    needs_setup = not has_owner(db)
    if staff is None:
        return {"ok": False, "needs_setup": needs_setup, "setup_needs_token": bool(ADMIN_TOKEN)}
    return {
        "ok": True, "needs_setup": needs_setup, "setup_needs_token": bool(ADMIN_TOKEN),
        "user": user_out(staff.user) if staff.user else None, "role": staff.role,
        "protected": ADMIN_TOKEN is not None or not needs_setup,
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
        "kinds": list(services.KINDS), "moods": list(services.MOODS),
        "types": ["image/jpeg", "image/png", "image/webp"],
        "ai": describe.available(),
        "pending_requests": db.scalar(select(func.count()).select_from(PlanRequest).where(PlanRequest.status == "pending")),
    }


# A plain `def`: it waits several seconds for Claude in a worker thread, not on the event loop.
@router.post("/describe", response_model=describe.Suggestion)
def describe_image(
    file: UploadFile = File(..., description="The image, or a small copy of it"),
    note: str = Form(default="", max_length=500, description="What the uploader knows, e.g. the place or event"),
    sha256: str = Form(default="", max_length=64, description="Of the original file: skips images already on the site"),
    staff: Staff = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Suggest title, tags, category and the rest for one image. Saves nothing. 503 means no image will work."""
    if sha256 and (code := db.scalar(select(Image.code).where(Image.sha256 == sha256.lower()))):
        raise HTTPException(status_code=409, detail=f"Already on the site as {code}")
    categories = [(c.slug, c.name) for c in db.scalars(select(Category).order_by(Category.sort_order, Category.id))]
    db.commit()  # hand the database connection back while Claude reads the picture
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"Image is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    try:
        with services.processing_slot():
            small = imaging.small_jpeg(data)
        return describe.suggest(small, categories, note)
    except (imaging.InvalidImage, describe.Unreadable) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except describe.Busy as e:
        raise HTTPException(status_code=429, detail=str(e)) from e
    except describe.NotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


class SetupIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    name: str = Field(default="", max_length=120)
    token: str = Field(default="", max_length=200, description="The server's ADMIN_TOKEN")


@router.post("/setup", status_code=201)
def setup(body: SetupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Create the first owner account. Needs ADMIN_TOKEN when the server has one."""
    services.write_lock(db)
    if has_owner(db):
        raise HTTPException(status_code=409, detail="Admin is already set up. Sign in instead.")
    if ADMIN_TOKEN and not _token_ok(body.token.strip()):
        raise HTTPException(status_code=401, detail="That setup token is not right")
    email = clean_email(body.email)
    if problem := password_problem(body.password):
        raise HTTPException(status_code=422, detail=problem)
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None:
        user = User(email=email, name=body.name.strip(), role="owner", password_hash=hash_password(body.password))
        db.add(user)
    else:
        user.role, user.status, user.password_hash = "owner", "active", hash_password(body.password)
    db.flush()
    audit(db, Staff(user, "owner"), "admin.setup", email, "first owner")
    start_session(db, user, request, response)
    return {"user": user_out(user)}


# --- overview --------------------------------------------------------------------------------------

@router.get("/stats")
def stats(staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    now = billing.now_utc()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    count = lambda stmt: db.scalar(select(func.count()).select_from(stmt.subquery())) or 0  # noqa: E731
    return {
        "customers": count(select(User.id).where(User.role == "customer")),
        "new_customers_30d": count(select(User.id).where(User.role == "customer", User.created_at >= now - timedelta(days=30))),
        "active_subscriptions": count(select(Subscription.id).where(Subscription.status == "active", Subscription.paid_until > now)),
        "pending_requests": count(select(PlanRequest.id).where(PlanRequest.status == "pending")),
        "revenue_month_inr": db.scalar(select(func.coalesce(func.sum(Payment.amount_inr), 0)).where(Payment.created_at >= month_start)) or 0,
        "revenue_total_inr": db.scalar(select(func.coalesce(func.sum(Payment.amount_inr), 0))) or 0,
        "licences_month": count(select(Licence.id).where(Licence.created_at >= month_start)),
        "licences_total": count(select(Licence.id)),
        "images": count(select(Image.id).where(Image.status == "published")),
    }


# --- plans --------------------------------------------------------------------------------------------

class PlanIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str | None = Field(default=None, max_length=60)
    kind: Literal["subscription", "pack"]
    price_inr: int = Field(ge=0, le=10_000_000)
    credits: int = Field(ge=1, le=100_000)
    interval_months: Literal[1, 3, 6, 12] = 1
    rollover_months: int = Field(default=1, ge=0, le=12)
    validity_days: int = Field(default=365, ge=1, le=3650)
    description: str = Field(default="", max_length=500)
    active: bool = True
    featured: bool = False
    sort_order: int = Field(default=0, ge=0, le=1000)


class PlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    price_inr: int | None = Field(default=None, ge=0, le=10_000_000)
    credits: int | None = Field(default=None, ge=1, le=100_000)
    interval_months: Literal[1, 3, 6, 12] | None = None
    rollover_months: int | None = Field(default=None, ge=0, le=12)
    validity_days: int | None = Field(default=None, ge=1, le=3650)
    description: str | None = Field(default=None, max_length=500)
    active: bool | None = None
    featured: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)


def _plan_admin_out(db: Session, p: Plan) -> dict:
    now = billing.now_utc()
    return {
        **billing.plan_out(p),
        "subscribers": db.scalar(select(func.count()).select_from(Subscription).where(
            Subscription.plan_id == p.id, Subscription.status == "active", Subscription.paid_until > now)) or 0,
    }


@router.get("/plans")
def list_plans(staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    return [_plan_admin_out(db, p) for p in db.scalars(select(Plan).order_by(Plan.sort_order, Plan.id))]


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    from .catalog import slugify

    slug = slugify(body.slug or body.name)
    services.write_lock(db)
    if not slug or db.scalar(select(Plan.id).where(Plan.slug == slug)):
        raise HTTPException(status_code=409, detail="A plan with that name or slug exists")
    plan = Plan(**body.model_dump(exclude={"slug"}), slug=slug)
    db.add(plan)
    db.flush()
    audit(db, staff, "plan.create", plan.name, f"{plan.kind}, {billing.fmt_inr(plan.price_inr)}, {plan.credits} credits")
    return _plan_admin_out(db, plan)


@router.patch("/plans/{plan_id}")
def update_plan(plan_id: int, body: PlanUpdate, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(plan, k, v)
    db.flush()
    audit(db, staff, "plan.update", plan.name, ", ".join(f"{k}={v}" for k, v in changes.items()))
    return _plan_admin_out(db, plan)


# --- customers ------------------------------------------------------------------------------------------

def _customer_row(db: Session, u: User, seen=None) -> dict:
    sub = billing.refresh(db, billing.active_subscription(db, u.id))
    return {
        **user_out(u), "status": u.status, "created_at": billing.aware(u.created_at),
        "last_login_at": billing.aware(u.last_login_at), "last_seen": seen,
        "subscription": billing.subscription_out(sub if sub and sub.status == "active" else None),
        "credits": billing.credits_left(db, u.id),
    }


@router.get("/customers")
def list_customers(q: str | None = Query(default=None, max_length=120),
                   show: Literal["all", "subscribed", "pending", "none"] = "all",
                   page: int = Query(default=1, ge=1, le=1000), page_size: int = Query(default=25, ge=1, le=100),
                   staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    stmt = select(User).where(User.role == "customer")
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(User.name).like(like)))
    active_ids = select(Subscription.user_id).where(Subscription.status == "active", Subscription.paid_until > billing.now_utc())
    if show == "subscribed":
        stmt = stmt.where(User.id.in_(active_ids))
    elif show == "none":
        stmt = stmt.where(User.id.not_in(active_ids))
    elif show == "pending":
        stmt = stmt.where(User.id.in_(select(PlanRequest.user_id).where(PlanRequest.status == "pending")))
    rows, total = _page(stmt.order_by(User.created_at.desc(), User.id.desc()), db, page, page_size)
    seen = activity.last_seen(db, [u.id for u in rows])
    return {"items": [_customer_row(db, u, seen.get(u.id)) for u in rows], "total": total, "page": page, "has_more": page * page_size < total}


def _customer(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None or user.role != "customer":
        raise HTTPException(status_code=404, detail="Customer not found")
    return user


@router.get("/customers/{user_id}")
def customer_detail(user_id: int, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    summary = billing.account_summary(db, user)
    subs = db.scalars(select(Subscription).where(Subscription.user_id == user.id).order_by(Subscription.id.desc())).unique().all()
    grants = db.scalars(select(CreditGrant).where(CreditGrant.user_id == user.id).order_by(CreditGrant.id.desc()).limit(50)).unique().all()
    payments = db.scalars(select(Payment).where(Payment.user_id == user.id).order_by(Payment.id.desc()).limit(50)).unique().all()
    licences = db.scalars(select(Licence).where(Licence.user_id == user.id).order_by(Licence.id.desc()).limit(24)).unique().all()
    sessions = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at > billing.now_utc())
                          .order_by(AuthSession.id.desc())).unique().all()
    return {
        "customer": {**user_out(user), "status": user.status, "notes": user.notes,
                     "created_at": billing.aware(user.created_at), "last_login_at": billing.aware(user.last_login_at)},
        **summary,
        "history": [billing.subscription_out(s) for s in subs],
        "all_grants": [billing.grant_out(g) for g in grants],
        "payments": [_payment_out(p) for p in payments],
        "recent_licences": [licence_out(x) for x in licences],
        "sessions": [{"id": s.id, "device": activity.device(s.user_agent), "signed_in_at": billing.aware(s.created_at),
                      "expires_at": billing.aware(s.expires_at)} for s in sessions],
    }


class CustomerIn(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(default="", max_length=120)


@router.post("/customers", status_code=201)
def create_customer(body: CustomerIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    """Add a customer who pays offline. Returns a one-time password to give them."""
    email = clean_email(body.email)
    services.write_lock(db)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    password = temp_password()
    user = User(email=email, name=body.name.strip(), role="customer", password_hash=hash_password(password))
    db.add(user)
    db.flush()
    audit(db, staff, "customer.create", email)
    return {"customer": user_out(user), "temporary_password": password}


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)
    status: Literal["active", "disabled"] | None = None


@router.patch("/customers/{user_id}")
def update_customer(user_id: int, body: CustomerUpdate, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(user, k, v.strip() if isinstance(v, str) else v)
    if changes.get("status") == "disabled":
        end_all_sessions(db, user.id)
    audit(db, staff, "customer.update", user.email, ", ".join(k if k == "notes" else f"{k}={v}" for k, v in changes.items()))
    return customer_detail(user_id, staff, db)


@router.post("/customers/{user_id}/password-reset")
def reset_customer_password(user_id: int, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    password = temp_password()
    user.password_hash = hash_password(password)
    end_all_sessions(db, user.id)
    audit(db, staff, "customer.password_reset", user.email)
    return {"temporary_password": password}


@router.post("/customers/{user_id}/sign-out")
def sign_out_customer(user_id: int, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    """End every session this customer has, on all devices."""
    user = _customer(db, user_id)
    end_all_sessions(db, user.id)
    audit(db, staff, "customer.sign_out", user.email)
    return customer_detail(user_id, staff, db)


class PaymentFields(BaseModel):
    amount_inr: int | None = Field(default=None, ge=0, le=100_000_000, description="Leave out for the plan price")
    method: Literal["upi", "bank", "invoice", "cash", "card", "other", "free"] = "upi"
    reference: str = Field(default="", max_length=120, description="UTR, invoice number or similar")
    note: str = Field(default="", max_length=300)

    def payment(self) -> billing.PaymentIn:
        amount = 0 if self.method == "free" else self.amount_inr
        return billing.PaymentIn(amount_inr=amount, method=self.method, reference=self.reference, note=self.note)


class ActivateIn(PaymentFields):
    plan_id: int
    periods: int = Field(default=1, ge=1, le=billing.MAX_PERIODS, description="Months/years for a subscription, or number of packs")


@router.post("/customers/{user_id}/activate")
def activate(user_id: int, body: ActivateIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    plan = db.get(Plan, body.plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    billing.activate(db, user, plan, body.periods, body.payment(), staff)
    return customer_detail(user_id, staff, db)


class ExtendIn(PaymentFields):
    periods: int = Field(default=1, ge=1, le=billing.MAX_PERIODS)


def _active_sub(db: Session, user: User) -> Subscription:
    sub = billing.refresh(db, billing.active_subscription(db, user.id))
    if sub is None or sub.status != "active":
        raise HTTPException(status_code=409, detail="This customer has no active subscription")
    return sub


@router.post("/customers/{user_id}/subscription/extend")
def extend(user_id: int, body: ExtendIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    billing.extend(db, _active_sub(db, user), body.periods, body.payment(), staff)
    return customer_detail(user_id, staff, db)


class CancelIn(BaseModel):
    when: Literal["period_end", "now"] = "period_end"
    reason: str = Field(default="", max_length=300)


@router.post("/customers/{user_id}/subscription/cancel")
def cancel(user_id: int, body: CancelIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    billing.cancel(db, _active_sub(db, user), body.when == "period_end", staff, body.reason)
    return customer_detail(user_id, staff, db)


class CreditsIn(BaseModel):
    delta: int = Field(ge=-10000, le=10000)
    note: str = Field(default="", max_length=200)
    days: int = Field(default=365, ge=1, le=3650, description="How long added credits last")


@router.post("/customers/{user_id}/credits")
def credits(user_id: int, body: CreditsIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = _customer(db, user_id)
    billing.adjust_credits(db, user, body.delta, body.note.strip(), body.days, staff)
    return customer_detail(user_id, staff, db)


# --- requests, payments, licences ------------------------------------------------------------------

@router.get("/requests")
def list_requests(status: Literal["pending", "done", "declined", "withdrawn", "all"] = "pending",
                  page: int = Query(default=1, ge=1, le=1000), page_size: int = Query(default=25, ge=1, le=100),
                  staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    stmt = select(PlanRequest)
    if status != "all":
        stmt = stmt.where(PlanRequest.status == status)
    rows, total = _page(stmt.order_by(PlanRequest.created_at.desc(), PlanRequest.id.desc()), db, page, page_size)
    return {"items": [{
        "id": r.id, "status": r.status, "message": r.message, "created_at": billing.aware(r.created_at),
        "handled_at": billing.aware(r.handled_at), "plan": billing.plan_out(r.plan), "customer": user_out(r.user),
    } for r in rows], "total": total, "page": page, "has_more": page * page_size < total}


@router.post("/requests/{request_id}/decline")
def decline_request(request_id: int, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    services.write_lock(db)
    req = db.get(PlanRequest, request_id)
    if req is None or req.status != "pending":
        raise HTTPException(status_code=404, detail="No pending request with that id")
    req.status, req.handled_at, req.handled_by_id = "declined", billing.now_utc(), staff.id
    audit(db, staff, "request.decline", req.user.email, req.plan.name)
    return {"ok": True}


def _payment_out(p: Payment) -> dict:
    return {"id": p.id, "amount_inr": p.amount_inr, "method": p.method, "reference": p.reference, "note": p.note,
            "plan": p.plan.name if p.plan else None, "created_at": billing.aware(p.created_at), "user_id": p.user_id}


@router.get("/payments")
def list_payments(page: int = Query(default=1, ge=1, le=1000), page_size: int = Query(default=50, ge=1, le=200),
                  staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    rows, total = _page(select(Payment).order_by(Payment.created_at.desc(), Payment.id.desc()), db, page, page_size)
    emails = dict(db.execute(select(User.id, User.email).where(User.id.in_({p.user_id for p in rows}))).all()) if rows else {}
    return {"items": [{**_payment_out(p), "email": emails.get(p.user_id)} for p in rows], "total": total, "page": page,
            "has_more": page * page_size < total}


@router.get("/licences")
def list_licences(q: str | None = Query(default=None, max_length=120),
                  page: int = Query(default=1, ge=1, le=1000), page_size: int = Query(default=50, ge=1, le=200),
                  staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    stmt = select(Licence).join(User, User.id == Licence.user_id).join(Image, Image.id == Licence.image_id)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(Image.code).like(like), func.lower(Image.title).like(like)))
    rows, total = _page(stmt.order_by(Licence.created_at.desc(), Licence.id.desc()), db, page, page_size)
    return {"items": [{
        "id": x.id, "licence": x.licence, "created_at": billing.aware(x.created_at), "downloads": x.downloads,
        "customer": {"id": x.user.id, "email": x.user.email, "name": x.user.name},
        "image": {"code": x.image.code, "title": x.image.title, "thumb_url": services.image_out(x.image)["thumb_url"]},
    } for x in rows], "total": total, "page": page, "has_more": page * page_size < total}


# --- team -------------------------------------------------------------------------------------------------

@router.get("/team")
def team(staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).where(User.role.in_(STAFF_ROLES)).order_by(User.role.desc(), User.email)).all()
    return [{**user_out(u), "status": u.status, "last_login_at": billing.aware(u.last_login_at), "you": u.id == staff.id}
            for u in rows]


class StaffIn(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(default="", max_length=120)
    role: Literal["contributor", "owner"] = "contributor"


@router.post("/team", status_code=201)
def add_staff(body: StaffIn, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    """Add a staff member. Returns a one-time password to give them."""
    email = clean_email(body.email)
    services.write_lock(db)
    user = db.scalars(select(User).where(User.email == email)).first()
    password = temp_password()
    if user is None:
        user = User(email=email, name=body.name.strip(), role=body.role, password_hash=hash_password(password))
        db.add(user)
    elif user.role in STAFF_ROLES:
        raise HTTPException(status_code=409, detail="This person is already on the team")
    else:
        raise HTTPException(status_code=409, detail=(
            "This email belongs to a customer account. Use a different email for the staff login."))
    db.flush()
    audit(db, staff, "team.add", email, body.role)
    return {"member": user_out(user), "temporary_password": password}


class StaffUpdate(BaseModel):
    role: Literal["contributor", "owner"] | None = None
    status: Literal["active", "disabled"] | None = None


@router.patch("/team/{user_id}")
def update_staff(user_id: int, body: StaffUpdate, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None or user.role not in STAFF_ROLES:
        raise HTTPException(status_code=404, detail="Team member not found")
    services.write_lock(db)
    losing_owner = user.role == "owner" and (body.role == "contributor" or body.status == "disabled")
    if losing_owner:
        owners = db.scalar(select(func.count()).select_from(User).where(User.role == "owner", User.status == "active")) or 0
        if owners <= 1:
            raise HTTPException(status_code=409, detail="Keep at least one active owner")
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(user, k, v)
    if changes.get("status") == "disabled" or "role" in changes:
        end_all_sessions(db, user.id)  # sign in again with the new rights
    audit(db, staff, "team.update", user.email, ", ".join(f"{k}={v}" for k, v in changes.items()))
    return team(staff, db)


@router.post("/team/{user_id}/password-reset")
def reset_staff_password(user_id: int, staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None or user.role not in STAFF_ROLES:
        raise HTTPException(status_code=404, detail="Team member not found")
    password = temp_password()
    user.password_hash = hash_password(password)
    end_all_sessions(db, user.id)
    audit(db, staff, "team.password_reset", user.email)
    return {"temporary_password": password}


# --- activity -----------------------------------------------------------------------------------------------

@router.get("/activity")
def staff_log(page: int = Query(default=1, ge=1, le=1000), page_size: int = Query(default=50, ge=1, le=200),
             staff: Staff = Depends(require_owner), db: Session = Depends(get_db)):
    rows, total = _page(select(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()), db, page, page_size)
    return {"items": [{"id": e.id, "actor": e.actor_label, "action": e.action, "target": e.target, "detail": e.detail,
                       "created_at": billing.aware(e.created_at)} for e in rows],
            "total": total, "page": page, "has_more": page * page_size < total}
