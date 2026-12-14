"""Codex adapter, offline: real saved streams (docs/sample_codex_*.jsonl) replayed by a fake executor."""

from __future__ import annotations

import json
import signal
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from adapters.base import Status
from adapters.codex_cli import (CONFIG_TOML, AuthProblem, CodexEngine, check_host_auth, translate)
from adapters.base import RunSpec
from tests.fakes import FakeExecutor, FakeProc, sample_lines


def _auth(home: Path, *, age_days: float = 1.0, mode: str = "chatgpt", api_key=None, refresh="r" * 40) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    last = (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat().replace("+00:00", "Z")
    data = {"auth_mode": mode, "OPENAI_API_KEY": api_key,
            "tokens": {"id_token": "i" * 20, "access_token": "a" * 20, "refresh_token": refresh},
            "last_refresh": last}
    (home / "auth.json").write_text(json.dumps(data), encoding="utf-8")
    return home


@pytest.fixture
def eng(tmp_path):
    host = _auth(tmp_path / "host")
    return CodexEngine(log_dir=tmp_path / "logs", home_root=tmp_path / "homes", binary="fake-bin",
                       host_home=host, kill_grace_s=0.05)


def spec(tmp_path, **kw) -> RunSpec:
    base = dict(run_id="r1", engine="codex", prompt="create hello.txt", role_prompt="ROLE", model=None,
                workdir=str(tmp_path / "work"), timeout_s=30)
    return RunSpec(**(base | kw))


def test_command_shape_and_env(eng, tmp_path):
    home = eng.prepare_home("r1", str(tmp_path / "work"))
    argv, env, stdin = eng.build_command(spec(tmp_path, json_schema={"type": "object"}, model="m1"), home)
    assert argv[0] == "fake-bin" and argv[1:3] == ["exec", "--json"]
    assert argv[-1] == "-" and "--sandbox" in argv and argv[argv.index("--sandbox") + 1] == "workspace-write"
    assert "--output-schema" in argv and Path(argv[argv.index("--output-schema") + 1]).parent == home
    assert ["-m", "m1"] == argv[argv.index("-m"):argv.index("-m") + 2]
    for bad in ("--trust", "--dangerously-bypass-approvals-and-sandbox", "--full-auto", "--skip-git-repo-check"):
        assert bad not in argv
    assert env["CODEX_HOME"] == str(home)
    assert not {"OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY"} & set(env)
    assert env["TEMP"] == str(tmp_path / "agent-tmp") and "no:cacheprovider" in env["PYTEST_ADDOPTS"]
    assert stdin.startswith("ROLE") and stdin.endswith("create hello.txt")  # role prompt on top


def test_resume_command(eng, tmp_path):
    home = eng.prepare_home("r1", str(tmp_path / "work"))
    argv, _env, stdin = eng.build_command(spec(tmp_path, resume_session="T-1", prompt="now add X"), home)
    assert argv[1:4] == ["exec", "resume", "--json"]
    assert argv[-2:] == ["T-1", "-"] and "--sandbox" not in argv
    assert stdin == "now add X"  # role prompt is already in the session


def test_home_gets_our_config_and_a_copy_of_auth(eng, tmp_path):
    home = eng.prepare_home("r1", str(tmp_path / "work"))
    cfg = (home / "config.toml").read_text(encoding="utf-8")
    assert f"writable_roots = ['{tmp_path / 'agent-tmp'}']" in cfg
    assert (home / "auth.json").read_bytes() == (eng.host_home / "auth.json").read_bytes()
    for must in ('approval_policy = "never"', 'sandbox_mode = "workspace-write"', "network_access = false",
                 'sandbox = "elevated"', "exclude_tmpdir_env_var = true", "plugins = false", "apps = false"):
        assert must in CONFIG_TOML
    assert not (home / "AGENTS.md").exists()


@pytest.mark.parametrize("kw,msg", [
    ({"age_days": 7.5}, "last refreshed"),
    ({"mode": "apikey"}, "not a ChatGPT login"),
    ({"api_key": "sk-x"}, "API key"),
    ({"refresh": None}, "not a ChatGPT login"),
])
def test_host_auth_guard(tmp_path, kw, msg):
    with pytest.raises(AuthProblem, match=msg):
        check_host_auth(_auth(tmp_path / "h", **kw))


def test_missing_login_is_auth_error_and_never_starts(tmp_path):
    eng = CodexEngine(log_dir=tmp_path / "logs", home_root=tmp_path / "homes", binary="fake-bin",
                      host_home=tmp_path / "nowhere")
    ex = FakeExecutor(FakeProc([]))
    r = eng.run(spec(tmp_path), ex)
    assert r.status == Status.auth_error and "codex login" in r.detail and ex.calls == []


def test_ok_stream(eng, tmp_path):
    events = []
    r = eng.run(spec(tmp_path), FakeExecutor(FakeProc(sample_lines("sample_codex_stream.jsonl"))), events.append)
    assert r.status == Status.ok, r.detail
    assert r.session_id == "01a273c3-6588-77f1-98b0-459787c88045"
    assert r.turns == 1 and r.tokens["input_tokens"] == 38770 and r.tokens["cache_read_input_tokens"] == 27136
    assert r.result_text == "Created an empty `hello.txt` in your workspace."
    types = [e.type for e in events]
    assert types[0] == "session_started" and "tool_call" in types and "tool_result" in types and types[-1] == "final"
    call = next(e for e in events if e.type == "tool_call")
    assert call.summary.startswith("Shell $ if (!(Test-Path")  # powershell wrapper stripped
    assert Path(r.log_path).name == "r1.codex.jsonl"
    assert len(Path(r.log_path).read_text(encoding="utf-8").splitlines()) == len(sample_lines("sample_codex_stream.jsonl"))


def test_schema_stream(eng, tmp_path):
    schema = {"type": "object", "properties": {"files_changed": {"type": "array"}, "ok": {"type": "boolean"}},
              "required": ["files_changed", "ok"]}
    r = eng.run(spec(tmp_path, json_schema=schema),
                FakeExecutor(FakeProc(sample_lines("sample_codex_schema_stream.jsonl"))))
    assert r.status == Status.ok and r.structured == {"files_changed": ["calc.py"], "ok": True}


def test_schema_mismatch_is_bad_answer(eng, tmp_path):
    schema = {"type": "object", "required": ["summary"]}
    r = eng.run(spec(tmp_path, json_schema=schema),
                FakeExecutor(FakeProc(sample_lines("sample_codex_schema_stream.jsonl"))))
    assert r.status == Status.bad_answer


def test_failed_turn_is_infra_error(eng, tmp_path):
    r = eng.run(spec(tmp_path), FakeExecutor(FakeProc(sample_lines("sample_codex_failed_stream.jsonl"), exit_code=1)))
    assert r.status == Status.infra_error and "not supported" in r.detail


@pytest.mark.parametrize("msg,status", [
    ("You've hit your usage limit. Upgrade to Pro or try again in 3 hours.", Status.usage_limited),
    ("unexpected status 429 Too Many Requests", Status.usage_limited),
    ("401 Unauthorized: Your access token could not be refreshed. Please log in again.", Status.auth_error),
    ("stream disconnected before completion", Status.infra_error),
])
def test_failure_mapping(eng, tmp_path, msg, status):
    lines = ['{"type":"thread.started","thread_id":"t"}', '{"type":"turn.started"}',
             json.dumps({"type": "error", "message": msg}), json.dumps({"type": "turn.failed", "error": {"message": msg}})]
    r = eng.run(spec(tmp_path), FakeExecutor(FakeProc(lines, exit_code=1)))
    assert r.status == status


def test_no_output_at_all_uses_stderr(eng, tmp_path):
    r = eng.run(spec(tmp_path), FakeExecutor(FakeProc([], stderr="Error: Not logged in", exit_code=1)))
    assert r.status == Status.auth_error


def test_timeout_kills(eng, tmp_path):
    proc = FakeProc(['{"type":"thread.started","thread_id":"t"}'], hang=True)
    r = eng.run(spec(tmp_path, timeout_s=1), FakeExecutor(proc))
    assert r.status == Status.timed_out and r.session_id == "t"
    assert getattr(signal, "SIGKILL", 9) in proc.signals


def test_refreshed_copy_only_warns_and_never_touches_the_host(eng, tmp_path):
    home = eng.prepare_home("r1", str(tmp_path / "work"))
    host_file = eng.host_home / "auth.json"
    before_bytes, before_mtime = host_file.read_bytes(), host_file.stat().st_mtime_ns
    (home / "auth.json").write_text('{"refreshed": true}', encoding="utf-8")  # what Codex would do
    note = eng.check_refresh("r1")
    assert note.startswith("WARNING") and "left untouched" in note
    assert eng.check_refresh("r1") is None  # warned once per run
    eng.cleanup("r1")
    assert host_file.read_bytes() == before_bytes and host_file.stat().st_mtime_ns == before_mtime
    assert not list(eng.host_home.glob("auth.json.*"))  # no temp files next to it either


def test_run_emits_the_refresh_warning_as_an_event(eng, tmp_path):
    home = eng.prepare_home("r1", str(tmp_path / "work"))
    (home / "auth.json").write_text('{"refreshed": true}', encoding="utf-8")
    events = []
    eng.run(spec(tmp_path), FakeExecutor(FakeProc(sample_lines("sample_codex_stream.jsonl"))), events.append)
    warn = [e for e in events if e.type == "notice" and "auth_refresh" in e.data]
    assert len(warn) == 1 and warn[0].data["is_error"]


def test_unchanged_copy_touches_nothing_and_cleanup_deletes_home(eng, tmp_path):
    home = eng.prepare_home("r1", str(tmp_path / "work"))
    before = (eng.host_home / "auth.json").stat().st_mtime_ns
    assert eng.cleanup("r1") is None
    assert not home.exists() and (eng.host_home / "auth.json").stat().st_mtime_ns == before


def test_translate_covers_item_kinds():
    fc = translate({"type": "item.completed", "item": {"id": "i", "type": "file_change", "status": "completed",
                                                         "changes": [{"path": "C:/w/a.py", "kind": "add"}]}})
    assert [e.type for e in fc] == ["tool_call", "tool_result"] and "add a.py" in fc[0].summary
    todo = translate({"type": "item.completed", "item": {"type": "todo_list", "items": [{"text": "x", "completed": True}]}})
    assert todo[0].summary == "plan 1/1 done"
    unknown = translate({"type": "item.completed", "item": {"type": "brand_new_thing"}})
    assert unknown[0].type == "other"
    assert translate({"type": "something.new"})[0].type == "other"


def test_powershell_wrapper_is_stripped_with_flags():
    from adapters.codex_cli import _command_text
    cmd = '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe" -NoProfile -Command "python -m pytest -q"'
    assert _command_text(cmd) == "python -m pytest -q"
