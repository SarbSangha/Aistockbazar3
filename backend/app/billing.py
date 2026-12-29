"""Plans, subscriptions, download credits and licences.

Model:
- A subscription is paid up to `paid_until`. Each period (1 or 12 months) issues the plan's
  credits as a CreditGrant that expires `rollover_months` after the period ends.
- An image pack issues one CreditGrant valid for `validity_days`.
- Licensing an image spends one credit from the grant that expires soonest; downloading a
  licensed image again is free.
- Periods advance lazily (`refresh`) whenever an account is read, so no scheduler is needed.
  A payment provider later only has to move `paid_until` forward (see `extend`).
"""
import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import Staff, audit
from .models import CreditGrant, Image, Licence, Payment, Plan, PlanRequest, Subscription, User
from .services import write_lock

MAX_PERIODS = 36


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def aware(dt: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; everything here is UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def add_months(dt: datetime, months: int) -> datetime:
    month0 = dt.month - 1 + months
    year, month = dt.year + month0 // 12, month0 % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def fmt_inr(n: int) -> str:
    return f"₹{n:,}"


# --- reading -------------------------------------------------------------------------------

def active_subscription(db: Session, user_id: int) -> Subscription | None:
    return db.scalars(
        select(Subscription).where(Subscription.user_id == user_id, Subscription.status == "active")
        .order_by(Subscription.id.desc())
    ).first()


def refresh(db: Session, sub: Subscription | None, now: datetime | None = None) -> Subscription | None:
    """Move an active subscription into its current period, issuing credits; expire it when unpaid."""
    if sub is None or sub.status != "active":
        return sub
    now = now or now_utc()
    if now < aware(sub.current_period_end):
        return sub
    write_lock(db)
    db.refresh(sub)  # another request may have just renewed it
    plan = sub.plan
    while sub.status == "active" and now >= aware(sub.current_period_end):
        start = aware(sub.current_period_end)
        if start >= aware(sub.paid_until):
            sub.status, sub.ended_at = "expired", start
            break
        end = add_months(start, plan.interval_months)
        sub.current_period_start, sub.current_period_end = start, end
        _period_grant(db, sub, plan, start, end)
    return sub


def _period_grant(db: Session, sub: Subscription, plan: Plan, start: datetime, end: datetime) -> None:
    db.add(CreditGrant(
        user_id=sub.user_id, source="subscription", plan_id=plan.id, subscription_id=sub.id,
        credits=plan.credits, starts_at=start, expires_at=add_months(end, plan.rollover_months),
        note=f"{plan.name}: {start:%d %b %Y} to {end:%d %b %Y}",
    ))


def live_grants(db: Session, user_id: int, now: datetime | None = None) -> list[CreditGrant]:
    now = now or now_utc()
    return list(db.scalars(
        select(CreditGrant).where(
            CreditGrant.user_id == user_id, CreditGrant.starts_at <= now, CreditGrant.expires_at > now,
            CreditGrant.used < CreditGrant.credits,
        ).order_by(CreditGrant.expires_at, CreditGrant.id)
    ).unique())


def credits_left(db: Session, user_id: int, now: datetime | None = None) -> int:
    now = now or now_utc()
    return int(db.scalar(
        select(func.coalesce(func.sum(CreditGrant.credits - CreditGrant.used), 0)).where(
            CreditGrant.user_id == user_id, CreditGrant.starts_at <= now, CreditGrant.expires_at > now,
        )
    ) or 0)


def plan_out(p: Plan) -> dict:
    return {
        "id": p.id, "slug": p.slug, "name": p.name, "kind": p.kind, "price_inr": p.price_inr, "credits": p.credits,
        "interval_months": p.interval_months, "rollover_months": p.rollover_months, "validity_days": p.validity_days,
        "description": p.description, "active": p.active, "featured": p.featured, "sort_order": p.sort_order,
    }


def subscription_out(s: Subscription | None) -> dict | None:
    if s is None:
        return None
    renews = aware(s.paid_until) > aware(s.current_period_end)
    return {
        "id": s.id, "plan": plan_out(s.plan), "status": s.status, "started_at": aware(s.started_at),
        "current_period_start": aware(s.current_period_start), "current_period_end": aware(s.current_period_end),
        "paid_until": aware(s.paid_until), "ended_at": aware(s.ended_at), "next_credits_at": aware(s.current_period_end) if renews else None,
        "provider": s.provider,
    }


def grant_out(g: CreditGrant) -> dict:
    return {
        "id": g.id, "source": g.source, "plan": g.plan.name if g.plan else None, "credits": g.credits, "used": g.used,
        "left": g.credits - g.used, "starts_at": aware(g.starts_at), "expires_at": aware(g.expires_at), "note": g.note,
    }


def account_summary(db: Session, user: User) -> dict:
    sub = refresh(db, active_subscription(db, user.id))
    now = now_utc()
    pending = db.scalars(select(PlanRequest).where(PlanRequest.user_id == user.id, PlanRequest.status == "pending")
                         .order_by(PlanRequest.id.desc())).unique().all()
    return {
        "subscription": subscription_out(sub if sub and sub.status == "active" else None),
        "credits": credits_left(db, user.id, now),
        "grants": [grant_out(g) for g in live_grants(db, user.id, now)],
        "requests": [{"id": r.id, "plan": plan_out(r.plan), "created_at": aware(r.created_at), "message": r.message}
                     for r in pending],
        "licences": db.scalar(select(func.count()).select_from(Licence).where(Licence.user_id == user.id)) or 0,
    }


# --- admin actions -----------------------------------------------------------------------------

@dataclass
class PaymentIn:
    amount_inr: int | None = None  # None: the plan's price for what was bought
    method: str = "manual"
    reference: str = ""
    note: str = ""


def _record_payment(db: Session, user: User, plan: Plan, amount: int, pay: PaymentIn, staff: Staff,
                    sub: Subscription | None = None) -> Payment | None:
    if amount <= 0:
        return None
    p = Payment(user_id=user.id, plan_id=plan.id, subscription_id=sub.id if sub else None, amount_inr=amount,
                method=pay.method or "manual", reference=pay.reference.strip()[:120], note=pay.note.strip()[:300],
                recorded_by_id=staff.id)
    db.add(p)
    return p


def _close_requests(db: Session, user: User, plan: Plan, staff: Staff) -> None:
    db.execute(update(PlanRequest).where(
        PlanRequest.user_id == user.id, PlanRequest.plan_id == plan.id, PlanRequest.status == "pending",
    ).values(status="done", handled_at=now_utc(), handled_by_id=staff.id))


def activate(db: Session, user: User, plan: Plan, periods: int, pay: PaymentIn, staff: Staff) -> dict:
    """Give a customer a plan they've paid for: a subscription for N periods, or a pack."""
    if not 1 <= periods <= MAX_PERIODS:
        raise HTTPException(status_code=422, detail=f"Choose 1 to {MAX_PERIODS} periods")
    write_lock(db)
    now = now_utc()
    if plan.kind == "pack":
        grants = []
        for _ in range(periods):  # "periods" means how many packs
            g = CreditGrant(user_id=user.id, source="pack", plan_id=plan.id, credits=plan.credits, starts_at=now,
                            expires_at=now + timedelta(days=plan.validity_days), note=plan.name)
            db.add(g)
            grants.append(g)
        amount = plan.price_inr * periods if pay.amount_inr is None else pay.amount_inr
        _record_payment(db, user, plan, amount, pay, staff)
        _close_requests(db, user, plan, staff)
        db.flush()
        audit(db, staff, "pack.grant", user.email, f"{periods} × {plan.name} ({plan.credits * periods} credits), {fmt_inr(amount)}")
        return {"kind": "pack", "credits": plan.credits * periods}

    current = refresh(db, active_subscription(db, user.id))
    if current is not None and current.status == "active":
        if current.plan_id != plan.id:
            raise HTTPException(status_code=409, detail=(
                f"{user.email} already has {current.plan.name}. Cancel it first, or extend it instead."))
        return extend(db, current, periods, pay, staff)

    end = add_months(now, plan.interval_months)
    sub = Subscription(user_id=user.id, plan=plan, status="active", started_at=now, current_period_start=now,
                       current_period_end=end, paid_until=add_months(now, plan.interval_months * periods),
                       provider="manual", created_by_id=staff.id)
    db.add(sub)
    db.flush()
    _period_grant(db, sub, plan, now, end)
    amount = plan.price_inr * periods if pay.amount_inr is None else pay.amount_inr
    _record_payment(db, user, plan, amount, pay, staff, sub)
    _close_requests(db, user, plan, staff)
    db.flush()
    audit(db, staff, "subscription.activate", user.email,
          f"{plan.name} for {periods} period(s), paid until {aware(sub.paid_until):%d %b %Y}, {fmt_inr(amount)}")
    return {"kind": "subscription", "subscription": subscription_out(sub)}


def extend(db: Session, sub: Subscription, periods: int, pay: PaymentIn, staff: Staff) -> dict:
    write_lock(db)
    db.refresh(sub)
    if sub.status != "active":
        raise HTTPException(status_code=409, detail="This subscription has ended. Activate a new one instead.")
    if not 1 <= periods <= MAX_PERIODS:
        raise HTTPException(status_code=422, detail=f"Choose 1 to {MAX_PERIODS} periods")
    plan = sub.plan
    sub.paid_until = add_months(aware(sub.paid_until), plan.interval_months * periods)
    user = db.get(User, sub.user_id)
    amount = plan.price_inr * periods if pay.amount_inr is None else pay.amount_inr
    _record_payment(db, user, plan, amount, pay, staff, sub)
    _close_requests(db, user, plan, staff)
    db.flush()
    audit(db, staff, "subscription.extend", user.email,
          f"+{periods} period(s), paid until {aware(sub.paid_until):%d %b %Y}, {fmt_inr(amount)}")
    return {"kind": "subscription", "subscription": subscription_out(sub)}


def cancel(db: Session, sub: Subscription, at_period_end: bool, staff: Staff, reason: str = "") -> dict:
    write_lock(db)
    db.refresh(sub)
    if sub.status != "active":
        raise HTTPException(status_code=409, detail="This subscription has already ended")
    user = db.get(User, sub.user_id)
    now = now_utc()
    if at_period_end:
        sub.paid_until = sub.current_period_end  # no further periods; credits already issued stay
        audit(db, staff, "subscription.cancel_at_period_end", user.email,
              f"ends {aware(sub.current_period_end):%d %b %Y}. {reason}".strip())
    else:
        sub.status, sub.ended_at, sub.paid_until = "cancelled", now, now
        db.execute(update(CreditGrant).where(CreditGrant.subscription_id == sub.id, CreditGrant.expires_at > now)
                   .values(expires_at=now))
        audit(db, staff, "subscription.cancel_now", user.email, f"credits from it removed. {reason}".strip())
    db.flush()
    return {"subscription": subscription_out(sub)}


def adjust_credits(db: Session, user: User, delta: int, note: str, days: int, staff: Staff) -> int:
    """Add a bonus/goodwill grant, or take credits away from the soonest-expiring grants."""
    if delta == 0 or abs(delta) > 10000:
        raise HTTPException(status_code=422, detail="Change credits by 1 to 10,000")
    write_lock(db)
    now = now_utc()
    if delta > 0:
        db.add(CreditGrant(user_id=user.id, source="adjustment", credits=delta, starts_at=now,
                           expires_at=now + timedelta(days=max(1, min(days, 3650))), note=note[:200] or "Added by admin"))
    else:
        left = -delta
        for g in live_grants(db, user.id, now):
            take = min(left, g.credits - g.used)
            g.credits -= take
            left -= take
            if not left:
                break
        if left:
            raise HTTPException(status_code=409, detail=f"The customer only has {-delta - left} credits to remove")
    db.flush()
    audit(db, staff, "credits.adjust", user.email, f"{delta:+d}. {note}".strip())
    return credits_left(db, user.id, now)


# --- licensing -----------------------------------------------------------------------------------

def find_licence(db: Session, user_id: int, image_id: int) -> Licence | None:
    return db.scalars(select(Licence).where(Licence.user_id == user_id, Licence.image_id == image_id)).first()


def license_image(db: Session, user: User, image: Image) -> tuple[Licence, bool]:
    """Licence an image for a customer, spending one credit unless they already have it. Returns (licence, spent)."""
    if (existing := find_licence(db, user.id, image.id)) is not None:
        return existing, False
    refresh(db, active_subscription(db, user.id))
    write_lock(db)
    now = now_utc()
    for grant in live_grants(db, user.id, now):
        # Conditional update: two downloads at once can never spend the same credit twice.
        spent = db.execute(update(CreditGrant).where(CreditGrant.id == grant.id, CreditGrant.used < CreditGrant.credits)
                           .values(used=CreditGrant.used + 1)).rowcount
        if not spent:
            continue
        licence = Licence(user_id=user.id, image_id=image.id, grant_id=grant.id, licence="standard", created_at=now)
        try:
            with db.begin_nested():
                db.add(licence)
                db.flush()
        except IntegrityError:  # licensed by a parallel request: give the credit back
            db.execute(update(CreditGrant).where(CreditGrant.id == grant.id).values(used=CreditGrant.used - 1))
            return find_licence(db, user.id, image.id), False
        return licence, True
    raise HTTPException(status_code=402, detail="You have no download credits left. Choose a plan to get more.")
