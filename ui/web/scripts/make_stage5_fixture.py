"""From the repository root, run the offline rights scenario and observe a regression."""
import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from kernel import config, protocol
from tests import test_stage5_scenarios as scenarios
from ui.server.app import create_app


def run(tmp, patch):
    patch.setattr(config, "DB", tmp / "index.sqlite")
    # Let the scenario assert the new rights before taking the next measurement.
    observe = protocol.observe
    patch.setattr(protocol, "observe", lambda *args, **kwargs: False)
    score = 0
    patch.setattr(protocol, "measure", lambda ctx, unit: score)
    with contextmanager(scenarios.root.__wrapped__)(tmp, patch) as make:
        def root(*args, **kwargs):
            nonlocal ctx
            ctx, engine = make(*args, **kwargs)
            return ctx, engine

        ctx = None
        scenarios.test_3_an_untrusted_unit_has_its_rights_narrowed(root, scenarios.fast.__wrapped__(patch))
        score = 1
        assert observe(ctx, force=True)
        response = TestClient(create_app()).get(f"/api/runs/{ctx.run_id}")
        response.raise_for_status()
        return response.json()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, MonkeyPatch.context() as patch:
        detail = run(Path(tmp), patch)
    # Keep machine-specific temporary paths out of the checked-in replay.
    payload = json.dumps(detail, indent=1).replace(json.dumps(tmp)[1:-1], "<tmp>")
    Path("ui/web/src/fixtures/stage5_restructure_run.json").write_text(payload, encoding="utf-8")
