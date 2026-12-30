"""All settings come from environment variables, so the same code runs locally and in production.

Local defaults need nothing installed: SQLite + files on disk under backend/data/.
Production: set DATABASE_URL to Postgres and STORAGE=s3 (AWS S3, Cloudflare R2, ...).
"""
import logging
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
SEED_DIR = BASE_DIR / "seed_images"
FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist"))


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        return f"sqlite:///{(DATA_DIR / 'aistockbazar3.db').as_posix()}"
    # Render, Heroku and Neon hand out postgres:// URLs; SQLAlchemy wants a driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")

# --- File storage -----------------------------------------------------------------
# "local": files under MEDIA_DIR, public renditions served by this app at /media.
# "s3":    any S3-compatible service. Use two buckets: a public one (behind a CDN) for
#          thumbnails and watermarked previews, and a private one for the originals.
STORAGE = os.getenv("STORAGE", "local").lower()
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", DATA_DIR / "media"))
# Base URL for public renditions. Local default is this app's /media mount. With S3,
# set it to the public bucket's CDN domain, e.g. https://img.example.com
MEDIA_BASE_URL = os.getenv("MEDIA_BASE_URL", "/media").rstrip("/")

S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL") or None  # e.g. https://<account>.r2.cloudflarestorage.com
S3_REGION = os.getenv("S3_REGION", "auto")
S3_PUBLIC_BUCKET = os.getenv("S3_PUBLIC_BUCKET", "")
S3_PRIVATE_BUCKET = os.getenv("S3_PRIVATE_BUCKET", "")
# Credentials are read by boto3 from AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY.

# --- Image pipeline ---------------------------------------------------------------
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "60")) * 1024 * 1024
MAX_PIXELS = int(os.getenv("MAX_PIXELS", str(150_000_000)))  # guards against decompression bombs
# How many uploads may be resized at once in this process (each can use a few hundred MB).
PROCESS_CONCURRENCY = int(os.getenv("PROCESS_CONCURRENCY", "2"))
WATERMARK_TEXT = os.getenv("WATERMARK_TEXT", "AIStockBazar")
COPYRIGHT_NOTICE = os.getenv("COPYRIGHT_NOTICE", "Copyright AIStockBazar. Licensed use only.")  # written into original files

# --- API --------------------------------------------------------------------------
CORS_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:5176,http://127.0.0.1:5176").split(",")
    if o.strip()
]
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN") or None

# --- Accounts -------------------------------------------------------------------------
# Google sign-in: the OAuth "Web application" client ID from Google Cloud. Unset hides the button.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip() or None
# Session cookies are Secure on HTTPS automatically; set COOKIE_SECURE=0/1 to force it.
COOKIE_SECURE = {"1": True, "0": False}.get(os.getenv("COOKIE_SECURE", ""), None)
# Shown to customers who ask for a plan: how to pay until online payment is added.
PAYMENT_INSTRUCTIONS = os.getenv(
    "PAYMENT_INSTRUCTIONS",
    "We'll email you payment details (UPI or bank transfer) and activate your plan once it's paid.",
)
# How long browsing activity (activity.py) is kept.
ACTIVITY_DAYS = max(1, int(os.getenv("ACTIVITY_DAYS", "365")))

# --- AI details -----------------------------------------------------------------------
# A Claude API key lets the admin upload page fill in titles, tags and categories (describe.py).
# Unset turns the feature off. Every image read is billed to the key's account.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip() or None
AI_MODEL = os.getenv("AI_MODEL", "").strip() or "claude-opus-5-6"

SEED_ON_START = os.getenv("SEED_ON_START", "1") == "1"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("alembic").setLevel(logging.WARNING)
