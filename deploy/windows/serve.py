"""Runs the website on a Windows PC. Started by the scheduled task that Setup creates.

Settings come from config.env next to the app folder. Only this PC can reach the site directly
(127.0.0.1); visitors come through Caddy, which adds HTTPS.
"""
import logging
import logging.handlers
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
LOGS = BASE / "logs"


def main() -> None:
    from dotenv import dotenv_values

    # config.env decides, whatever else is set on this PC.
    os.environ.update({k: v or "" for k, v in dotenv_values(BASE / "config.env", encoding="utf-8").items()})
    LOGS.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(LOGS / "website.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    backend = BASE / "app" / "backend"
    os.chdir(backend)
    sys.path.insert(0, str(backend))
    try:
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.getenv("SITE_PORT", "8000")), log_config=None,
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1")
    except BaseException:
        logging.exception("The website stopped")
        raise


if __name__ == "__main__":
    main()
