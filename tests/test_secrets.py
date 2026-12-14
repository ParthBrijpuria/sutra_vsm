"""Rule 7: sign-in secrets never appear in frozen runs or logs.

Runs use the host's Claude Code login and a per-run copy of the host's Codex ChatGPT login,
so the secrets to look for are the token values in ~/.claude/.credentials.json and
~/.codex/auth.json. They are read here but never printed. Also: no per-run CODEX_HOME
(which holds a credential copy) may outlive its run.
"""

import json
import os
from pathlib import Path

import pytest

from kernel import config

HOME = Path(os.environ.get("USERPROFILE", Path.home()))
CRED_FILES = [HOME / ".claude" / ".credentials.json",
              Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "auth.json"]
SECRET_ENV = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")


def secret_values() -> list[str]:
    vals = [os.environ[k] for k in SECRET_ENV if os.environ.get(k)]

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and len(v) >= 20 and "token" in k.lower():
                    vals.append(v)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for f in CRED_FILES:
        if f.exists():
            walk(json.loads(f.read_text(encoding="utf-8")))
    return vals


def scan(root: Path, secrets: list[str]) -> list[str]:
    hits = []
    needles = [s.encode() for s in secrets]
    for p in root.rglob("*"):
        if p.is_file():
            data = p.read_bytes()
            for i, n in enumerate(needles):
                if n in data:
                    hits.append(f"{p} contains secret #{i}")  # never the value itself
    return hits


def test_scanner_finds_a_planted_secret(tmp_path):
    (tmp_path / "a.txt").write_text("xx sk-ant-oat01-PLANTEDPLANTEDPLANTED xx")
    assert scan(tmp_path, ["sk-ant-oat01-PLANTEDPLANTEDPLANTED"])


def test_no_secret_in_frozen_runs_or_logs():
    secrets = secret_values()
    if not secrets:
        pytest.skip("no credential values available to scan for")
    hits = []
    for d in (config.RUNS, config.LOGS):
        if d.exists():
            hits += scan(d, secrets)
    assert not hits, "\n".join(hits)


def test_no_codex_home_outlives_its_run():
    root = config.VAR / "codex-home"
    leftovers = [p.name for p in root.iterdir()] if root.exists() else []
    assert not leftovers, f"per-run CODEX_HOME folders left behind: {leftovers}"
