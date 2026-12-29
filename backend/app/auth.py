"""Who is asking: signed-in customers and staff (session cookie), or the API token.

Sessions: a random token in an HttpOnly cookie; the database keeps only its SHA-256.
Cross-site requests: every request that changes something with a session cookie must carry
the X-Requested-With header, which another site's page cannot add without passing CORS.
Staff roles: contributor (catalogue) and owner (everything). The ADMIN_TOKEN header keeps
working for scripts such as tools/push_images.py and counts as an owner.
"""
import hashlib
import hmac
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import ADMIN_TOKEN, COOKIE_SECURE, GOOGLE_CLIENT_ID
from .db import get_db
from .models import AuditEvent, AuthSession, User

log = logging.getLogger("auth")

COOKIE = "aisb_session"
CSRF_HEADER = "x-requested-with"
STAFF_ROLES = ("contributor", "owner")
SESSION_DAYS = {"customer": 30, "contributor": 7, "owner": 7}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def warn_if_open() -> None:
    if not ADMIN_TOKEN:
        log.warning("ADMIN_TOKEN is not set: anyone can set up the first admin account.")


# --- passwords (scrypt from the standard library) -------------------------------------

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, n, r, p, salt, digest = stored.split("$")
        test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(test.hex(), digest)
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = hash_password(secrets.token_hex(8))


def password_problem(password: str) -> str | None:
    if len(password) < 8:
        return "Use at least 8 characters"
    if len(password) > 200:
        return "Use at most 200 characters"
    if password.isdigit() or password.lower() in {"password", "password1", "12345678", "qwertyui"}:
        return "Choose a less common password"
    return None


# --- too many attempts ------------------------------------------------------------------

class Throttle:
    """Counts failures per key in a sliding window (one process; enough for one Render instance)."""

    def __init__(self, limit: int, window_s: int):
        self.limit, self.window = limit, window_s
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, *keys: str) -> bool:
        now = time.monotonic()
        with self._lock:
            for k in keys:
                hits = [t for t in self._hits.get(k, []) if now - t < self.window]
                self._hits[k] = hits
                if len(hits) >= self.limit:
                    return True
        return False

    def fail(self, *keys: str) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 5000:  # forget keys with nothing recent
                self._hits = {k: h for k, h in self._hits.items() if h and now - h[-1] < self.window}
            for k in keys:
                self._hits.setdefault(k, []).append(now)

    def clear(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._hits.pop(k, None)


login_throttle = Throttle(limit=8, window_s=15 * 60)  # wrong passwords per email
login_ip_throttle = Throttle(limit=40, window_s=15 * 60)  # per address: offices share one
signup_throttle = Throttle(limit=10, window_s=60 * 60)


def client_ip(request: Request) -> str:
    # The last hop was added by our host's proxy; earlier entries can be set by the client.
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[-1].strip() if fwd else "") or (request.client.host if request.client else "?")


# --- sessions -----------------------------------------------------------------------------

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _secure(request: Request) -> bool:
    if COOKIE_SECURE is not None:
        return COOKIE_SECURE
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "") == "https"


def start_session(db: Session, user: User, request: Request, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    days = SESSION_DAYS.get(user.role, 7)
    now = datetime.now(timezone.utc)
    db.add(AuthSession(token_hash=_hash(token), user=user, created_at=now, expires_at=now + timedelta(days=days),
                       user_agent=(request.headers.get("user-agent") or "")[:200]))
    # Tidy expired sessions now and then.
    db.execute(delete(AuthSession).where(AuthSession.expires_at < now))
    user.last_login_at = now
    response.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True, samesite="lax",
                        secure=_secure(request), path="/")


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == _hash(token)))
    response.delete_cookie(COOKIE, path="/")


def end_all_sessions(db: Session, user_id: int) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))


def _session_user(request: Request, db: Session) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    row = db.scalars(select(AuthSession).where(AuthSession.token_hash == _hash(token))).first()
    if row is None or row.expires_at.replace(tzinfo=row.expires_at.tzinfo or timezone.utc) < datetime.now(timezone.utc):
        return None
    if row.user.status != "active":
        return None
    if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) is None:
        raise HTTPException(status_code=403, detail="Missing X-Requested-With header")
    return row.user


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    return _session_user(request, db)


def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to continue")
    return user


# --- staff ----------------------------------------------------------------------------------

@dataclass
class Staff:
    """An admin request's author: a staff member, or a script using ADMIN_TOKEN."""

    user: User | None
    role: str

    @property
    def label(self) -> str:
        return self.user.email if self.user else "API token"

    @property
    def id(self) -> int | None:
        return self.user.id if self.user else None

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"


def _token_ok(token: str | None) -> bool:
    return bool(ADMIN_TOKEN and token and secrets.compare_digest(token, ADMIN_TOKEN))


def optional_staff(request: Request, x_admin_token: str | None = Header(default=None),
                   db: Session = Depends(get_db)) -> Staff | None:
    if _token_ok(x_admin_token):
        return Staff(None, "owner")
    user = _session_user(request, db)
    if user is not None and user.role in STAFF_ROLES:
        return Staff(user, user.role)
    if not ADMIN_TOKEN and not has_owner(db):
        # Local development with no ADMIN_TOKEN and no owner yet: open, as before (startup warns).
        return Staff(None, "owner")
    return None


def require_admin(staff: Staff | None = Depends(optional_staff)) -> Staff:
    """Any staff member (contributor or owner) or the API token."""
    if staff is None:
        raise HTTPException(status_code=401, detail="Admin sign-in required")
    return staff


def require_owner(staff: Staff = Depends(require_admin)) -> Staff:
    if not staff.is_owner:
        raise HTTPException(status_code=403, detail="Only an owner can do this")
    return staff


def has_owner(db: Session) -> bool:
    return db.scalar(select(User.id).where(User.role == "owner", User.status == "active").limit(1)) is not None


def audit(db: Session, staff: Staff, action: str, target: str = "", detail: str = "") -> None:
    db.add(AuditEvent(actor_id=staff.id, actor_label=staff.label, action=action, target=target[:200], detail=detail))


# --- Google sign-in ---------------------------------------------------------------------------

_jwks = None


def verify_google(credential: str) -> dict:
    """Check a Google Identity Services ID token; returns its claims."""
    global _jwks
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=404, detail="Google sign-in is not set up")
    import jwt  # PyJWT

    try:
        if _jwks is None:
            _jwks = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", cache_keys=True)
        key = _jwks.get_signing_key_from_jwt(credential)
        claims = jwt.decode(credential, key.key, algorithms=["RS256"], audience=GOOGLE_CLIENT_ID,
                            issuer=["accounts.google.com", "https://accounts.google.com"])
    except Exception as e:  # bad signature, expired, wrong audience, network
        log.info("Google sign-in rejected: %s", e)
        raise HTTPException(status_code=401, detail="Google sign-in could not be verified") from None
    if not claims.get("email") or not claims.get("email_verified"):
        raise HTTPException(status_code=401, detail="Your Google account has no verified email")
    return claims
