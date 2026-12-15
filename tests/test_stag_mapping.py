"""One mode: an event's VSM system is the same in the kernel's index (log/events.py VSM_OF / PURPOSE_VSM)
and in the UI (ui/web/src/lib/stag.ts), so tags, boxes and the run-card glyph agree."""

import re
from pathlib import Path

from log.events import PURPOSE_VSM, VSM_OF

STAG = Path(__file__).resolve().parents[1] / "ui" / "web" / "src" / "lib" / "stag.ts"


def _ts_tables() -> tuple[dict, dict]:
    src = STAG.read_text(encoding="utf-8")
    by_type, roles = {}, {}
    for name, into in (("BY_TYPE", by_type), ("CALL_ROLE", roles)):
        blocks = re.findall(rf"const {name}: Record<string, STag> = \{{(.*?)\}};", src, re.S)
        blocks += re.findall(rf"Object\.assign\({name}, \{{(.*?)\}} satisfies", src, re.S)
        assert blocks, name
        for b in blocks:
            b = re.sub(r"//[^\n]*", "", b)
            into.update(dict(re.findall(r'"?([a-z0-9_]+)"?\s*:\s*"([^"]+)"', b)))
    return by_type, roles


def _py(v: str) -> str:
    return "alarm" if v == "algedonic" else v


def test_every_event_type_has_the_same_system_in_kernel_and_ui():
    by_type, _ = _ts_tables()
    both = sorted(VSM_OF.keys() & by_type.keys())
    assert len(both) > 60
    diff = {k: (_py(VSM_OF[k]), by_type[k]) for k in both if _py(VSM_OF[k]) != by_type[k]}
    assert diff == {}
    assert sorted(VSM_OF.keys() - by_type.keys()) == []  # the UI tags every kernel event the index knows


def test_every_call_purpose_has_the_same_system():
    _, roles = _ts_tables()
    diff = {k: (_py(PURPOSE_VSM[k]), roles.get(k)) for k in PURPOSE_VSM if _py(PURPOSE_VSM[k]) != roles.get(k)}
    assert diff == {}


def test_the_runs_index_lists_the_systems_a_run_used(tmp_path):
    from log.events import EventLog
    from log import store
    log = EventLog(tmp_path / "r1.events.jsonl", "r1", "claude")
    log.unit_id = "u-r1"
    log.ours("run_started", "x", header={"title": "t"})
    log.ours("unit_started", "u", unit_id="u-r1", parent_unit_id=None, budget={"budget_usd": 2})
    log.ours("charter_set", "c", charter={})
    log.ours("unit_choice", "divide", s="S3", tool="divide")
    log.ours("call_started", "review", purpose="review")
    log.ours("alarm_raised", "a", type="blocked")
    con = store.connect(tmp_path / "i.sqlite")
    store.index_run(con, log.path)
    row = store.list_runs(con)[0]
    assert row["systems"] == ["S5", "S3", "S3*", "alarm"]
