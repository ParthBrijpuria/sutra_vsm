"""Sandbox manager: the only module that knows how agent processes are hosted.

Stage 0a hosts runs locally (docs/stage0_plan.md, changes #1, #4, #5, #9):
  - LocalSandbox: a fresh temp folder per run, a separate folder for checks.
  - LocalExecutor: starts processes with an explicit minimal environment inside a
    Windows Job Object (process-group on POSIX), so a timeout kills the whole tree.
A DockerExecutor (and the only `docker` calls in the project) will live here later.
"""

from __future__ import annotations

import collections
import json
import os
import shutil
import signal as _signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from adapters.base import FORBIDDEN_ENV, clean_env

IS_WINDOWS = os.name == "nt"

# Agent-config files a task folder must never contain and an agent must not plant (rule 3).
CONFIG_NAMES = {".claude", ".codex", ".mcp.json", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"}
# Noise we never freeze or diff.
IGNORED_NAMES = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}

# OS variables a Windows process needs to function at all. Everything else is dropped.
_WINDOWS_BASE_VARS = (
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "OS",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "USERNAME", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "TEMP", "TMP",
)
_POSIX_BASE_VARS = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SHELL")


@dataclass
class Limits:
    timeout_s: int = 900  # wall clock; enforced by the adapter's kill sequence
    memory_mb: int = 4096  # whole process tree (job object); ignored on POSIX for now
    max_processes: int = 64
    cpus: float | None = None  # TODO: needs Docker (or job CPU rate control)

    def as_dict(self) -> dict:
        return {"timeout_s": self.timeout_s, "memory_mb": self.memory_mb,
                "max_processes": self.max_processes, "cpus": self.cpus, "enforced_by": "job_object" if IS_WINDOWS else "process_group"}


def tool_path_dirs() -> list[str]:
    """Directories the agent's Bash/python calls may find programs in."""
    dirs = [str(Path(sys.executable).parent)]  # python + pytest from the kernel's venv
    git = shutil.which("git")
    if git:
        dirs.append(str(Path(git).parent))
    node = shutil.which("node")  # optional: lets tests run a web page's JavaScript
    if node:
        dirs.append(str(Path(node).parent))
    if IS_WINDOWS:
        dirs.append(os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32"))
    else:
        dirs += ["/usr/local/bin", "/usr/bin", "/bin"]
    return list(dict.fromkeys(dirs))


AGENT_PYTEST = "pytest==9.2.0"  # same pytest as the kernel's venv
_agent_python_lock = threading.Lock()


def _shared_base_python() -> Path | None:
    """A Python that other local users (Codex's sandbox users) may execute: not one under the profile."""
    explicit = os.environ.get("VSM_AGENT_PYTHON_BASE")
    if explicit:
        return Path(explicit)
    profile = Path(os.environ.get("USERPROFILE", Path.home())).resolve()
    for cand in [shutil.which("python"), *Path("C:/").glob("Python3*/python.exe")]:
        if cand and profile not in Path(cand).resolve().parents and "WindowsApps" not in str(cand):
            return Path(cand)
    return None


def agent_python_scripts(root: Path | None = None) -> str | None:
    """Scripts dir of a venv the Codex sandbox user can run (python + pytest), created once.

    The kernel's own venv is a uv trampoline into %APPDATA%, which a different Windows user
    can't execute. This venv lives under %TEMP%/vsm-runs (readable by the sandbox users, not
    writable inside the sandbox) and is built from a Python outside the user profile.
    Returns None where it isn't needed (non-Windows) or can't be built.
    """
    if not IS_WINDOWS:
        return None
    root = root or Path(tempfile.gettempdir()) / "vsm-runs" / "_agent-python"
    scripts = root / "Scripts"
    with _agent_python_lock:
        if (scripts / "python.exe").exists() and (root / "vsm-ready").exists():
            return str(scripts)
        base = _shared_base_python()
        if base is None:
            return None
        _rmtree(root)
        env = {k: v for k, v in os.environ.items() if k.upper() not in FORBIDDEN_ENV}
        subprocess.run([str(base), "-m", "venv", str(root)], check=True, capture_output=True, env=env)
        subprocess.run([str(scripts / "python.exe"), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                        AGENT_PYTEST], check=True, capture_output=True, env=env)
        (root / "vsm-ready").write_text(f"{base}\n{AGENT_PYTEST}\n", encoding="utf-8")
        return str(scripts)


def base_env() -> dict[str, str]:
    names = _WINDOWS_BASE_VARS if IS_WINDOWS else _POSIX_BASE_VARS
    env = {k: os.environ[k] for k in names if k in os.environ}
    env["PATH"] = os.pathsep.join(tool_path_dirs())
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # keeps __pycache__ out of diffs
    return env


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

class LocalProc:
    def __init__(self, popen: subprocess.Popen, job, stdin_text: str | None):
        self.popen = popen
        self.job = job
        self._stderr = collections.deque(maxlen=64)
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        threading.Thread(target=self._feed_stdin, args=(stdin_text,), daemon=True).start()

    def _feed_stdin(self, text: str | None) -> None:
        try:
            if text:
                self.popen.stdin.write(text.encode("utf-8"))
            self.popen.stdin.close()
        except OSError:
            pass  # process died early; the adapter will see EOF and classify it

    def _drain_stderr(self) -> None:
        for chunk in iter(lambda: self.popen.stderr.read1(4096), b""):
            self._stderr.append(chunk)

    def lines(self) -> Iterator[str]:
        for raw in self.popen.stdout:
            yield raw.decode("utf-8", errors="replace").rstrip("\r\n")

    def stderr_tail(self) -> str:
        return b"".join(self._stderr).decode("utf-8", errors="replace")[-8192:]

    def signal(self, sig: int) -> None:
        if not IS_WINDOWS:
            os.killpg(self.popen.pid, sig)
            return
        if sig == _signal.SIGINT:
            # Needs a shared console; best effort only (the next steps are hard kills).
            os.kill(self.popen.pid, _signal.CTRL_BREAK_EVENT)
        elif sig == _signal.SIGTERM:
            subprocess.run(["taskkill", "/T", "/PID", str(self.popen.pid)], capture_output=True)
        else:  # SIGKILL: the whole job, including orphaned grandchildren
            self.job.terminate(1)

    def wait(self, timeout_s: float) -> int | None:
        try:
            return self.popen.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return None

    def is_alive(self) -> bool:
        if IS_WINDOWS:
            if self.popen.poll() is None:
                return True
            # The job's count of live processes can trail the last exit by a moment (seen on CI's
            # venv launcher): give it a short settle before calling the tree alive.
            end = time.monotonic() + 0.5
            while self.job.active_processes() > 0:
                if time.monotonic() >= end:
                    return True
                time.sleep(0.02)
            return False
        try:
            os.killpg(self.popen.pid, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False


_EXECUTOR_LOCK = threading.Lock()


class LocalExecutor:
    """Runs commands on this machine with an explicit environment (never inherited)."""

    def __init__(self, limits: Limits | None = None):
        self.limits = limits or Limits()
        self._jobs: list = []
        self._procs: list = []  # Stage 3: so a cancelled unit's running processes can be killed
        self._jobs_lock = threading.Lock()  # Stage 2: several workers start processes at once
        self._start_lock = threading.Lock()
        self._stopped = False

    def start(self, argv: list[str], env: dict[str, str], cwd: str, stdin_text: str | None = None) -> LocalProc:
        with self._start_lock:
            if self._stopped:
                raise OSError("unit executor was cancelled")
            return self._start(argv, env, cwd, stdin_text)

    def _start(self, argv: list[str], env: dict[str, str], cwd: str, stdin_text: str | None) -> LocalProc:
        full_env = clean_env({**base_env(), **env})
        assert not any(k.upper() in FORBIDDEN_ENV for k in full_env)
        if IS_WINDOWS:
            from sandbox.winjob import Job
            job = Job(memory_mb=self.limits.memory_mb, max_processes=self.limits.max_processes)
            with self._jobs_lock:
                self._jobs.append(job)
            # Start suspended so the job holds the process before it can spawn anything.
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x00000004  # CREATE_SUSPENDED
            popen = subprocess.Popen(argv, cwd=cwd, env=full_env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
            try:
                job.assign(popen.pid)
            finally:
                import ctypes
                ctypes.WinDLL("ntdll").NtResumeProcess(int(popen._handle))
        else:
            job = None
            popen = subprocess.Popen(argv, cwd=cwd, env=full_env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        proc = LocalProc(popen, job, stdin_text)
        with self._jobs_lock:
            self._procs = [p for p in self._procs if p.popen.poll() is None] + [proc]
        return proc

    def kill_all(self) -> int:
        """Refuse new starts and hard-kill every process this executor started that is still running (a
        cancelled child's in-flight agent call and whatever it spawned). Returns how many."""
        with self._start_lock:
            self._stopped = True
        with self._jobs_lock:
            procs = [p for p in self._procs if p.popen.poll() is None]
        for p in procs:
            try:
                p.signal(_signal.SIGKILL if hasattr(_signal, "SIGKILL") else 9)
            except (OSError, ProcessLookupError):
                pass
        return len(procs)

    def close(self) -> None:
        with self._jobs_lock:
            jobs, self._jobs = self._jobs, []
        for job in jobs:
            job.terminate(1)
            job.close()


# ---------------------------------------------------------------------------
# Sandbox lifecycle: create, set up, exec, freeze, check, delete
# ---------------------------------------------------------------------------

def _git(cwd: Path, *args: str, check: bool = True) -> str:
    # Our own identity and no signing: the user's git config must not affect the sandbox repo.
    cmd = ["git", "-c", "user.name=vsm-kernel", "-c", "user.email=vsm@localhost",
           "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args]
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout


def _rmtree(path: Path) -> list[str]:
    """Delete a tree; return what couldn't be deleted instead of failing.

    Leftovers happen with Codex on Windows: folders its sandbox user made with tempfile.mkdtemp
    carry an owner-only ACL, so we can neither list nor delete them.
    """
    left: list[str] = []

    def onerror(func, p, _exc):  # git object files are read-only on Windows
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            left.append(str(p))
    if path.exists():
        shutil.rmtree(path, onerror=onerror)
    # Report only the topmost unreadable paths (their parents fail to delete as a consequence).
    left = list(dict.fromkeys(left))
    return [p for p in left if not any(q != p and q.startswith(p + os.sep) for q in left)]


def _is_link(p: Path) -> bool:
    """Symlinks, Windows junctions and hard links are never followed or copied: a link the
    agent planted could otherwise pull a file from outside the run (a credential, say) into
    the frozen output, the hosted deliverable or a diff."""
    try:
        if p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()):
            return True
        st = p.stat(follow_symlinks=False)
        return stat.S_ISREG(st.st_mode) and st.st_nlink > 1
    except OSError:
        return True


def _copy_tree(src: Path, dst: Path, skip: set[str], _rel: str = "") -> list[str]:
    """Copy real files and folders only. Returns the links that were skipped (relative paths)."""
    skipped: list[str] = []
    dst.mkdir(parents=True, exist_ok=True)
    for entry in sorted(Path(src).iterdir(), key=lambda q: q.name):
        if entry.name in skip:
            continue
        rel = f"{_rel}{entry.name}"
        if _is_link(entry):
            skipped.append(rel)
        elif entry.is_dir():
            skipped += _copy_tree(entry, dst / entry.name, skip, rel + "/")
        elif entry.is_file():
            shutil.copy2(entry, dst / entry.name, follow_symlinks=False)
    return skipped


def snapshot_files(root: Path, skip: set[str] = IGNORED_NAMES) -> dict[str, bytes]:
    """{relative path: bytes} of the real files under root (links skipped, see _is_link)."""
    out: dict[str, bytes] = {}
    if not Path(root).is_dir():
        return out

    def walk(d: Path, rel: str) -> None:
        for e in sorted(d.iterdir(), key=lambda q: q.name):
            if e.name in skip or _is_link(e):
                continue
            if e.is_dir():
                walk(e, f"{rel}{e.name}/")
            elif e.is_file():
                out[f"{rel}{e.name}"] = e.read_bytes()
    walk(Path(root), "")
    return out


def _text(b: bytes) -> list[str] | None:
    if b"\0" in b[:8000]:
        return None
    try:
        return b.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None


def diff_snapshots(before: dict[str, bytes], after: dict[str, bytes]) -> tuple[str, dict, list[str]]:
    """A git-style patch computed in Python. The kernel never runs git on agent-touched
    folders: the agent controls .git/config (hooks, fsmonitor, filters) and .gitignore /
    .gitattributes, which could run commands as the kernel or hide files from the review."""
    import difflib
    parts: list[str] = []
    added = deleted = 0
    paths = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    for p in paths:
        a, b = before.get(p), after.get(p)
        head = f"diff --git a/{p} b/{p}\n" + ("new file\n" if a is None else "deleted file\n" if b is None else "")
        la, lb = _text(a or b""), _text(b or b"")
        if la is None or lb is None:
            parts.append(head + f"Binary files {'/dev/null' if a is None else 'a/' + p} and "
                                f"{'/dev/null' if b is None else 'b/' + p} differ\n")
            continue
        lines = list(difflib.unified_diff(la, lb, "/dev/null" if a is None else f"a/{p}",
                                          "/dev/null" if b is None else f"b/{p}", n=3))
        for ln in lines[2:]:
            if ln.startswith("+"):
                added += 1
            elif ln.startswith("-"):
                deleted += 1
        parts.append(head + "".join(ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n"
                                    for ln in lines))
    return "".join(parts), {"files_changed": len(paths), "lines_added": added, "lines_deleted": deleted}, paths


def find_config_files(root: Path) -> list[str]:
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in list(dirnames) + filenames:
            if name in CONFIG_NAMES:
                hits.append(str((Path(dirpath) / name).relative_to(root)).replace("\\", "/"))
    return sorted(hits)


@dataclass
class LocalSandbox:
    run_id: str
    root: Path = field(default_factory=lambda: Path(tempfile.gettempdir()) / "vsm-runs")
    limits: Limits = field(default_factory=Limits)

    def __post_init__(self):
        self.base = Path(self.root) / self.run_id
        self.work = self.base / "work"
        self.check_dir = self.base / "check"
        self._executor: LocalExecutor | None = None
        self.start_commit: str | None = None
        self.start_files: dict[str, bytes] = {}
        self.skipped_links: list[str] = []  # links never copied (see _is_link), for the log

    # 1. create
    def create(self) -> dict:
        if self.base.exists():
            raise RuntimeError(f"sandbox {self.base} already exists")
        self.work.mkdir(parents=True)
        return {"kind": "local", "workdir": str(self.work), "limits": self.limits.as_dict()}

    # 2. set up
    def setup(self, starter: Path) -> str:
        if starter.exists():
            self.skipped_links += _copy_tree(starter, self.work, IGNORED_NAMES)
        # What the diff is measured against, held by the kernel (not in a folder the agent can
        # reach, and not in git, which the agent controls once it starts).
        self.start_files = snapshot_files(self.work)
        # A git repo for the agent's own use (status/diff/commit). The kernel runs git only here,
        # before the agent has touched anything.
        _git(self.work, "init", "-q", "-b", "main")
        (self.work / ".git" / "info").mkdir(parents=True, exist_ok=True)
        (self.work / ".git" / "info" / "exclude").write_text("__pycache__/\n.pytest_cache/\n*.pyc\n")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-q", "--allow-empty", "-m", "start")
        self.start_commit = _git(self.work, "rev-parse", "HEAD").strip()
        return self.start_commit

    # 3. exec
    def executor(self) -> LocalExecutor:
        with _EXECUTOR_LOCK:  # parallel workers share one executor; make it exactly once
            if self._executor is None:
                self._executor = LocalExecutor(self.limits)
            return self._executor

    # rule 3: config files the agent wrote
    def config_files(self) -> list[str]:
        return find_config_files(self.work)

    def remove_config_files(self) -> list[str]:
        found = self.config_files()
        for rel in found:
            p = self.work / rel
            _rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        return found

    def diff(self) -> tuple[str, dict, list[str]]:
        """(patch, stats, changed paths) of the work folder against the starting files."""
        return diff_snapshots(self.start_files, snapshot_files(self.work))

    # 4. freeze
    def freeze(self, out_dir: Path) -> dict:
        final = out_dir / "final"
        _rmtree(final)
        self.skipped_links += _copy_tree(self.work, final, IGNORED_NAMES)
        patch, stats, _paths = self.diff()
        stats["links_skipped"] = sorted(set(self.skipped_links))
        (out_dir / "diff.patch").write_text(patch, encoding="utf-8")
        return stats

    # Stage 1: a clean copy of the current work for the auditor / reviewer (never the work folder)
    def copy_work(self, name: str) -> Path:
        dest = self.base / name
        _rmtree(dest)
        self.skipped_links += _copy_tree(self.work, dest, IGNORED_NAMES)
        return dest

    # Stage 1: a worker paused to ask a human. Keep its files in the run folder, and put them
    # back (replacing the starter) when the unit continues; the diff is still against 'start'.
    def save_work(self, dest: Path) -> None:
        _rmtree(dest)
        self.skipped_links += _copy_tree(self.work, dest, IGNORED_NAMES)

    def restore_work(self, src: Path) -> None:
        for p in self.work.iterdir():
            if p.name != ".git":
                p.unlink() if _is_link(p) or not p.is_dir() else _rmtree(p)
        _copy_tree(src, self.work, IGNORED_NAMES)

    # 5. check: a separate copy that the agent never touched, plus the tests
    def check(self, final_dir: Path, acceptance_dir: Path, out_dir: Path, timeout_s: int = 300) -> dict:
        _rmtree(self.check_dir)
        _copy_tree(final_dir, self.check_dir, IGNORED_NAMES)  # final/ already holds no links
        _rmtree(self.check_dir / "acceptance_tests")  # the agent can't pre-plant tests
        shutil.copytree(acceptance_dir, self.check_dir / "acceptance_tests")
        result = isolated_pytest(self.check_dir, ["acceptance_tests"], self.base, skip={"acceptance_tests"},
                                 timeout_s=timeout_s)
        (out_dir / "tests.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result

    # 6. delete
    def delete(self) -> list[str]:
        """Remove the run folder. Returns paths that couldn't be removed (normally none)."""
        if self._executor:
            self._executor.close()
        return _rmtree(self.base)


def run_jailed(argv: list[str], cwd: Path, timeout_s: float, *, env: dict[str, str] | None = None,
               limits: Limits | None = None) -> tuple[int | None, str]:
    """Run a check command (tests, imports) the way agents run: inside a Job Object with
    memory/process caps and the minimal environment, and kill the whole tree afterwards, so
    agent code under test can't outlive the check or see the kernel's environment.
    Returns (exit code or None on timeout, combined output tail)."""
    ex = LocalExecutor(limits or Limits(timeout_s=int(timeout_s)))
    out: collections.deque[str] = collections.deque(maxlen=4000)
    try:
        proc = ex.start(argv, env or {}, str(cwd))
        reader = threading.Thread(target=lambda: out.extend(proc.lines()), daemon=True)
        reader.start()
        code = proc.wait(timeout_s)
        if code is None:
            proc.signal(getattr(_signal, "SIGKILL", 9))  # the whole job/process group
        reader.join(5)
        return code, ("\n".join(out))[-20000:] + "\n" + proc.stderr_tail()[-5000:]
    finally:
        ex.close()


def safe_pytest(copy_dir: Path, targets: list[str], scratch: Path, *, timeout_s: int = 300,
                name: str = "pytest", plugins: list[str] | None = None, extra_args: list[str] | None = None,
                env: dict[str, str] | None = None, pythonpath: list[Path] | None = None) -> dict:
    """Run pytest on a copy of agent-written code so that nothing in the copy can change HOW
    pytest runs (Stage 1, step 0):
      -I            isolated mode: the current folder is NOT on sys.path, PYTHON* vars and the
                    user site are ignored -> an agent-written pytest.py / sitecustomize.py can't
                    shadow the real ones;
      -c <our ini>  our config, outside the copy (agent pytest.ini/pyproject/setup.cfg ignored);
                    it puts the copy on sys.path only after pytest itself has been imported;
      --noconftest  agent-written conftest.py files are never loaded.
    Known gap (docs/stage1_plan.md #6): the code under test still runs in pytest's process.
    """
    scratch.mkdir(parents=True, exist_ok=True)
    ini = scratch / f"{name}_check.ini"
    paths = [Path(copy_dir)] if pythonpath is None else pythonpath
    ini.write_text("[pytest]\naddopts =\npythonpath = " + " ".join(p.as_posix() for p in paths) + "\n",
                   encoding="utf-8")
    junit = scratch / f"{name}_junit.xml"
    junit.unlink(missing_ok=True)
    cmd = [sys.executable, "-I", "-m", "pytest", *targets, "-q", "-p", "no:cacheprovider",
           "--noconftest", "-c", str(ini), "--rootdir", str(copy_dir), f"--junitxml={junit}",
           *[a for p in (plugins or []) for a in ("-p", p)], *(extra_args or [])]
    started = time.monotonic()
    # Only the plugins we name (-p) load: nothing installed in the kernel's venv (xdist, testmon,
    # whatever comes next) runs inside a check of agent code.
    exit_code, output = run_jailed(cmd, copy_dir, timeout_s, env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", **(env or {})})
    if exit_code is None:
        output = f"{name} timed out\n" + output
    return {"exit_code": exit_code, "duration_s": round(time.monotonic() - started, 2),
            **_parse_junit(junit), "output_tail": output[-4000:]}


JS_TEST_SUFFIXES = (".test.mjs", ".test.js")


def js_test_files(copy_dir: Path) -> list[str]:
    """The project's JavaScript tests, as `node --test` would run them: *.test.mjs, *.test.js and
    .mjs files under a test/ or tests/ folder. Relative POSIX paths, sorted; node_modules skipped."""
    root = Path(copy_dir)
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if not p.is_file() or any(part in IGNORED_NAMES or part == "node_modules" for part in rel.parts):
            continue
        name = p.name
        if name.endswith(JS_TEST_SUFFIXES) or (name.endswith(".mjs") and any(x in ("test", "tests")
                                                                             for x in rel.parts[:-1])):
            out.append(rel.as_posix())
    return sorted(out)


def node_path() -> str | None:
    return shutil.which("node", path=os.pathsep.join(tool_path_dirs()))


def safe_node_test(copy_dir: Path, files: list[str], scratch: Path, *, timeout_s: int = 300,
                   name: str = "node") -> dict:
    """Run `node --test` on a copy of agent-written code, the way safe_pytest runs pytest:
      - jailed (job object, process caps, timeout) with the minimal environment: no NODE_OPTIONS,
        NODE_PATH or npm config from the kernel's environment reach it;
      - the test files are named explicitly (no discovery, no package.json "scripts", no npm);
      - results come from node's junit reporter, written OUTSIDE the copy (in `scratch`), and are
        checked against node's exit code (`consistent`): if they disagree nothing counts as passed.
    Returns the safe_pytest shape: {exit_code, total, passed, failed, errors, skipped, cases, output_tail}
    plus `node_missing` (True when node isn't installed: nothing ran, the caller must fail the check)."""
    empty = {"exit_code": None, "duration_s": 0.0, "total": 0, "passed": 0, "failed": 0, "errors": 0,
             "skipped": 0, "cases": []}
    node = node_path()
    if node is None:
        return {**empty, "node_missing": True, "output_tail": "node is not installed: the JavaScript tests can't run"}
    scratch.mkdir(parents=True, exist_ok=True)
    junit = scratch / f"{name}_junit.xml"
    junit.unlink(missing_ok=True)
    cmd = [node, "--test", "--test-timeout=60000", "--test-reporter=junit", f"--test-reporter-destination={junit}",
           "--test-reporter=spec", "--test-reporter-destination=stdout", *files]
    started = time.monotonic()
    exit_code, output = run_jailed(cmd, copy_dir, timeout_s, env={"NODE_ENV": "test", "NO_COLOR": "1"})
    if exit_code is None:
        output = f"{name} timed out\n" + output
    try:
        counts = _parse_node_junit(junit, Path(copy_dir), only_file=files[0] if len(files) == 1 else "")
    except ET.ParseError:
        counts = {k: v for k, v in empty.items() if k not in ("exit_code", "duration_s")}
    r = {"exit_code": exit_code, "duration_s": round(time.monotonic() - started, 2), **counts,
         "node_missing": False, "output_tail": output[-4000:]}
    return consistent(r) if r["total"] or exit_code != 0 else r


def _parse_node_junit(path: Path, root: Path, only_file: str = "") -> dict:
    """node's junit: <testcase name classname file> nested in <testsuite>s (a describe block). A case
    is named "<file relative to the copy>::<suite> > <test name>", so a done check's id in the test
    name (dc3) is matched like pytest's test_dc3_... node 22 writes no `file` attribute: with one
    test file named, every case is from it (`only_file`)."""
    counts = {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "cases": []}
    if not path.exists():
        return counts

    def walk(el, trail: list[str]) -> None:
        for child in el:
            if child.tag == "testsuite":
                walk(child, [*trail, child.get("name") or ""])
            elif child.tag == "testcase":
                outcome, message = "passed", ""
                for tag in ("failure", "error", "skipped"):
                    sub = child.find(tag)
                    if sub is not None:
                        outcome = {"failure": "failed", "error": "errors", "skipped": "skipped"}[tag]
                        message = (sub.get("message") or "")[:300]
                        break
                if outcome == "passed" and child.get("failure"):
                    outcome, message = "failed", child.get("failure")[:300]
                f = child.get("file") or ""
                if not f and only_file:
                    f = str(root / only_file)
                try:
                    f = Path(f).resolve().relative_to(root.resolve()).as_posix()
                except (ValueError, OSError):
                    f = Path(f).name
                counts["total"] += 1
                counts[outcome] += 1
                counts["cases"].append({"name": f"{f}::" + " > ".join([*filter(None, trail), child.get("name") or ""]),
                                        "outcome": "error" if outcome == "errors" else outcome, "message": message})
    walk(ET.parse(path).getroot(), [])
    return counts


def isolated_pytest(folder: Path, targets: list[str], scratch: Path, *, skip: set[str],
                    timeout_s: int = 300, name: str = "hidden") -> dict:
    """safe_pytest for tests WE trust (hidden acceptance tests): they run in a pytest process
    that never imports the agent's code. Imports of the agent's modules are proxied to a
    separate host process (sandbox/isolate.py), so that code can't touch pytest or its results."""
    plugin_dir = scratch / f"{name}_plugin"
    _rmtree(plugin_dir)
    plugin_dir.mkdir(parents=True)
    shutil.copy2(Path(__file__).with_name("isolate.py"), plugin_dir / "vsm_isolate.py")
    shutil.copy2(Path(__file__).with_name("winjob.py"), plugin_dir / "vsm_winjob.py")
    r = safe_pytest(folder, targets, scratch, timeout_s=timeout_s, name=name, plugins=["vsm_isolate"],
                    pythonpath=[plugin_dir], extra_args=["--import-mode=importlib"],
                    env={"VSM_ISOLATE_FOLDER": str(folder), "VSM_ISOLATE_SKIP": ",".join(sorted(skip))})
    return consistent(r)


def consistent(r: dict) -> dict:
    """pytest's exit code comes from its own state, which the agent's code can't reach; the junit
    file is just a file. If they disagree, believe the exit code and count nothing as passed."""
    bad = r["failed"] + r["errors"]
    ok_exit = r["exit_code"] == 0
    if r["exit_code"] is None or ok_exit != (bad == 0 and r["total"] > 0):
        r = {**r, "passed": 0, "errors": max(r["total"] - r["failed"], 1), "inconsistent": True,
             "output_tail": "results file and pytest's exit code disagree (or no exit code): "
                            "counted as failed\n" + r["output_tail"]}
    return r


def import_check(copy_dir: Path, modules: list[str], timeout_s: int = 60) -> dict[str, str | None]:
    """Import each module from a clean copy, isolated (-I) like safe_pytest. None = imported OK."""
    out: dict[str, str | None] = {}
    for mod in modules:
        code = f"import sys; sys.path.insert(0, {str(copy_dir)!r}); import {mod}"
        rc, output = run_jailed([sys.executable, "-I", "-c", code], copy_dir, timeout_s)
        out[mod] = None if rc == 0 else "import timed out" if rc is None else \
            (output.strip().splitlines() or ["failed"])[-1][:300]
    return out


def _parse_junit(path: Path) -> dict:
    counts = {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "cases": []}
    if not path.exists():
        return counts
    for case in ET.parse(path).getroot().iter("testcase"):
        outcome = "passed"
        message = ""
        for tag in ("failure", "error", "skipped"):
            el = case.find(tag)
            if el is not None:
                outcome = {"failure": "failed", "error": "errors", "skipped": "skipped"}[tag]
                message = (el.get("message") or "")[:300]
                break
        counts["total"] += 1
        counts[outcome] += 1
        counts["cases"].append({"name": f"{case.get('classname')}::{case.get('name')}",
                                "outcome": "error" if outcome == "errors" else outcome, "message": message})
    return counts
