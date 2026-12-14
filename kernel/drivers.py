"""Stage 3, step 3: complexity drivers (VIPLAN unfolding of complexity). For each activity, the
reasons it might deserve a unit of its own. Mostly code; one Haiku call labels the soft ones.

  technology     different skills/tools?          Haiku label, checked against TECHNOLOGIES
  environment    a different part of the world?   code: its area (top folder) and services, and
                                                   which other activities share them
  customer       a different user/interface?      Haiku label (CUSTOMERS)
  time           a different rhythm?              Haiku label (one-off / ongoing)
  coupling       how linked to the others?        code: dependency edges + shared files + shared
                                                   services
  decision_load  how many local decisions?        Haiku estimate, banded low/med/high

A label the model gets wrong (not in the list) falls back to a code default, logged.
"""

from __future__ import annotations

import json
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from kernel.activities import ActivityGraph
from kernel.plan import norm_path, overlap

if TYPE_CHECKING:
    from kernel.unit_runner import Ctx

FILE = "drivers.json"
TECHNOLOGIES = ["python", "javascript/typescript", "web ui", "http api", "cli", "data/storage", "docs", "other"]
CUSTOMERS = ["end user", "developer", "other program", "operator"]
TIMES = ["one-off", "ongoing"]
BANDS = ["low", "med", "high"]
LABEL_SCHEMA = {
    "title": "driver_labels",
    "type": "object",
    "properties": {"labels": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"},
                       "technology": {"type": "string", "enum": TECHNOLOGIES},
                       "customer": {"type": "string", "enum": CUSTOMERS},
                       "time": {"type": "string", "enum": TIMES},
                       "decision_load": {"type": "string", "enum": BANDS}},
        "required": ["id", "technology", "customer", "time", "decision_load"]}}},
    "required": ["labels"],
}
TEST_DIRS = {"tests", "test", "spec", "__tests__"}


DOC_DIRS = {"docs", "doc"}
DOC_SUFFIXES = (".md", ".rst", ".txt")


def area(path: str, base: list[str] | None = None) -> str | None:
    """The part of the world a path is in: its top folder. Tests and docs don't count: every part
    has some (found live: demo-05's README note and demo-06's tests became children of their own).
    Stage 4: inside a unit's own slice (`base`, its owned folders) the area is one level below the
    folder it owns: a child that owns `calc/` sees `calc/add/` and `calc/mul/` as two parts."""
    p = norm_path(path)
    for b in sorted((norm_path(x) for x in base or [] if x.endswith("/")), key=len, reverse=True):
        if p.startswith(b) and p != b:
            inner = area(p[len(b):])
            return None if inner is None else b if inner == "./" else b + inner
    parts = PurePosixPath(p.rstrip("/")).parts
    if not parts or parts[0] in TEST_DIRS or PurePosixPath(parts[-1]).name.startswith("test_"):
        return None
    if parts[0] in DOC_DIRS or (len(parts) == 1 and parts[0].lower().endswith(DOC_SUFFIXES)):
        return None
    return parts[0] + "/" if len(parts) > 1 or p.endswith("/") else "./"


def slice_base(owns: list[str] | None) -> list[str] | None:
    """Stage 4: the folder a unit's own work sits in (the deepest folder all its non-test, non-doc
    paths share), so areas inside its slice are one level below it. None at the root or when the
    slice spans several top folders."""
    if not owns:
        return None
    folders = [PurePosixPath(norm_path(o).rstrip("/")) if o.endswith("/") else PurePosixPath(norm_path(o)).parent
               for o in owns if area(o) is not None]
    if not folders:
        return None
    common = folders[0].parts
    for f in folders[1:]:
        n = 0
        while n < min(len(common), len(f.parts)) and common[n] == f.parts[n]:
            n += 1
        common = common[:n]
    return ["/".join(common) + "/"] if common else None


def _test_dir(p: str) -> bool:
    return p.endswith("/") and area(p) is None and PurePosixPath(norm_path(p).rstrip("/")).parts[0] in TEST_DIRS


def links(ag: ActivityGraph) -> list[dict]:
    """Every link between two activities: {a, b, kind} with kind dependency | shared_file | shared_service."""
    out = []
    acts = ag.activities
    for x in acts:
        for d in x.depends_on:
            out.append({"a": d, "b": x.id, "kind": "dependency"})
    for i, x in enumerate(acts):
        for y in acts[i + 1:]:
            # A shared test FOLDER isn't a shared file: each part puts its own tests there (Stage 5: a nested
            # unit's activities all touch its tests/<cid>/ folder). The same test file still links them.
            shared = sorted({norm_path(p) for p in x.touches for q in y.touches if overlap(p, q)
                             and not (_test_dir(p) or _test_dir(q))})
            if shared:
                out.append({"a": x.id, "b": y.id, "kind": "shared_file", "paths": shared})
            svc = sorted(set(map(str.lower, x.services)) & set(map(str.lower, y.services)))
            if svc:
                out.append({"a": x.id, "b": y.id, "kind": "shared_service", "services": svc})
    return out


def compute(ag: ActivityGraph, base: list[str] | None = None) -> tuple[list[dict], dict]:
    """The code drivers: (per-activity rows, graph coupling). `base`: a child's own folders."""
    lk = links(ag)
    rows = []
    for a in ag.activities:
        areas = sorted({x for p in a.touches if (x := area(p, base))})
        mine = [l for l in lk if a.id in (l["a"], l["b"])]
        others = sorted({l["b"] if l["a"] == a.id else l["a"] for l in mine})
        same_env = sorted(o.id for o in ag.activities if o.id != a.id and
                          ({x for p in o.touches if (x := area(p, base))} & set(areas) or
                           set(map(str.lower, o.services)) & set(map(str.lower, a.services))))
        rows.append({"id": a.id, "name": a.name, "environment": {"areas": areas, "services": a.services,
                                                                  "shared_with": same_env},
                     "coupling": {"links": len(others), "linked_to": others,
                                  "dependencies": sum(1 for l in mine if l["kind"] == "dependency"),
                                  "shared_files": sum(1 for l in mine if l["kind"] == "shared_file"),
                                  "shared_services": sum(1 for l in mine if l["kind"] == "shared_service")},
                     "skills": a.skills, "uncertainty": a.uncertainty})
    return rows, {"links": lk, "total": len(lk)}


def default_labels(ag: ActivityGraph) -> dict[str, dict]:
    """Code fallbacks when a label is missing or not in its list."""
    out = {}
    for a in ag.activities:
        sk = " ".join(a.skills).lower()
        tech = ("web ui" if any(w in sk for w in ("html", "css", "dom", "web ui", "frontend")) else
                "javascript/typescript" if any(w in sk for w in ("typescript", "javascript", "node")) else
                "http api" if "http" in sk or "api" in sk else "cli" if "cli" in sk else
                "data/storage" if any(w in sk for w in ("sql", "json", "storage")) else
                "python" if "python" in sk else "other")
        out[a.id] = {"technology": tech, "customer": "end user", "time": "one-off", "decision_load": a.uncertainty}
    return out


def label_prompt(ag: ActivityGraph) -> str:
    lines = ["Label each activity of this software job. Use only the allowed values.", "",
             f"technology: one of {', '.join(TECHNOLOGIES)}",
             f"customer (who or what uses its output): one of {', '.join(CUSTOMERS)}",
             f"time (its rhythm): one of {', '.join(TIMES)}",
             "decision_load (how many design decisions it will need on its own): low, med or high", "",
             "ACTIVITIES:"]
    for a in ag.activities:
        lines.append(f"- {a.id} {a.name}: outputs {', '.join(a.outputs)}; skills {', '.join(a.skills) or '-'}; "
                     f"services {', '.join(a.services) or '-'}; uncertainty {a.uncertainty}")
    return "\n".join(lines)


def assess(ctx: "Ctx", ag: ActivityGraph, *, purpose: str = "drivers") -> tuple[list[dict], dict]:
    """Code drivers + one Haiku labelling call; logs drivers_set and writes drivers.json."""
    rows, coupling = compute(ag, slice_base(ctx.owns))
    fallback = default_labels(ag)
    got: dict[str, dict] = {}
    try:
        _call, res = ctx.call(purpose, "driver_labeller", label_prompt(ag), schema=LABEL_SCHEMA,
                              workdir=ctx.sandbox.work)
        for lab in (res.structured or {}).get("labels") or [] if isinstance(res.structured, dict) else []:
            if isinstance(lab, dict) and lab.get("id"):
                got[lab["id"]] = lab
    except Exception as e:  # noqa: BLE001  a missing label never stops the unit: code defaults
        from kernel.unit_runner import UnitStop
        if isinstance(e, UnitStop):
            raise
    allowed = {"technology": TECHNOLOGIES, "customer": CUSTOMERS, "time": TIMES, "decision_load": BANDS}
    for r in rows:
        lab, fb = got.get(r["id"], {}), fallback[r["id"]]
        r["labels"] = {k: lab.get(k) if lab.get(k) in vals else fb[k] for k, vals in allowed.items()}
        r["label_source"] = {k: "model" if lab.get(k) in vals else "code default" for k, vals in allowed.items()}
    (ctx.run_dir / FILE).write_text(json.dumps({"drivers": rows, "coupling": coupling}, indent=2), encoding="utf-8")
    ctx.log.ours("drivers_set", f"{len(rows)} activities · {coupling['total']} links · "
                                f"{len({t for r in rows for t in r['environment']['areas']})} areas",
                 drivers=rows, coupling=coupling)
    return rows, coupling
