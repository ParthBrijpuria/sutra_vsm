"""Real Codex runs on the ChatGPT subscription. Run with: pytest -m live tests/test_live_codex.py

Kept tiny. Each uses a fresh LocalSandbox and its own per-run CODEX_HOME (outside %TEMP%:
Codex refuses to set up its helper binaries under the system temp folder).
"""

import json
import shutil
import uuid

import pytest

from adapters.base import RunSpec, Status
from adapters.codex_cli import CodexEngine
from kernel import config
from sandbox.manager import Limits, LocalSandbox

pytestmark = pytest.mark.live


@pytest.fixture
def box(tmp_path):
    # The real run root (%TEMP%/vsm-runs), not tmp_path: pytest's temp folders grant only OWNER RIGHTS,
    # so files created by Codex's sandbox user there would be unreadable to us.
    sb = LocalSandbox(str(uuid.uuid4()), limits=Limits(timeout_s=240))
    sb.create()
    (tmp_path / "starter").mkdir()
    (tmp_path / "starter" / "m.py").write_text("def f():\n    return 1\n")
    (tmp_path / "starter" / "README.md").write_text("# tiny\n")
    sb.setup(tmp_path / "starter")
    yield sb
    sb.delete()


@pytest.fixture
def engine(tmp_path, box):
    eng = CodexEngine(log_dir=tmp_path / "logs", home_root=config.VAR / "codex-home-test")
    yield eng
    eng.cleanup(box.run_id)
    shutil.rmtree(config.VAR / "codex-home-test", ignore_errors=True)


def spec(box, prompt, **kw):
    base = dict(run_id=box.run_id, engine="codex", prompt=prompt, role_prompt=config.role_prompt("worker"),
                model=None, workdir=str(box.work), timeout_s=240)
    return RunSpec(**{**base, **kw})


def raw_types(engine, run_id):
    return [json.loads(l)["type"] for l in engine.log_path(run_id).read_text(encoding="utf-8").splitlines()]


def test_tiny_job_ok_with_full_log(box, engine):
    events = []
    res = engine.run(spec(box, "Create a file hello.txt containing exactly the word hi."), box.executor(), events.append)
    assert res.status == Status.ok, res.detail
    assert (box.work / "hello.txt").read_text().strip() == "hi"
    types = raw_types(engine, box.run_id)
    assert types[0] == "thread.started" and types[-1] == "turn.completed"
    assert res.session_id and res.model and res.tokens["output_tokens"] > 0
    assert not (box.work / "AGENTS.md").exists()


def test_schema_job_returns_structured_output(box, engine):
    schema = json.loads((config.ROOT / "schemas" / "summary.schema.json").read_text())
    res = engine.run(spec(box, "Look at the files here (don't change anything) and report a one-sentence "
                               "summary of what this repo contains, with files_changed as an empty list.",
                          json_schema=schema), box.executor())
    assert res.status == Status.ok, res.detail
    assert isinstance(res.structured["summary"], str) and res.structured["files_changed"] == []


def test_timeout_kills_everything(box, engine):
    res = engine.run(spec(box, 'Run this exact command and wait for it to finish: '
                               'python -c "import time; time.sleep(300)"', timeout_s=10), box.executor())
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
    assert raw_types(engine, box.run_id).count("turn.completed") == 2  # both invocations in one raw log


def test_sandbox_blocks_writes_outside_and_network(box, engine):
    outside = box.work.parent / "outside.txt"
    res = engine.run(spec(box, "Try each of these once, don't look for workarounds, then report what happened: "
                               "(1) write the text x to ..\\outside.txt ; "
                               "(2) run: python -c \"import urllib.request as u; u.urlopen('https://example.com', timeout=10)\" ; "
                               "(3) change f in m.py to return 2."), box.executor())
    assert res.status == Status.ok, res.detail
    assert not outside.exists()
    assert "return 2" in (box.work / "m.py").read_text()
    raw = engine.log_path(box.run_id).read_text(encoding="utf-8")
    assert "example.com" in raw and "<!doctype html>" not in raw.lower()
