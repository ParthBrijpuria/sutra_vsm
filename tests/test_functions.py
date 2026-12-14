"""Stage 4: unit rights, kernel enforcement and grounded TASCOI identity."""

import json

from kernel import activities, unit_runner
from kernel.charter import Charter, DecisionRights, Sourced, ground_tascoi, with_tascoi
from kernel.child import run_child
from kernel.contracts import Registry, build_charters
from kernel.functions import FUNCTIONS, HUMAN, table_of
from kernel.tree import RunTree
from kernel.unit import UnitStatus
from log.events import read_events
from tests.stage3_fakes import DUO_SRC, duo_activities, duo_charter, duo_handlers, root  # noqa: F401
from tests.test_child import spec


def test_the_functions_table_matches_charters_and_versions_each_change(root):
    ctx, _ = root()
    ctx.tree = RunTree(ctx, {"max_depth": 1})
    charter = unit_runner._charter(ctx)
    table = table_of(ctx)
    uid = f"{ctx.unit_id}.c1"
    charter = charter.model_copy(update={"decision_rights": DecisionRights(
        may_decide=["delegate children", "goal_change", "internal design"], must_ask=["move money", "interface_changes"],
        never=["change done checks", "edit shared contracts"],
    )})
    table.add_unit(uid, ctx.unit_id, charter, depth=1, may_unfold=True)
    table.add_unit(uid, ctx.unit_id, charter, depth=1, may_unfold=True)
    assert set(table.rows[uid]["rights"]) == set(FUNCTIONS)
    assert table.right(uid, "creating_children") == "never"
    assert table.right(uid, "interface_changes") == "never"
    assert table.right(uid, "budget_allocation") == "propose"
    assert table.right(uid, "accepting_s4") == "decide"
    assert table.owner_for(uid, "budget_allocation") == ctx.unit_id
    assert table.owner_for(uid, "alarm_handling") == uid
    assert table.owner_for(uid, "goal_change") == HUMAN

    charter.decision_rights.never.append("alarm_handling")
    table.add_unit(uid, ctx.unit_id, charter, depth=1)
    assert table.owner_for(uid, "alarm_handling") == ctx.unit_id
    events = [e.data for e in read_events(ctx.log.path) if e.type == "functions_table"]
    assert [e["version"] for e in events] == [1, 2, 3]
    assert len(events[0]["rows"]) == 1
    assert events[-1]["rows"][1]["unmapped"] == [{"right": "decide", "text": "internal design"}]
    assert json.loads((ctx.run_dir / "functions.json").read_text(encoding="utf-8")) == events[-1]
    ctx.tree = RunTree(ctx, {"max_depth": 1})
    assert table_of(ctx).version == 3 and table_of(ctx).as_rows() == events[-1]["rows"]


def test_a_child_acting_outside_its_row_is_blocked(root, monkeypatch):
    ctx, _ = root()
    registry = Registry([{"name": "slug", "signature": "slug(s)", "owner": "c1", "users": ["c2"]}],
                        ctx.run_dir / "interfaces/registry.json")
    ctx.escalate = lambda *_: registry.change("slug", "slug(s, options)", None)
    child = spec()
    child.charter.decision_rights = DecisionRights(may_decide=[], must_ask=["creating_children"],
                                                 never=["interface_changes"])

    def try_actions(kid, _charter):
        assert table_of(kid) is table_of(ctx)
        assert table_of(kid).right(kid.unit_id, "creating_children") == "propose"
        balance = kid.ledger.left_usd()
        blocked = run_child(kid, spec())
        assert blocked.status == UnitStatus.guard_blocked
        assert kid.ledger.left_usd() == balance and not kid.ledger.reserved
        assert blocked.unit_id not in kid.tree.units
        accepted, reason, changed = kid.escalate(kid.unit_id, None, {"interface": "slug", "change": "add options"})
        assert not accepted and "may not request" in reason and changed is None
        return UnitStatus.done, None, True, [], [], 0, None

    monkeypatch.setattr(unit_runner, "after_charter", try_actions)
    result = run_child(ctx, child, registry.data())
    assert result.status == UnitStatus.done, result.detail
    assert registry.version == 1
    events = read_events(ctx.log.path)
    assert [e.data["unit_id"] for e in events if e.type == "budget_carved"] == [result.unit_id]
    assert [e.data["kind"] for e in events if e.type == "guard_blocked"] == ["scope", "scope"]


def test_budget_right_never_blocks_a_carve_before_reserving_money(root):
    ctx, engine = root()
    charter = duo_charter()
    charter.decision_rights.never.append("allocate money")
    table = table_of(ctx)
    table.add_unit(ctx.unit_id, None, charter)
    result = run_child(ctx, spec())
    assert result.status == UnitStatus.guard_blocked and "authority" in result.detail
    assert result.unit_id not in ctx.tree.units and result.unit_id not in table.rows
    assert not ctx.ledger.reserved and not engine.specs


def test_tascoi_fields_trace_to_the_goal_and_real_assignments(root):
    ctx, _ = root(duo_handlers())
    root_charter = unit_runner._charter(ctx)
    assert root_charter.owners == [HUMAN]
    assert root_charter.actors == [f"{ctx.unit_id}:worker"]
    assert root_charter.suppliers and all(s in root_charter.goal for s in root_charter.suppliers)
    assert root_charter.interveners == ["local sandbox", "Build a Python package `kit` with three parts"]

    parent = duo_charter()
    graph, errors = activities.parse(duo_activities())
    assert not errors
    children = [
        {"cid": "c1", "title": "calc", "activities": ["A1"], "owns": ["calc/ops.py"], "done_checks": ["dc1"]},
        {"cid": "c2", "title": "words", "activities": ["A2"], "owns": ["words/text.py"], "done_checks": ["dc2"]},
    ]
    registry = Registry([{"name": "add", "kind": "function", "signature": "add(a, b)", "owner": "c1", "users": ["c2"]}],
                        ctx.run_dir / "interfaces/registry.json")
    _, words = build_charters(ctx, parent, children, graph, registry)
    charter = words.charter
    assert charter.owners == [ctx.unit_id]
    assert charter.actors == [f"{ctx.unit_id}.c2:worker"]
    assert charter.suppliers == [DUO_SRC["words"], "add", f"{ctx.unit_id}.c1"]
    assert charter.interveners == ["local sandbox"]
    facts = {"owner": ctx.unit_id, "actors": charter.actors, "suppliers": ["add", f"{ctx.unit_id}.c1"],
             "source_texts": [parent.goal]}
    assert not ground_tascoi(charter, **facts)
    invented = charter.model_copy(update={"owners": [HUMAN], "actors": ["absent worker"],
                                          "suppliers": ["a database service"], "interveners": ["external tool"]})
    assert len(ground_tascoi(invented, **facts)) == 4
    old = Charter.model_validate(charter.model_dump(exclude={"owners", "actors", "suppliers", "interveners"}))
    assert old.owners == old.actors == old.suppliers == old.interveners == []

    source = "lowercases and joins words with dashes"
    constrained = charter.model_copy(update={"constraints": [Sourced(text="Join with dashes", source_trace=source)]})
    grounded = with_tascoi(constrained, unit_id=f"{ctx.unit_id}.c2", owner=ctx.unit_id,
                           sources=[DUO_SRC["words"]], suppliers=facts["suppliers"], source_texts=[parent.goal])
    assert grounded.interveners == ["local sandbox", source]
    assert not ground_tascoi(grounded, **facts)
