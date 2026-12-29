from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from . import config
from .auth import warn_if_open
from .db import engine, migrate
from .routers import accounts, activity, admin, catalog, images
from .storage import IMMUTABLE, LocalStorage, get_storage


@asynccontextmanager
async def lifespan(_: FastAPI):
    warn_if_open()
    migrate()
    get_storage()  # fail fast on bad storage settings
    if config.SEED_ON_START:
        from .seed import seed

        seed()  # the demo catalogue, only when the database is empty; then the v3.2 images, once
    yield


app = FastAPI(title="AIStockBazar (option 3) API", version="3.0.0", lifespan=lifespan)

app.add_middleware(GZipMiddleware, minimum_size=1024)
# Credentials: the session cookie, when the frontend is served from another origin (VITE_API_BASE).
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"],
                   allow_credentials=True)

app.include_router(images.router)
app.include_router(catalog.router)
app.include_router(accounts.router)
app.include_router(admin.router)
app.include_router(activity.router)


class CachedStatic(StaticFiles):
    """Rendition file names change whenever their content does, so browsers may cache them for a year."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = IMMUTABLE
        return response


# With local storage this app serves the public renditions; with S3 a CDN does.
if config.STORAGE == "local":
    public_dir = LocalStorage(config.MEDIA_DIR).public_root
    app.mount("/media", CachedStatic(directory=public_dir), name="media")


@app.get("/api/health", tags=["meta"])
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"ok": True}


# In production the built React app (frontend/dist) is served by this same process,
# so the whole site lives at one URL. In development Vite serves it instead.
if config.FRONTEND_DIST.is_dir():
    _dist = config.FRONTEND_DIST.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "media/")):
            raise HTTPException(status_code=404, detail="Not found")
        file = (_dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(_dist):
            return FileResponse(file)
        return FileResponse(_dist / "index.html")  # client-side routes like /search
