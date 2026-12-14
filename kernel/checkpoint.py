"""Stage 5, step 1: checkpoints. A unit is paused at a safe point: no new engine call starts for
it or its descendants (calls wait, nothing is killed, as with the Stage 4 human pause), and the
pause returns once the calls already running have finished. Its state is saved (task graph,
workspace manifest, ledger, registry version); resume checks that nothing was lost and lets
the waiting calls go.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import Counter
from contextlib import ExitStack, contextmanager
from functools import wraps
from typing import TYPE_CHECKING

from kernel.tree import tree_of

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

def at_safe_point(context=lambda ctx: ctx):
    """Count a kernel operation that does not start an engine call."""
    def decorate(fn):
        @wraps(fn)
        def run(owner, *args, **kwargs):
            with safe_point(context(owner)):
                return fn(owner, *args, **kwargs)
        return run
    return decorate


@contextmanager
def safe_point(ctx: Ctx, *, finishing=False):
    st = _state(tree_of(ctx))
    with st["cond"]:
        while not _call_ready(ctx, finishing=finishing):
            st["cond"].wait(0.5)
        st["inflight"][ctx.unit_id] += 1
    try:
        yield
    finally:
        call_done(ctx)


def _state(tree) -> dict:
    with tree._lock:
        st = tree.extra.get("checkpoints")
        if st is None:
            st = tree.extra["checkpoints"] = {"paused": {}, "paused_self": {}, "inflight": Counter(), "n": 0,
                                              "cond": threading.Condition(tree._lock)}
        return st


def _subtree(tree, unit_id: str, uid: str) -> bool:
    return unit_id in tree.path(uid)


def is_paused(ctx: Ctx) -> bool:
    tree = tree_of(ctx)
    st = _state(tree)
    paused = st["paused"]
    return ctx.unit_id in st["paused_self"] or any(u in paused for u in tree.path(ctx.unit_id))


def wait_until_resumed(ctx: Ctx) -> None:
    from kernel.alarms import pending
    tree = tree_of(ctx)
    st = _state(tree)
    with st["cond"]:
        while not ctx.cancel.is_set() and not pending(ctx) and (
            is_paused(ctx) or ctx.unit_id in tree.extra.get("reviewing_retirements", ())
        ):
            st["cond"].wait(0.5)


def wait_for_call(ctx: Ctx) -> None:
    st = _state(tree_of(ctx))
    with st["cond"]:
        while not _call_ready(ctx):
            st["cond"].wait(0.5)


def release_retirements(tree, units) -> None:
    st = _state(tree)
    with st["cond"]:
        tree.extra.setdefault("reviewing_retirements", set()).difference_update(units)
        st["cond"].notify_all()


def _call_ready(ctx: Ctx, *, finishing=False) -> bool:
    tree = tree_of(ctx)
    if not finishing or ctx.cancel.is_set():
        ctx._check_call_allowed()
    if is_paused(ctx) or ctx.unit_id in tree.extra.get("reviewing_retirements", ()):
        return False
    if ctx.unit_id in tree.extra.get("retired_units", ()):
        from kernel.unit import UnitStatus
        from kernel.unit_runner import UnitStop
        raise UnitStop(UnitStatus.cancelled, "unit merged at a checkpoint")
    return True


def admit_call(ctx: Ctx) -> bool:
    """With the tree lock held, recheck admission and count an operation that can start now."""
    if not _call_ready(ctx):
        return False
    _state(tree_of(ctx))["inflight"][ctx.unit_id] += 1
    return True


def call_done(ctx: Ctx) -> None:
    st = _state(tree_of(ctx))
    with st["cond"]:
        st["inflight"][ctx.unit_id] -= 1
        st["cond"].notify_all()


def manifest(ctx: Ctx) -> dict[str, str]:
    from sandbox.manager import snapshot_files
    return {p: hashlib.sha256(b).hexdigest() for p, b in snapshot_files(ctx.sandbox.work).items()}


def save(ctx: Ctx) -> dict:
    """The unit's state at a safe point, written to run_dir/checkpoints/."""
    tree = tree_of(ctx)
    st = _state(tree)
    root = tree.live.get(tree.root_id, ctx)
    folder = root.run_dir / "checkpoints"
    with st["cond"]:
        st["n"] += 1
        while (folder / f"{ctx.unit_id}-{st['n']}.json").exists():  # a resumed run keeps the earlier ones
            st["n"] += 1
        n = st["n"]
    d = getattr(ctx, "delegation", None)
    org = getattr(ctx, "org", None)
    reg = getattr(org, "registry", None) if org is not None else None
    data = {"unit_id": ctx.unit_id, "n": n,
            "taskgraph": d.tg.to_json() if d is not None and getattr(d, "tg", None) is not None else None,
            "workspace": manifest(ctx), "ledger": ctx.ledger.summary(),
            "reserved_usd": round(sum(r["usd"] or 0 for r in ctx.ledger.reserved.values()), 6)
            if isinstance(ctx.ledger.reserved, dict) else None,
            "registry_version": reg.version if reg is not None else None}
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ctx.unit_id}-{n}.json"
    contents = json.dumps(data, indent=2, default=str).encode("utf-8")
    watches = [w for w in (root.box_watch, getattr(root.org, "watch", None),
                           getattr(root.delegation, "watch", None)) if w is not None]
    with ExitStack() as stack:
        for watch in watches:
            stack.enter_context(watch.lock)
            watch.kernel_files[f"checkpoints/{path.name}"] = lambda f: f.is_file() and f.read_bytes() == contents
        path.write_bytes(contents)
    data["path"] = str(path)
    return data


def pause(ctx: Ctx, reason: str, *, timeout_s: float = 600.0, subtree: bool = True) -> dict | None:
    """Pause `ctx`'s unit (and its descendants) at a safe point and save its state. None when the
    calls already running didn't finish within `timeout_s` (the pause is lifted again).
    `subtree=False` pauses the unit's own calls only: its children keep running (audit M2: a merge
    into the parent pauses the merged unit and the parent, not every sibling)."""
    tree = tree_of(ctx)
    st = _state(tree)
    uid = ctx.unit_id
    held = st["paused"] if subtree else st["paused_self"]
    with st["cond"]:
        held[uid] = reason
        safe = st["cond"].wait_for(
            lambda: sum(n for u, n in st["inflight"].items()
                        if (_subtree(tree, uid, u) if subtree else u == uid)) == 0, timeout_s)
        if not safe:
            held.pop(uid, None)
            st["cond"].notify_all()
    if not safe:
        ctx.log.ours("unit_paused", f"{uid}: no safe point within {timeout_s:.0f}s; not paused", unit_id=uid,
                     reason=reason, safe=False)
        return None
    try:
        cp = save(ctx)
    except BaseException:
        resume(ctx, {"subtree": subtree}, "checkpoint failed")
        raise
    cp["subtree"] = subtree
    ctx.log.ours("unit_paused", f"{uid} paused: {reason}"[:120], unit_id=uid, reason=reason, safe=True,
                 checkpoint=cp["path"], files=len(cp["workspace"]), registry_version=cp["registry_version"],
                 subtree=subtree)
    return cp


def resume(ctx: Ctx, cp: dict | None, reason: str = "") -> list[str]:
    """Lift the pause. Returns the files the checkpoint had that are now gone or different
    (expected empty unless the change moved them on purpose); logged with `unit_resumed`."""
    tree = tree_of(ctx)
    st = _state(tree)
    now = manifest(ctx) if cp is not None and "workspace" in cp else {}
    lost = sorted(p for p, h in (cp or {}).get("workspace", {}).items() if now.get(p) != h)
    with st["cond"]:
        st["paused" if (cp or {}).get("subtree", True) else "paused_self"].pop(ctx.unit_id, None)
        st["cond"].notify_all()
    ctx.log.ours("unit_resumed", f"{ctx.unit_id} resumed" + (f": {reason}" if reason else "")
                 + (f" · {len(lost)} file(s) changed" if lost else ""), unit_id=ctx.unit_id, reason=reason, lost=lost)
    return lost
