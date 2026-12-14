"""Paths and role/engine configuration (engines.yaml + roles/*.md)."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
VAR = Path(os.environ.get("VSM_HOME", ROOT / "var"))
LOGS = VAR / "logs"
RUNS = VAR / "runs"
DB = VAR / "index.sqlite"
TASKS = ROOT / "tasks"
ROLES = ROOT / "roles"
REFERENCE = ROOT / "tests" / "reference"


class RoleConfig(BaseModel):
    role: str
    engine: str = "claude"
    model: str | None = None
    tools: list[str] | None = None
    max_turns: int | None = None
    max_budget_usd: float | None = None


def load_engines(path: Path = ROOT / "engines.yaml") -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def role_config(role: str, engine: str | None = None, model: str | None = None) -> RoleConfig:
    cfg = load_engines()
    roles = cfg.get("roles") or {}
    if role not in roles:
        raise KeyError(f"role '{role}' not in engines.yaml")
    rc = RoleConfig(role=role, **{"engine": cfg.get("default_engine", "claude"), **roles[role]})
    if engine and engine != rc.engine:
        # Switching engine drops the role's engine-specific model (e.g. 'sonnet' means nothing to Codex).
        rc.engine = engine
        rc.model = ((cfg.get("engines") or {}).get(engine) or {}).get("model")
    if model:
        rc.model = model
    return rc


def protected_paths() -> list[str]:
    """Folders no agent may read or edit: the project (hidden acceptance tests, reference
    solutions, role prompts) and the run data. The adapter turns these into deny rules."""
    paths = [ROOT]
    if ROOT not in VAR.resolve().parents and VAR.resolve() != ROOT:
        paths.append(VAR)
    return [str(Path(p).resolve()) for p in paths]


def guard_roots() -> list[Path]:
    """Folders the S3 guard watches for changes during every call (minus var/, .venv, ...)."""
    return [ROOT]


def role_prompt(role: str) -> str:
    return (ROLES / f"{role}.md").read_text(encoding="utf-8").strip()
