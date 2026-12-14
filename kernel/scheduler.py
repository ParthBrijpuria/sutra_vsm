"""Stage 2, step 5: the scheduler. A pure state machine; threads only run calls.

    ready()          pending tasks whose dependencies are all done, in plan order
                     (topological depth, then task id)
    start(task)      -> the lowest free worker lane (W1, W2, ...)
    finish(task, ok) frees the lane; a failure blocks every task downstream of it
    requeue(task)    back to pending (an accepted interface change, a fix task)

Same plan + same sequence of finishes -> same sequence of starts.
"""

from __future__ import annotations

from kernel.plan import TaskGraph


class Scheduler:
    def __init__(self, tg: TaskGraph, concurrency: int):
        self.tg = tg
        self.concurrency = max(1, concurrency)
        self.lanes: dict[str, str] = {}  # task_id -> lane while running
        self.starts: list[tuple[str, str]] = []  # (task_id, lane) in start order

    def _deps_done(self, tid: str) -> bool:
        return all(self.tg.status[d] == "done" for d in self.tg.g.predecessors(tid))

    def ready(self) -> list[str]:
        return [t for t in self.tg.order() if self.tg.status[t] in ("pending", "waiting") and self._deps_done(t)]

    def free(self) -> int:
        return self.concurrency - len(self.lanes)

    def start(self, tid: str) -> str:
        assert self.free() > 0 and tid not in self.lanes
        used = set(self.lanes.values())
        lane = next(f"W{i}" for i in range(1, self.concurrency + 1) if f"W{i}" not in used)
        self.lanes[tid] = lane
        self.starts.append((tid, lane))
        return lane

    def finish(self, tid: str, ok: bool) -> list[str]:
        """Free the lane. Returns the tasks this failure blocks (none when ok)."""
        self.lanes.pop(tid, None)
        if ok:
            return []
        import networkx as nx
        blocked = sorted(d for d in nx.descendants(self.tg.g, tid) if self.tg.status[d] not in ("done", "failed"))
        return blocked

    def running(self) -> list[str]:
        return sorted(self.lanes)

    def unfinished(self) -> list[str]:
        return [t for t in self.tg.order() if self.tg.status[t] not in ("done",)]

    def stuck(self) -> bool:
        """Nothing running and nothing can start, but not everything is done."""
        return not self.lanes and not self.ready() and bool(self.unfinished())
