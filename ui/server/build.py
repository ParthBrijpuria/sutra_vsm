"""Build the frontend once, and again only when its sources change (`vsm ui`)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Callable

WEB = Path(__file__).resolve().parent.parent / "web"
DIST_INDEX = WEB / "dist" / "index.html"
CARRIED = ".carried"  # the previous build's files kept in dist/assets (one generation)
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
    assets = WEB / "dist" / "assets"
    carried = set((assets / CARRIED).read_text(encoding="utf-8").split()) if (assets / CARRIED).is_file() else set()
    previous = {f.name: f.read_bytes() for f in assets.iterdir()
                if f.is_file() and f.name != CARRIED and f.name not in carried} if assets.is_dir() else {}
    subprocess.run([npm, "run", "build"], cwd=WEB, check=True)
    keep_previous_assets(assets, previous)


def keep_previous_assets(assets: Path, previous: dict[str, bytes]) -> int:
    """A tab opened before the rebuild still asks for the old hashed chunks and CSS (lazy views: the
    Timeline canvas, the Organisation graph). Put back the previous build's files the new one dropped
    (one generation only, so dist/ doesn't grow without bound). Returns how many were kept."""
    assets.mkdir(parents=True, exist_ok=True)
    now = {f.name for f in assets.iterdir()}
    kept = sorted(name for name in previous if name not in now)
    for name in kept:
        (assets / name).write_bytes(previous[name])
    (assets / CARRIED).write_text("\n".join(kept), encoding="utf-8")  # not carried again next time
    return len(kept)
