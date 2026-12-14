"""Sandbox file handling: links are never followed, and the diff never runs git (the agent
controls the work folder's .git config, hooks and ignore files)."""

import os
from pathlib import Path

import pytest

from sandbox.manager import LocalSandbox, _copy_tree, IGNORED_NAMES


@pytest.fixture
def sandbox(tmp_path):
    starter = tmp_path / "starter"
    starter.mkdir()
    (starter / "a.py").write_text("x = 1\n")
    sb = LocalSandbox("r1", root=tmp_path / "runs")
    sb.create()
    sb.setup(starter)
    yield sb
    sb.delete()


def test_hard_links_and_symlinks_are_not_copied(sandbox, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOKEN")
    os.link(secret, sandbox.work / "hard.txt")
    try:
        os.symlink(secret, sandbox.work / "soft.txt")
        has_symlink = True
    except OSError:  # Windows without developer mode can't make symlinks
        has_symlink = False
    stats = sandbox.freeze(tmp_path / "out")
    final = tmp_path / "out" / "final"
    assert not (final / "hard.txt").exists() and not (final / "soft.txt").exists()
    assert "hard.txt" in stats["links_skipped"] and (not has_symlink or "soft.txt" in stats["links_skipped"])
    assert "TOKEN" not in (tmp_path / "out" / "diff.patch").read_text()


def test_diff_is_computed_without_git_and_ignores_gitignore(sandbox, tmp_path):
    (sandbox.work / "a.py").write_text("x = 2\n")
    (sandbox.work / "hidden.py").write_text("evil = True\n")
    (sandbox.work / ".gitignore").write_text("hidden.py\n")
    (sandbox.work / ".gitattributes").write_text("a.py -diff\n")
    marker = tmp_path / "hook-ran"
    # an fsmonitor hook would run on the kernel's `git add` if the kernel still used git
    with open(sandbox.work / ".git" / "config", "a") as f:
        f.write(f"[core]\n\tfsmonitor = cmd /c echo x > {marker}\n")
    patch, stats, paths = sandbox.diff()
    assert set(paths) == {"a.py", "hidden.py", ".gitignore", ".gitattributes"}
    assert "+evil = True" in patch and "-x = 1" in patch and "+x = 2" in patch
    assert not marker.exists()
    assert stats["files_changed"] == 4


def test_deleted_and_binary_files_show_in_the_diff(sandbox):
    (sandbox.work / "a.py").unlink()
    (sandbox.work / "img.bin").write_bytes(b"\0\1\2")
    patch, stats, paths = sandbox.diff()
    assert paths == ["a.py", "img.bin"] and "deleted file" in patch and "Binary files" in patch
