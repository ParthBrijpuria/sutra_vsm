"""Test selection rules (see README "Tests").

- `live` tests (real agent runs on the subscription) run only when asked for by name: a -m
  expression that mentions `live`. So the full run `-m "slow or not slow"` never spends quota.
- `slow` tests (over 5 s on their own) are skipped by the default run; any -m expression that
  mentions `slow` decides for itself, so `pytest -m "slow or not slow"` is the full run,
  required before every commit.
Done here rather than with -m in addopts because -m switches off pytest-testmon's selection.
"""

from __future__ import annotations


def _drop(config, items, marker: str) -> None:
    if marker in (config.getoption("markexpr") or ""):
        return  # the -m expression names it: let pytest's own selection decide
    gone = [i for i in items if i.get_closest_marker(marker)]
    if gone:
        config.hook.pytest_deselected(items=gone)
        items[:] = [i for i in items if not i.get_closest_marker(marker)]


def pytest_collection_modifyitems(config, items):
    _drop(config, items, "live")
    _drop(config, items, "slow")
