"""Version facts for the run header: which code, prompts and task produced a run."""

from __future__ import annotations

import platform
import subprocess
import sys
from pathlib import Path

from kernel.config import ROOT


def _git(*args: str) -> str:
    p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def path_commit(path: Path) -> dict:
    """Last commit touching `path`, and whether it has uncommitted changes."""
    rel = str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")
    return {"path": rel, "commit": _git("log", "-1", "--format=%H", "--", rel) or None,
            "dirty": bool(_git("status", "--porcelain", "--", rel))}


def project_commit() -> dict:
    return {"commit": _git("rev-parse", "HEAD") or None, "dirty": bool(_git("status", "--porcelain"))}


def host_info() -> dict:
    return {"python": sys.version.split()[0], "platform": platform.platform()}
