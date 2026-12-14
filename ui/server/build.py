"""Build the frontend once, and again only when its sources change (`vsm ui`)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Callable

WEB = Path(__file__).resolve().parent.parent / "web"
DIST_INDEX = WEB / "dist" / "index.html"
SOURCES = ["src", "index.html", "package.json", "vite.config.ts", "tsconfig.json", "public"]


def newest_source_mtime() -> float:
    newest = 0.0
    for name in SOURCES:
        p = WEB / name
        files = [p] if p.is_file() else (p.rglob("*") if p.exists() else [])
        for f in files:
            if f.is_file():
                newest = max(newest, f.stat().st_mtime)
    return newest


def needs_build() -> bool:
    return not DIST_INDEX.exists() or newest_source_mtime() > DIST_INDEX.stat().st_mtime


def ensure_built(force: bool = False, echo: Callable[[str], None] = print) -> None:
    if not (force or needs_build()):
        return
    npm = shutil.which("npm")
    if not npm:
        if DIST_INDEX.exists():
            echo("npm not found; serving the existing (possibly stale) build")
            return
        raise SystemExit("npm not found: install Node.js to build the UI (ui/web)")
    if not (WEB / "node_modules").exists():
        echo("installing UI dependencies (npm install)…")
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=WEB, check=True)
    echo("building UI (npm run build)…")
    subprocess.run([npm, "run", "build"], cwd=WEB, check=True)
