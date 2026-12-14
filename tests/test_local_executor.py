"""The real LocalExecutor: explicit env, stdin, and killing a whole process tree."""

import json
import sys
import textwrap
import time

from adapters.base import kill_sequence, read_lines_until
from sandbox.manager import LocalExecutor

# A child that spawns a grandchild, prints both PIDs, then both sleep forever.
TREE = textwrap.dedent("""
    import subprocess, sys, time
    g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    print("child", flush=True)
    time.sleep(600)
""")


def test_env_is_explicit_and_stripped(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-nope")
    monkeypatch.setenv("SOME_RANDOM_HOST_VAR", "x")
    ex = LocalExecutor()
    p = ex.start([sys.executable, "-c", "import os, json; print(json.dumps(dict(os.environ)))"],
                 {"ADAPTER_VAR": "1", "OPENAI_API_KEY": "sk-also-nope"}, str(tmp_path))
    env = json.loads("".join(p.lines()))
    p.wait(10)
    ex.close()
    assert env["ADAPTER_VAR"] == "1"
    assert "ANTHROPIC_API_KEY" not in env and "OPENAI_API_KEY" not in env
    assert "SOME_RANDOM_HOST_VAR" not in env  # not inherited


def test_stdin_reaches_process(tmp_path):
    ex = LocalExecutor()
    p = ex.start([sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"], {}, str(tmp_path),
                 stdin_text="hello ✓")
    assert list(p.lines()) == ["HELLO ✓"]
    assert p.wait(10) == 0
    assert not p.is_alive()
    ex.close()


def test_kill_sequence_kills_whole_tree(tmp_path):
    ex = LocalExecutor()
    p = ex.start([sys.executable, "-c", TREE], {}, str(tmp_path))
    got = []
    for line in read_lines_until(p, time.monotonic() + 15):
        got.append(line)
        break
    assert got == ["child"]
    time.sleep(0.5)  # let the grandchild start
    assert p.is_alive()
    assert kill_sequence(p, grace_s=1.0)
    assert not p.is_alive()  # grandchild included: is_alive counts the whole job
    ex.close()
