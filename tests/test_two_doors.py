"""Hard rule 1: only adapters/claude_cli.py builds `claude` commands, only adapters/codex_cli.py
builds `codex` commands, and only sandbox/manager.py calls Docker. Also: the only process
starter for agents is the executor (sandbox/), never the kernel or adapters."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "var", "__pycache__", ".git", "reference"}

DOORS = {
    "claude": {"adapters/claude_cli.py"},
    "codex": {"adapters/codex_cli.py"},
    "docker": {"sandbox/manager.py"},
}
# A program name used as the first element of an argv list/tuple, as a shell string,
# or looked up on PATH.
PATTERNS = {
    name: [
        # a list/tuple literal starting with the program (not Literal[...] or f("..."))
        re.compile(rf"""(?<![\w\]])[\[(]\s*["']{name}(\.exe|\.cmd)?["']"""),
        re.compile(rf"""(system|popen|Popen|run|call|check_output|check_call|exec\w*)\(\s*f?["']{name}\b"""),
        re.compile(rf"""which\(\s*["']{name}"""),
    ]
    for name in ("claude", "codex", "docker")
}
# Naming the executable at all is only allowed in its door (tests may assert on it).
EXE_PATTERNS = {name: re.compile(rf"""\b{name}\.(exe|cmd)\b""") for name in ("claude", "codex", "docker")}
PATTERNS["docker"].append(re.compile(r"^\s*(import|from)\s+docker\b", re.M))


def py_files():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if SKIP_DIRS & set(rel.parts):
            continue
        yield rel.as_posix(), p.read_text(encoding="utf-8")


def test_only_the_doors_build_agent_or_docker_commands():
    offenders = []
    this = Path(__file__).relative_to(ROOT).as_posix()
    for rel, text in py_files():
        if rel == this:
            continue
        for name, pats in PATTERNS.items():
            if rel in DOORS[name]:
                continue
            pats = pats if rel.startswith("tests/") else [*pats, EXE_PATTERNS[name]]
            for pat in pats:
                for m in pat.finditer(text):
                    offenders.append(f"{rel}: {name}: {m.group(0)!r}")
    assert not offenders, "\n".join(offenders)


def test_scanner_catches_a_violation():
    sample = 'subprocess.run(["claude", "-p", "hi"])'
    assert any(p.search(sample) for p in PATTERNS["claude"])
    assert any(p.search('os.system("docker run x")') for p in PATTERNS["docker"])


def test_kernel_and_adapters_never_start_processes_directly():
    # Adapters build commands; the kernel orchestrates. Only sandbox/ starts agent processes.
    for rel, text in py_files():
        if rel.startswith(("adapters/", "kernel/runner.py")):
            assert "Popen(" not in text and "subprocess.run(" not in text.replace("list2cmdline", ""), rel


def test_ui_server_never_starts_processes():
    # The UI starts runs only via kernel.unit_runner (the same function `vsm run` uses).
    # ui/server/build.py may run npm to build the frontend; nothing else may spawn anything.
    for rel, text in py_files():
        if rel.startswith("ui/server/") and rel != "ui/server/build.py":
            assert "subprocess" not in text and "Popen(" not in text and "os.system" not in text, rel
