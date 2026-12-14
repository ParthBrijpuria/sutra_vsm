"""Stage 3, step 3: complexity drivers. Coupling and environment are code; labels are checked."""

from __future__ import annotations

import json

from kernel import drivers as drv
from kernel.activities import ActivityGraph
from tests.delegate_fakes import default_handlers
from tests.stage3_fakes import act, kit_activities, root  # noqa: F401  (fixture)


def app() -> ActivityGraph:
    """Two areas (api/ and web/), one shared file, one shared service, one dependency."""
    return ActivityGraph.model_validate({"activities": [
        act("A1", "store", ["dc1"], ["api/store.py", "tests/test_store.py"]),
        act("A2", "routes", ["dc2"], ["api/routes.py", "api/store.py", "tests/test_routes.py"], deps=["A1"],
            services=["HTTP API"]),
        act("A3", "page", ["dc3"], ["web/"], skills=["typescript", "html"], services=["http api"]),
        act("A4", "docs", ["dc4"], ["README.md"], skills=["docs"]),
    ]})


def test_coupling_counts_dependencies_shared_files_and_shared_services():
    rows, coupling = drv.compute(app())
    by = {r["id"]: r for r in rows}
    kinds = sorted((l["a"], l["b"], l["kind"]) for l in coupling["links"])
    assert kinds == [("A1", "A2", "dependency"), ("A1", "A2", "shared_file"), ("A2", "A3", "shared_service")]
    assert by["A2"]["coupling"] == {"links": 2, "linked_to": ["A1", "A3"], "dependencies": 1, "shared_files": 1,
                                    "shared_services": 1}
    assert by["A4"]["coupling"]["links"] == 0


def test_environment_is_the_top_folder_and_services_tests_do_not_count():
    rows, _ = drv.compute(app())
    by = {r["id"]: r for r in rows}
    assert by["A1"]["environment"]["areas"] == ["api/"]  # tests/test_store.py isn't an area
    assert by["A3"]["environment"]["areas"] == ["web/"] and by["A4"]["environment"]["areas"] == []  # docs are no area
    assert by["A1"]["environment"]["shared_with"] == ["A2"]
    assert by["A3"]["environment"]["shared_with"] == ["A2"]  # same service, different folder


def test_labels_come_from_the_model_only_when_in_the_list(root):
    labels = {"labels": [{"id": "A1", "technology": "python", "customer": "developer", "time": "one-off",
                          "decision_load": "high"},
                         {"id": "A3", "technology": "quantum", "customer": "end user", "time": "ongoing",
                          "decision_load": "low"}]}
    ctx, eng = root(default_handlers(driver_labels=lambda spec, n, emit: labels))
    rows, _ = drv.assess(ctx, app())
    by = {r["id"]: r for r in rows}
    assert by["A1"]["labels"]["decision_load"] == "high" and by["A1"]["label_source"]["customer"] == "model"
    assert by["A3"]["labels"]["technology"] == "web ui" and by["A3"]["label_source"]["technology"] == "code default"
    assert by["A2"]["label_source"]["time"] == "code default"  # no label for A2
    saved = json.loads((ctx.run_dir / "drivers.json").read_text())
    assert saved["coupling"]["total"] == 3
    assert [s.model for s in eng.specs if s.json_schema["title"] == "driver_labels"] == ["haiku"]
