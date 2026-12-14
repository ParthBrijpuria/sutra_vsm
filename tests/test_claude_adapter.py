import json
import signal

import pytest

from adapters.base import RunSpec, Status
from adapters.claude_cli import ClaudeEngine, classify, translate
from tests.fakes import FakeExecutor, FakeProc, sample_lines

RUN_ID = "11111111-2222-3333-4444-555555555555"
WORKER_TOOLS = ["Read", "Edit", "Write", "Bash(python -m pytest*)", "Bash(git status*)"]


def spec(**kw):
    base = dict(run_id=RUN_ID, engine="claude", prompt="do the thing", role_prompt="You are a worker.",
                model="sonnet", workdir="/tmp/w", tools=WORKER_TOOLS, max_turns=5, max_budget_usd=1.0, timeout_s=30)
    return RunSpec(**{**base, **kw})


@pytest.fixture
def engine(tmp_path):
    return ClaudeEngine(log_dir=tmp_path, binary="C:/fake/claude.exe", kill_grace_s=0.2)


# --- command building -------------------------------------------------------

def test_command_has_required_flags_and_prompt_on_stdin(engine):
    argv, env, stdin = engine.build_command(spec())
    assert argv[0].endswith("claude.exe") and argv[1] == "-p"
    joined = " ".join(argv)
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings["disableAllHooks"] is True
    assert settings["permissions"] == {"blockReadsOutsideWorkingDirectories": True,
                                       "blockWritesOutsideWorkingDirectories": True}
    for flag in ("--setting-sources user", "--strict-mcp-config",
                 "--permission-mode dontAsk", "--output-format stream-json", "--verbose",
                 "--model sonnet", "--max-turns 5", "--max-budget-usd 1.0", f"--session-id {RUN_ID}"):
        assert flag in joined
    assert "--tools Read,Edit,Write,Bash" in joined
    i = argv.index("--allowedTools")
    # bare file tools are never allowed as-is: edits are scoped to the working folder
    assert argv[i + 1:i + 4] == ["Edit(./**)", "Bash(python -m pytest*)", "Bash(git status*)"]
    assert "Read" not in argv[i + 1:argv.index("--disallowedTools")]
    assert "--dangerously-skip-permissions" not in argv and "--bare" not in argv
    assert "do the thing" not in argv  # long prompts go via stdin
    assert stdin == "do the thing"
    assert "--resume" not in argv


def test_protected_folders_become_deny_rules(engine):
    argv, _, _ = engine.build_command(spec(deny_read=["C:\\Users\\x\\proj"]))
    deny = argv[argv.index("--disallowedTools") + 1:]
    assert "Read(//c/Users/x/proj/**)" in deny and "Edit(//c/Users/x/proj/**)" in deny


def test_call_id_is_the_session_and_names_the_raw_log(engine, tmp_path):
    argv, _, _ = engine.build_command(spec(call_id="cccccccc-0000-0000-0000-000000000001"))
    assert argv[argv.index("--session-id") + 1] == "cccccccc-0000-0000-0000-000000000001"
    assert engine.log_path(RUN_ID, "c1") == tmp_path / RUN_ID / "c1.claude.jsonl"
    assert engine.log_path(RUN_ID) == tmp_path / f"{RUN_ID}.claude.jsonl"  # Stage 0 layout kept


def test_resume_uses_resume_not_session_id(engine):
    argv, _, _ = engine.build_command(spec(resume_session="sess-1"))
    assert argv[argv.index("--resume") + 1] == "sess-1"
    assert "--session-id" not in argv


def test_schema_flag(engine):
    argv, _, _ = engine.build_command(spec(json_schema={"type": "object"}))
    assert json.loads(argv[argv.index("--json-schema") + 1]) == {"type": "object"}


def test_env_never_carries_api_keys_or_config_dir(engine, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    _, env, _ = engine.build_command(spec())
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CONFIG_DIR" not in env  # would hide the host login (plan change #3)
    assert env["DISABLE_AUTOUPDATER"] == "1"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"


# --- replaying the real sample stream --------------------------------------

def test_replay_worker_stream(engine, tmp_path):
    lines = sample_lines("sample_claude_worker_stream.jsonl")
    ex = FakeExecutor(FakeProc(lines))
    events = []
    res = engine.run(spec(), ex, on_event=events.append)
    assert res.status == Status.ok
    assert res.model == "claude-sonnet-5-5"
    assert res.turns == 5 and res.cost_usd and res.cost_usd > 0
    assert res.session_id and res.result_text.startswith("I changed")
    assert res.tokens["output_tokens"] > 0
    types = [e.type for e in events]
    for t in ("session_started", "tool_call", "tool_result", "permission_denied", "message", "final"):
        assert t in types
    calls = [e.summary for e in events if e.type == "tool_call"]
    assert calls[0] == "Read m.py" and calls[1] == "Edit m.py" and calls[2].startswith("Bash $ python")
    # rule 5: raw lines saved untouched
    raw = (tmp_path / f"{RUN_ID}.claude.jsonl").read_text(encoding="utf-8").splitlines()
    assert raw == lines
    assert ex.calls[0]["stdin"] == "do the thing"


def test_replay_brief_sample_stream(engine):
    res = engine.run(spec(), FakeExecutor(FakeProc(sample_lines("sample_claude_stream.jsonl"))))
    assert res.status == Status.ok and res.turns == 2


def test_translate_unknown_type_is_kept():
    [ev] = translate({"type": "brand_new_thing"})
    assert ev.type == "other"


# --- status mapping -----------------------------------------------------------

def final(**kw):
    return {"type": "result", "subtype": "success", "is_error": False, "result": "done", "num_turns": 1, **kw}


@pytest.mark.parametrize("fin,kw,expected", [
    (final(subtype="error_max_turns", is_error=True), {}, Status.out_of_turns),
    (final(subtype="error_max_budget_usd", is_error=True), {}, Status.over_budget),
    (final(), {"schema": {"type": "object"}}, Status.bad_answer),
    (final(structured_output={"summary": "x"}), {"schema": {"type": "object", "required": ["summary"]}}, Status.ok),
    (final(structured_output={"other": 1}), {"schema": {"type": "object", "required": ["summary"]}}, Status.bad_answer),
    (final(is_error=True, api_error_status=429, result="API Error: 429"), {}, Status.usage_limited),
    (final(is_error=True, result="Claude AI usage limit reached|1797631200"), {}, Status.usage_limited),
    (final(is_error=True, api_error_status=401, result="API Error: 401"), {}, Status.auth_error),
    (final(is_error=True, result="Invalid API key · Please run /login"), {}, Status.auth_error),
    (final(subtype="error_during_execution", is_error=True, result="boom"), {}, Status.infra_error),
    (final(), {}, Status.ok),
])
def test_classify(fin, kw, expected):
    args = dict(timed_out=False, stderr="", exit_code=0, schema=None) | kw
    assert classify(fin, **args)[0] == expected


def test_classify_without_result_event():
    base = dict(timed_out=False, exit_code=1, schema=None)
    assert classify(None, stderr="Not logged in · Please run /login", **base)[0] == Status.auth_error
    assert classify(None, stderr="segfault", **base)[0] == Status.infra_error
    assert classify(None, stderr="", **base, rate_rejected={"status": "rejected"})[0] == Status.usage_limited


def test_start_failure_is_infra_error(engine):
    res = engine.run(spec(), FakeExecutor(raise_on_start=FileNotFoundError("claude.exe")))
    assert res.status == Status.infra_error


def test_exit_without_result_is_infra_error(engine):
    res = engine.run(spec(), FakeExecutor(FakeProc(sample_lines("sample_claude_stream.jsonl")[:3])))
    assert res.status == Status.infra_error


# --- timeout and the kill sequence -------------------------------------------

def test_timeout_runs_kill_sequence_until_dead(engine):
    lines = sample_lines("sample_claude_worker_stream.jsonl")[:2]
    proc = FakeProc(lines, hang=True)  # only SIGKILL kills it
    res = engine.run(spec(timeout_s=1), FakeExecutor(proc))
    assert res.status == Status.timed_out
    assert proc.signals == [signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGKILL", 9)]
    assert not proc.is_alive()
    assert "still alive" not in (res.detail or "")


def test_timeout_stops_early_when_sigint_works(engine):
    proc = FakeProc([], hang=True, dies_on={signal.SIGINT})
    res = engine.run(spec(timeout_s=1), FakeExecutor(proc))
    assert res.status == Status.timed_out and proc.signals == [signal.SIGINT]


def test_permission_summary_never_skips(engine):
    p = engine.permission_summary(spec())
    assert p["mode"] == "dontAsk" and p["skip_permissions"] is False


def test_node_can_run_files_but_never_inline_code():
    from adapters.claude_cli import DENY
    for rule in ("Bash(node -e*)", "Bash(node * -e*)", "Bash(node --eval*)", "Bash(node -p*)", "Bash(node * --print*)",
                 "Bash(node -i*)", "Bash(node)", "Bash(node -)"):
        assert rule in DENY, rule
    assert not any(r in DENY for r in ("Bash(node *)", "Bash(node *.js*)"))  # running a file stays allowed
