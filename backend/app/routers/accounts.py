"""Customer accounts: sign-up and sign-in (email + password, Google), plans, the account page,
plan requests, and licensed downloads."""
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import activity, billing, imaging, services
from ..auth import (
    STAFF_ROLES, check_password, client_ip, current_user, end_all_sessions, end_session, hash_password,
    login_ip_throttle, login_throttle, optional_user, password_problem, signup_throttle, start_session, verify_google, _DUMMY_HASH,
)
from ..config import GOOGLE_CLIENT_ID, PAYMENT_INSTRUCTIONS
from ..db import get_db
from ..models import Image, Licence, Plan, PlanRequest, User
from ..storage import get_storage

router = APIRouter(prefix="/api", tags=["accounts"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    return email


def user_out(u: User) -> dict:
    return {
        "id": u.id, "email": u.email, "name": u.name, "role": u.role, "staff": u.role in STAFF_ROLES,
        "has_password": bool(u.password_hash), "google": bool(u.google_sub),
    }


def _device(request: Request) -> str:
    return activity.device(request.headers.get("user-agent", ""))


# --- sign-in -------------------------------------------------------------------------------

class SignUp(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    name: str = Field(default="", max_length=120)


class SignIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class GoogleIn(BaseModel):
    credential: str = Field(max_length=4096)


class PasswordChange(BaseModel):
    current: str = Field(default="", max_length=200)
    new: str = Field(max_length=200)


@router.get("/auth/config")
def auth_config():
    return {"google_client_id": GOOGLE_CLIENT_ID, "payment_instructions": PAYMENT_INSTRUCTIONS}


@router.get("/auth/me")
def me(response: Response, user: User | None = Depends(optional_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return {"user": user_out(user) if user else None}


@router.post("/auth/signup", status_code=201)
def signup(body: SignUp, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if signup_throttle.blocked(f"ip:{ip}"):
        raise HTTPException(status_code=429, detail="Too many new accounts from here. Try again later.")
    email = clean_email(body.email)
    if problem := password_problem(body.password):
        raise HTTPException(status_code=422, detail=problem)
    services.write_lock(db)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists. Sign in instead.")
    user = User(email=email, name=body.name.strip()[:120], password_hash=hash_password(body.password), role="customer")
    db.add(user)
    db.flush()
    signup_throttle.fail(f"ip:{ip}")  # counts sign-ups, not failures
    start_session(db, user, request, response)
    activity.record(db, user, "signup", detail=_device(request))
    return {"user": user_out(user)}


@router.post("/auth/login")
def login(body: SignIn, request: Request, response: Response, db: Session = Depends(get_db)):
    email = (body.email or "").strip().lower()
    ip = client_ip(request)
    if login_throttle.blocked(f"email:{email}") or login_ip_throttle.blocked(ip):
        raise HTTPException(status_code=429, detail="Too many attempts. Wait 15 minutes and try again.")
    user = db.scalars(select(User).where(User.email == email)).first()
    # Same work whether or not the account exists, so timing doesn't reveal which emails have accounts.
    ok = check_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        login_throttle.fail(f"email:{email}")
        login_ip_throttle.fail(ip)
        if user and not user.password_hash and user.google_sub:
            raise HTTPException(status_code=401, detail="This account uses Google sign-in. Continue with Google.")
        raise HTTPException(status_code=401, detail="Email or password is not right")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="This account is disabled. Contact us for help.")
    login_throttle.clear(f"email:{email}")
    start_session(db, user, request, response)
    activity.record(db, user, "login", detail=_device(request))
    return {"user": user_out(user)}


@router.post("/auth/google")
def google(body: GoogleIn, request: Request, response: Response, db: Session = Depends(get_db)):
    claims = verify_google(body.credential)
    sub, email = claims["sub"], claims["email"].strip().lower()
    services.write_lock(db)
    kind = "login"
    user = db.scalars(select(User).where(User.google_sub == sub)).first()
    if user is None:
        user = db.scalars(select(User).where(User.email == email)).first()
        if user is not None:
            user.google_sub = sub  # Google has verified this email: link it to the existing account
        else:
            user = User(email=email, name=(claims.get("name") or "")[:120], google_sub=sub, role="customer")
            db.add(user)
            db.flush()
            kind = "signup"
    if user.status != "active":
        raise HTTPException(status_code=403, detail="This account is disabled. Contact us for help.")
    start_session(db, user, request, response)
    activity.record(db, user, kind, detail=f"{_device(request)}, Google")
    return {"user": user_out(user)}


@router.post("/auth/logout")
def logout(request: Request, response: Response, user: User | None = Depends(optional_user), db: Session = Depends(get_db)):
    if user is not None:
        activity.record(db, user, "logout", detail=_device(request))
    end_session(db, request, response)
    return {"ok": True}


@router.post("/auth/password")
def change_password(body: PasswordChange, request: Request, response: Response,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.password_hash and not check_password(body.current, user.password_hash):
        raise HTTPException(status_code=401, detail="Your current password is not right")
    if problem := password_problem(body.new):
        raise HTTPException(status_code=422, detail=problem)
    user.password_hash = hash_password(body.new)
    end_all_sessions(db, user.id)  # sign out everywhere else
    start_session(db, user, request, response)
    activity.record(db, user, "password_change")
    return {"ok": True}


# --- plans and the account ---------------------------------------------------------------------

@router.get("/plans")
def plans(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "public, max-age=60"
    rows = db.scalars(select(Plan).where(Plan.active.is_(True)).order_by(Plan.sort_order, Plan.id)).all()
    cheapest = db.scalar(select(func.min(Image.price_inr)).where(Image.status == "published"))
    return {"plans": [billing.plan_out(p) for p in rows], "single_from_inr": cheapest}


@router.get("/account")
def account(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return {"user": user_out(user), **billing.account_summary(db, user), "payment_instructions": PAYMENT_INSTRUCTIONS}


class RequestIn(BaseModel):
    plan: str = Field(max_length=60, description="Plan slug")
    message: str = Field(default="", max_length=500)


@router.post("/account/requests", status_code=201)
def request_plan(body: RequestIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Team accounts can't take a plan. Use a customer account.")
    plan = db.scalars(select(Plan).where(Plan.slug == body.plan, Plan.active.is_(True))).first()
    if plan is None:
        raise HTTPException(status_code=404, detail="That plan is not available")
    services.write_lock(db)
    existing = db.scalars(select(PlanRequest).where(PlanRequest.user_id == user.id, PlanRequest.plan_id == plan.id,
                                                    PlanRequest.status == "pending")).first()
    if existing is None:
        db.add(PlanRequest(user_id=user.id, plan_id=plan.id, message=body.message.strip()))
        activity.record(db, user, "plan_request", plan.slug, detail=body.message.strip())
    elif body.message.strip():
        existing.message = body.message.strip()
    db.flush()
    return billing.account_summary(db, user)


@router.delete("/account/requests/{request_id}")
def withdraw_request(request_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    services.write_lock(db)
    req = db.scalars(select(PlanRequest).where(PlanRequest.id == request_id, PlanRequest.user_id == user.id,
                                               PlanRequest.status == "pending")).first()
    if req is not None:
        req.status = "withdrawn"
        activity.record(db, user, "plan_withdraw", req.plan.slug)
        db.flush()
    return billing.account_summary(db, user)


# --- licences ----------------------------------------------------------------------------------------

def licence_out(lic: Licence) -> dict:
    return {
        "id": lic.id, "licence": lic.licence, "created_at": billing.aware(lic.created_at), "downloads": lic.downloads,
        "image": services.image_out(lic.image),
    }


@router.get("/account/licences")
def my_licences(response: Response, page: int = Query(default=1, ge=1, le=1000), page_size: int = Query(default=24, ge=1, le=100),
                codes: str | None = Query(default=None, description="Only these image codes (to mark licensed tiles)"),
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    stmt = select(Licence).where(Licence.user_id == user.id)
    if codes is not None:
        wanted = [c.strip() for c in codes.split(",") if c.strip()][:200]
        stmt = stmt.join(Image, Image.id == Licence.image_id).where(Image.code.in_(wanted))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Licence.created_at.desc(), Licence.id.desc())
                      .limit(page_size).offset((page - 1) * page_size)).unique().all()
    return {"items": [licence_out(x) for x in rows], "total": total, "page": page, "has_more": page * page_size < total}


class LicenceIn(BaseModel):
    code: str = Field(max_length=24)


@router.post("/account/licences")
def license_image(body: LicenceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    image = db.scalars(services.published().where(Image.code == body.code)).first()
    if image is None:
        raise HTTPException(status_code=404, detail="Image not found")
    licence, spent = billing.license_image(db, user, image)
    if spent:
        activity.record(db, user, "licence", image.code)
    return {"licence": licence_out(licence), "spent": spent, "credits": billing.credits_left(db, user.id)}


@router.get("/account/licences/{code}/download")
def download_licensed(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The full-resolution original of an image this customer has licensed."""
    image = db.scalars(select(Image).where(Image.code == code)).first()
    licence = billing.find_licence(db, user.id, image.id) if image else None
    if licence is None:
        raise HTTPException(status_code=403, detail="License this image first")
    now = billing.now_utc()
    db.execute(update(Licence).where(Licence.id == licence.id).values(downloads=Licence.downloads + 1, last_download_at=now))
    db.execute(update(Image).where(Image.id == image.id).values(downloads=Image.downloads + 1))
    filename = f"AIStockBazar-{image.code}{image.original_ext}"
    target = get_storage().private_download(imaging.original_key(image.asset_key, image.original_ext), filename)
    if isinstance(target, Path):
        if not target.is_file():
            raise HTTPException(status_code=404, detail="The image file is missing. Contact us and we'll send it.")
        activity.record(db, user, "download", image.code)
        return FileResponse(target, filename=filename, headers={"Cache-Control": "private, no-store"})
    activity.record(db, user, "download", image.code)
    return RedirectResponse(target, status_code=302)
