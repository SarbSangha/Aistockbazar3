"""Builds AiBazar-Server.zip: everything another Windows PC needs to host the site (see GO-LIVE.txt).

  cd frontend && npm run build
  backend/.venv/Scripts/python deploy/windows/package.py

It takes only files git knows about, so no database, account, key or .env can end up in it.
"""
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "AiBazar-Server.zip"
TOP = Path("AiBazar")  # the one folder inside the zip; it belongs at C:\\AiBazar
WINDOWS = {".bat", ".ps1", ".txt"}


def tracked(folder: str) -> list[Path]:
    names = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", folder], cwd=ROOT,
                           capture_output=True, check=True).stdout.decode()
    return [ROOT / n for n in sorted(names.split("\0")) if n and (ROOT / n).is_file()]


def main() -> int:
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        print("Build the website first: cd frontend && npm run build")
        return 1
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=True).stdout
    pins = "\n".join(x for x in freeze.splitlines() if re.match(r"^[\w.\-]+==", x))
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in tracked("deploy/windows"):
            if f.name == "package.py":
                continue
            data = f.read_bytes()
            if f.suffix in WINDOWS:
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            z.writestr((TOP / f.name).as_posix(), data)
        for f in tracked("backend"):
            rel = f.relative_to(ROOT)
            if rel.parts[1] != "tests":
                z.write(f, TOP / "app" / rel)
        for f in sorted(p for p in dist.rglob("*") if p.is_file()):
            z.write(f, TOP / "app" / f.relative_to(ROOT))
        z.writestr("AiBazar/app/constraints.txt", pins + "\n")
        z.writestr("AiBazar/caddy/PUT-CADDY-HERE.txt", "Download Caddy (Windows amd64), put it here and rename it caddy.exe\r\n")
        count = len(z.namelist())
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f} MB, {count} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
