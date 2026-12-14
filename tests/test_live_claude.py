"""Real Claude Code runs on the subscription (Part 4). Run with: pytest -m live

They're kept tiny (haiku, a handful of turns). Each uses a fresh LocalSandbox.
"""

import json
import uuid

import pytest

from adapters.base import RunSpec, Status
from adapters.claude_cli import ClaudeEngine
from kernel import config
from sandbox.manager import Limits, LocalSandbox

pytestmark = pytest.mark.live
WORKER = config.role_config("worker").tools
MODEL = "haiku"


@pytest.fixture
def box(tmp_path):
    sb = LocalSandbox(str(uuid.uuid4()), root=tmp_path / "runs", limits=Limits(timeout_s=180))
    sb.create()
    (tmp_path / "starter").mkdir()
    (tmp_path / "starter" / "m.py").write_text("def f():\n    return 1\n")
    (tmp_path / "starter" / "README.md").write_text("# tiny\n")
    sb.setup(tmp_path / "starter")
    yield sb
    sb.delete()


@pytest.fixture
def engine(tmp_path):
    return ClaudeEngine(log_dir=tmp_path / "logs")


def spec(box, prompt, **kw):
    base = dict(run_id=box.run_id, engine="claude", prompt=prompt, role_prompt=config.role_prompt("worker"),
                model=MODEL, workdir=str(box.work), tools=WORKER, max_turns=10, max_budget_usd=0.5, timeout_s=180)
    return RunSpec(**{**base, **kw})


def raw_types(engine, run_id):
    return [json.loads(l)["type"] for l in engine.log_path(run_id).read_text(encoding="utf-8").splitlines()]


def test_tiny_job_ok_with_full_log(box, engine):
    events = []
    res = engine.run(spec(box, "Create a file hello.txt containing exactly the word hi."), box.executor(), events.append)
    assert res.status == Status.ok, res.detail
    assert (box.work / "hello.txt").read_text().strip() == "hi"
    types = raw_types(engine, box.run_id)
    assert types[0] == "system" and types[-1] == "result"
    assert res.session_id == box.run_id  # --session-id = run_id
    assert res.model and "haiku" in res.model
    started = next(e for e in events if e.type == "session_started")
    assert started.data["mcp_servers"] == []  # no connectors leaked in
    assert set(started.data["tools"]) == {"Read", "Edit", "Write", "Glob", "Grep", "Bash"}
    assert started.data["apiKeySource"] == "none"  # subscription login, not an API key


def test_schema_job_returns_structured_output(box, engine):
    schema = json.loads((config.ROOT / "schemas" / "summary.schema.json").read_text())
    res = engine.run(spec(box, "Look at the files here (don't change anything) and report a one-sentence "
                               "summary of what this repo contains, with files_changed as an empty list.",
                          json_schema=schema), box.executor())
    assert res.status == Status.ok, res.detail
    assert isinstance(res.structured["summary"], str) and res.structured["files_changed"] == []


def test_timeout_kills_everything(box, engine):
    # Stage 1 fence: `python -c` is refused, so the long-running command is a slow test.
    (box.work / "test_slow.py").write_text("import time\n\ndef test_slow():\n    time.sleep(300)\n")
    res = engine.run(spec(box, "Run this exact command with the Bash tool and wait for it to finish: "
                               "python -m pytest -q test_slow.py", timeout_s=40), box.executor())
    assert res.status == Status.timed_out
    assert "still alive" not in (res.detail or "")
    assert box.executor()._jobs[-1].active_processes() == 0


def test_resume_continues_same_session_in_same_folder(box, engine):
    first = engine.run(spec(box, "Remember the code word PINEAPPLE. Just reply OK."), box.executor())
    assert first.status == Status.ok, first.detail
    second = engine.run(spec(box, "What was the code word? Reply with just the word.",
                             resume_session=first.session_id), box.executor())
    assert second.status == Status.ok, second.detail
    assert second.session_id == first.session_id
    assert "PINEAPPLE" in (second.result_text or "").upper()
    assert raw_types(engine, box.run_id).count("result") == 2  # both invocations in one raw log


def test_max_turns_one_is_out_of_turns(box, engine):
    res = engine.run(spec(box, "Read README.md, then read m.py, then create notes.txt summarising both.",
                          max_turns=1), box.executor())
    assert res.status == Status.out_of_turns, (res.status, res.detail)


def test_worker_can_edit_and_run_bash(box, engine):
    events = []
    res = engine.run(spec(box, "Change f in m.py to return 2. Add test_m.py (next to m.py) checking it, then "
                               "verify by running `python -m pytest -q` and `git status --short`."),
                     box.executor(), events.append)
    assert res.status == Status.ok, res.detail
    assert "return 2" in (box.work / "m.py").read_text()
    bash = [e for e in events if e.type == "tool_call" and e.data["tool"] == "Bash"]
    allowed = {e.data["call_id"] for e in bash if any(k in e.data["input"]["command"] for k in ("pytest", "git status"))}
    denied = {e.data.get("call_id") for e in events if e.type == "permission_denied"}
    assert allowed - denied, "the allowed commands (pytest, git status) must run"
