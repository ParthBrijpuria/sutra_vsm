"""Stage 3, step 4: the unfold evaluator. Plain code rules; no-split candidates can win."""

from __future__ import annotations

from kernel import drivers as drv, mode
from kernel.activities import ActivityGraph
from tests.stage3_fakes import act, kit_activities, kit_charter

CFG = mode.unfold_config()


def rows_for(ag, labels=None):
    rows, coupling = drv.compute(ag)
    base = drv.default_labels(ag)
    for r in rows:
        r["labels"] = {**base[r["id"]], **(labels or {}).get(r["id"], {})}
    return rows, coupling


def charter_with(n):
    return {"goal": "the goal", "done_checks": [{"id": f"dc{i + 1}"} for i in range(n)]}


def decide(data, n_dcs, budget=12.0, requested="auto"):
    ag = ActivityGraph.model_validate(data)
    rows, coupling = rows_for(ag)
    return mode.evaluate(ag, rows, coupling, charter_with(n_dcs), budget, CFG, requested)


def app(coupled=False):
    """8 activities: 4 in api/, 4 in web/ (typescript), high uncertainty. Loose: one link across.
    Coupled: every web activity depends on two api ones and they all share the HTTP service."""
    svc = ["http api"] if coupled else []
    acts = [act(f"A{i}", f"api {i}", [f"dc{i}"], [f"api/m{i}.py", f"tests/test_api{i}.py"], uncertainty="high",
                deps=[f"A{i - 1}"] if i > 1 else [], services=svc) for i in range(1, 5)]
    acts += [act(f"A{i}", f"web {i}", [f"dc{i}"], [f"web/p{i}.ts"], skills=["typescript"], uncertainty="high",
                 services=svc,
                 deps=([f"A{i - 1}"] if i > 5 else ["A4"]) + (["A1", "A2"] if coupled else []))
             for i in range(5, 9)]
    return {"activities": acts}


def test_a_small_job_executes():
    d = decide({"activities": [act("A1", "fix", ["dc1"], ["expenses/balances.py"], uncertainty="low")]}, 1)
    assert d.chosen == "execute"
    assert [c["kind"] for c in d.candidates] == ["execute", "delegate"]  # no split candidate exists
    assert not next(c for c in d.candidates if c["kind"] == "delegate")["passed"]


def test_a_medium_job_delegates():
    d = decide(kit_activities(), 3, budget=2.0)
    assert d.chosen == "delegate", d.reason
    assert d.inputs["overloaded_as_delegate"] is False


def test_a_large_loosely_coupled_job_unfolds():
    d = decide(app(), 8)
    assert d.chosen == "unfold", d.reason
    best = d.best
    assert [c["activities"] for c in best["children"]] == [["A1", "A2", "A3", "A4"], ["A5", "A6", "A7", "A8"]]
    assert best["coupling_ratio"] <= CFG["max_coupling"] and all(r["passed"] for r in best["rules"])
    assert best["net"] > next(c for c in d.candidates if c["kind"] == "delegate")["net"]
    # every candidate carries its rules and terms; the reason names the winner and why the others lost
    assert all(c["rules"] and c["terms"] is not None for c in d.candidates)
    assert "unfold 2" in d.reason and "delegate" in d.reason and "execute" in d.reason


def test_a_large_tightly_coupled_job_does_not_unfold():
    d = decide(app(coupled=True), 8)
    assert d.chosen != "unfold"
    split = next(c for c in d.candidates if c["kind"] == "unfold")
    assert next(r for r in split["rules"] if r["rule"] == "coupling ratio")["passed"] is False


def test_a_forced_bad_split_is_rejected():
    d = decide(app(coupled=True), 8, requested="unfold")
    assert d.chosen != "unfold" and "no unfold candidate passes" in d.reason


def test_a_candidate_breaking_a_hard_limit_is_never_chosen_even_when_asked_for():
    d = decide(app(), 8, budget=1.0, requested="unfold")  # $1 x 0.75 / 2 = $0.375 a child: below the minimum
    split = next(c for c in d.candidates if c["kind"] == "unfold")
    assert next(r for r in split["rules"] if r["rule"] == "min budget per child")["passed"] is False
    assert d.chosen != "unfold"


def test_ties_go_to_the_simpler_structure_and_failing_candidates_never_win():
    def c(kind, net, passed=True, k=0):
        return {"kind": kind, "net": net, "children": [{}] * k, "rules": [{"rule": "r", "passed": passed}]}
    assert mode.pick([c("unfold", 1.0, k=2), c("delegate", 1.0), c("execute", 0.5)])["kind"] == "delegate"
    assert mode.pick([c("unfold", 1.0, k=3), c("unfold", 1.0, k=2), c("execute", 0)])["children"] == [{}] * 2
    assert mode.pick([c("unfold", 9.0, passed=False), c("execute", 0)])["kind"] == "execute"
    assert mode.pick([c("delegate", 0.1), c("execute", 2.0)], requested="delegate")["kind"] == "delegate"


def test_a_tests_only_activity_joins_what_it_tests_not_a_child_of_its_own():
    """Found in the live demo-06 run: a tests-only activity became a child that could never pass S1."""
    acts = [act("A1", "api", ["dc1"], ["sharing/api.py"], uncertainty="high"),
            act("A2", "web", ["dc2"], ["web/index.html", "web/src/app.ts"], deps=["A1"], skills=["typescript"],
                uncertainty="high"),
            act("A3", "api tests", ["dc3"], ["tests/"], deps=["A1"], uncertainty="high")]
    ag = ActivityGraph.model_validate({"activities": acts})
    rows, coupling = rows_for(ag)
    groups = mode.candidate_groupings(ag, rows, coupling, 4)
    assert groups and all(sorted(map(sorted, g)) == [["A1", "A3"], ["A2"]] and not held for g, held in groups)


def test_demo05s_live_activity_model_splits_api_from_web():
    """The live demo-05 activity model (run of 2026-12-14): a root README note made a child of its own."""
    acts = [act("A1", "JSON HTTP API over Ledger", ["dc1"], ["sharing/api.py"], uncertainty="high"),
            act("A2", "Web UI", ["dc2"], ["web/index.html", "web/src/app.ts", "web/dist/app.js"],
                skills=["typescript"], uncertainty="high"),
            act("A3", "Serve web UI from the API", ["dc3"], ["sharing/api.py"], deps=["A1", "A2"]),
            act("A4", "Rebuild note", ["dc4"], ["README.md"], deps=["A2"], uncertainty="low"),
            act("A5", "API and UI tests", ["dc5"], ["tests/test_api.py"], deps=["A1", "A2", "A3"])]
    ag = ActivityGraph.model_validate({"activities": acts})
    rows, coupling = rows_for(ag)
    groups = mode.candidate_groupings(ag, rows, coupling, 4)
    # the tests span both children: the parent keeps them (they are checked at integration)
    assert sorted(map(sorted, groups[0][0])) == [["A1", "A3"], ["A2", "A4"]] and groups[0][1] == ["A5"]


def test_demo10s_live_model_gives_each_package_its_tests_and_keeps_cross_cutting_checks():
    """Live demo-10 (run 650ff002): `tests/` in one activity glued every package's test file into the
    ledger child, with "each package has its own test file" and "no package imports another"."""
    acts = [act("A1", "ledger core", ["dc1", "dc2"], ["ledger/"]),
            act("A2", "ledger recurring", ["dc3"], ["ledger/"], deps=["A1"]),
            act("A3", "ledger tests", ["dc4", "dc47"], ["tests/test_ledger.py"], deps=["A2"]),
            act("A5", "csvio parsing", ["dc5", "dc46"], ["csvio/"]),
            act("A6", "csvio CLI", ["dc6"], ["csvio/"], deps=["A5"]),
            act("A7", "csvio tests", [], ["tests/test_csvio.py"], deps=["A6"]),
            act("A8", "reports analytics", ["dc8"], ["reports/"]),
            act("A9", "reports render", ["dc9"], ["reports/"], deps=["A8"]),
            act("A10", "reports tests and cross-package import scan", ["dc48"],
                ["tests/test_reports.py", "tests/"], deps=["A9", "A3", "A7"])]
    ag = ActivityGraph.model_validate({"activities": acts})
    rows, coupling = rows_for(ag)
    (groups, held), *_ = mode.candidate_groupings(ag, rows, coupling, 4)
    assert sorted(map(sorted, groups)) == [["A1", "A2", "A3"], ["A5", "A6", "A7"], ["A8", "A9"]]
    assert held == ["A10"]
    ids = ["dc1", "dc2", "dc3", "dc4", "dc5", "dc6", "dc8", "dc9", "dc46", "dc47", "dc48"]
    text = {"dc46": "Passing a float amount to csvio and reports functions raises TypeError",
            "dc47": "Each package has its own test file at tests/test_ledger.py, tests/test_csvio.py and "
                    "tests/test_reports.py.",
            "dc48": "No import of another of the three packages (ledger, csvio, reports)."}
    charter = {"goal": "g", "done_checks": [{"id": d, "test_idea": text.get(d, "a check")} for d in ids]}
    d = mode.evaluate(ag, rows, coupling, charter, 8.0, CFG, "unfold")
    c = next(c for c in d.candidates if c["name"] == "unfold 3 (by area)")
    assert c["parent_keeps"]["done_checks"] == ["dc46", "dc47", "dc48"]
    assert c["parent_keeps"]["paths"] == ["tests/test_reports.py"]  # `tests/` overlaps the children's files
    owns = {ch["cid"]: ch["owns"] for ch in c["children"]}
    assert owns["c2"] == ["csvio/", "tests/test_csvio.py"]
    assert not {"dc46", "dc47", "dc48"} & {x for ch in c["children"] for x in ch["done_checks"]}
    assert any(r["rule"] == "parent keeps the cross-cutting part" for r in c["rules"])
