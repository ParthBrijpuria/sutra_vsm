"""Stage 3, step 5: the contract writer and contract-first S2.

Child charters: code fills the structure (done checks, owned paths, budget, decision rights,
escalation, the interfaces it provides/uses); one Sonnet call only writes the wording
(transformation, customer). A grounding check ties every child item to the parent charter.

The interface registry: before any child builds, the parent proposes the shared interfaces
between children (one Sonnet call). Code checks that every cross-child link is covered, one
repair, and writes interfaces/registry.json (versioned). Children get a read-only copy; a
child editing it is blocked by its slice check. A child that needs a change proposes it; the
parent decides (code checks + one call), bumps the version and notifies the siblings involved.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from kernel import charter as charter_mod
from kernel.charter import Budget, Charter, DecisionRights, Sourced
from kernel.child import REGISTRY_FILE, ChildSpec, unit_id_of
from kernel.plan import is_folder, norm_path, overlap

if TYPE_CHECKING:
    from kernel.activities import ActivityGraph
    from kernel.unit_runner import Ctx

WORDING_SCHEMA = {
    "title": "child_wording",
    "type": "object",
    "properties": {"children": {"type": "array", "items": {
        "type": "object",
        "properties": {"cid": {"type": "string"},
                       "transformation": {"type": "string", "description": "one or two sentences: what will exist"},
                       "customer": {"type": "string"}},
        "required": ["cid", "transformation", "customer"]}}},
    "required": ["children"],
}
REGISTRY_SCHEMA = {
    "title": "registry",
    "type": "object",
    "properties": {"interfaces": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"},
                       "kind": {"type": "string", "description": "function | class | module | file format | "
                                                                 "http endpoint | cli"},
                       "signature": {"type": "string", "description": "exact: names, types, errors, formats"},
                       "owner": {"type": "string", "description": "the child id that provides it (c1, c2, ...)"},
                       "users": {"type": "array", "items": {"type": "string"}},
                       "notes": {"type": "string"}},
        "required": ["name", "kind", "signature", "owner", "users"]}}},
    "required": ["interfaces"],
}


# ---------------------------------------------------------------------------
# Child charters
# ---------------------------------------------------------------------------

def child_owns(child: dict, siblings: list[dict], tests_base: str = "tests/") -> list[str]:
    """Its activities' paths, plus a test folder of its own when no sibling owns that area. Stage 4:
    a nested unit's test folder sits inside its parent's (`tests/c1/c2/`), so it stays in the slice."""
    owns = list(child["owns"])
    mine = f"{tests_base}{child['cid']}/"
    if not any(overlap(mine, o) for s in siblings for o in s["owns"]) and not any(overlap(mine, o) for o in owns):
        owns.append(mine)
    return owns


def build_charters(ctx: "Ctx", parent: Charter, children: list[dict], ag: "ActivityGraph",
                   registry: "Registry | None" = None, *, purpose: str = "contract") -> list[ChildSpec]:
    """One wording call; everything else is code. Raises ValueError if grounding fails."""
    acts = {a.id: a for a in ag.activities}
    wording: dict[str, dict] = {}
    try:
        prompt = ("Write the wording for each sub-unit's charter. The parent's goal:\n" + parent.goal +
                  "\n\nSUB-UNITS:\n" + "\n".join(
                      f"- {c['cid']}: {c['title']}; outputs {', '.join(o for a in c['activities'] for o in acts[a].outputs)}"
                      f"; done checks {', '.join(c['done_checks'])}" for c in children) +
                  "\n\nFor each: transformation (one or two sentences, what will exist) and customer (who uses it).")
        _call, res = ctx.call(purpose, "contract_writer", prompt, schema=WORDING_SCHEMA, workdir=ctx.sandbox.work)
        if isinstance(res.structured, dict):
            wording = {w["cid"]: w for w in res.structured.get("children") or [] if isinstance(w, dict) and w.get("cid")}
    except Exception as e:  # noqa: BLE001  wording is cosmetic: code defaults
        from kernel.unit_runner import UnitStop
        if isinstance(e, UnitStop):
            raise
    dcs = {d.id: d for d in parent.done_checks}
    specs = []
    for c in children:
        cid = c["cid"]
        siblings = [s for s in children if s is not c]
        base = next((o for o in (ctx.owns or []) if o.startswith("tests/") and o.endswith("/")), "tests/")
        owns = child_owns(c, siblings, base)
        w = wording.get(cid) or {}
        sources = [acts[a].source_trace for a in c["activities"]]
        part = " ... ".join(sources)
        contracts = []
        suppliers = []
        if registry is not None:
            for i in registry.items.values():
                if i["owner"] == cid:
                    contracts.append(Sourced(text=f"Provide {i['name']} ({i['kind']}) exactly: {i['signature']}"
                                                  + (f" | {i['notes']}" if i.get("notes") else ""),
                                             source_trace=f"{REGISTRY_FILE} v{registry.version}"))
                elif cid in i["users"]:
                    suppliers.extend([i["name"], unit_id_of(ctx, i["owner"])])
                    contracts.append(Sourced(text=f"Use {i['name']} ({i['kind']}) from {i['owner']} exactly as "
                                                  f"written: {i['signature']}" + (f" | {i['notes']}" if i.get("notes")
                                                                                   else ""),
                                             source_trace=f"{REGISTRY_FILE} v{registry.version}"))
        constraints = [*parent.constraints, *contracts,
                       Sourced(text=f"Create or change only these paths: {', '.join(owns)}. Name your test files "
                                    f"test_{cid}_<something>.py.", source_trace="the parent's org graph"),
                       Sourced(text=f"{REGISTRY_FILE} is the shared contract: read it, never edit it.",
                               source_trace="the parent's org graph")]
        goal = (f"YOUR PART of a larger job (other units build the other parts at the same time): {part}\n\n"
                f"THE WHOLE JOB, for context only (the user's words):\n{parent.goal}")
        if c.get("note"):
            goal += f"\n\nNOTE FROM THE PARENT UNIT:\n{c['note']}"
        ch = Charter(goal=goal, clarifications=parent.clarifications,
                     transformation=w.get("transformation") or f"{c['title']}: " + ", ".join(
                         o for a in c["activities"] for o in acts[a].outputs),
                     customer=w.get("customer") or parent.customer,
                     done_checks=[dcs[d] for d in c["done_checks"] if d in dcs],
                     constraints=constraints,
                     out_of_scope=[f"anything outside {', '.join(owns)}", "the other units' parts"],
                     budget=Budget(usd=c.get("budget_usd"), max_rework=parent.budget.max_rework),
                     decision_rights=DecisionRights(
                         may_decide=["the internal design of your own files"],
                         must_ask=["interface_changes",
                                   "any change to a shared interface: finish the task with need_change and a "
                                   "proposal (it goes to the parent unit)"],
                         never=[*DecisionRights(may_decide=[], must_ask=[]).never,
                                "change files outside your paths", f"edit {REGISTRY_FILE}"]),
                     open_questions=[])
        problems = ground(ch, c, parent, ag, owns)
        if problems:
            raise ValueError(f"{cid}'s charter doesn't trace to the parent: {problems[0]}")
        ch = charter_mod.with_tascoi(ch, unit_id=unit_id_of(ctx, cid), owner=ctx.unit_id, sources=sources,
                                    suppliers=suppliers, source_texts=[parent.goal, *parent.clarifications])
        specs.append(ChildSpec(cid, ch, owns, c.get("budget_usd"), None, title=c["title"], sources=sources))
    return specs


def ground(ch: Charter, c: dict, parent: Charter, ag: "ActivityGraph", owns: list[str]) -> list[str]:
    """Every child item traces to the parent charter: its done checks are the parent's, its
    activities quote the parent's goal, its paths are its activities' (or its own test folder)."""
    out = []
    pids = {d.id for d in parent.done_checks}
    out += [f"done check {d.id} isn't the parent's" for d in ch.done_checks if d.id not in pids]
    acts = {a.id: a for a in ag.activities}
    for a in c["activities"]:
        if not charter_mod.is_grounded(acts[a].source_trace, [parent.goal, *parent.clarifications]):
            out.append(f"activity {a} doesn't quote the parent's goal")
    touched = {norm_path(t) for a in c["activities"] for t in acts[a].touches}
    out += [f"path {o} isn't one of its activities'" for o in owns
            if norm_path(o) not in touched and not (is_folder(o) and norm_path(o).startswith("tests/")
                                                    and norm_path(o).endswith(f"/{c['cid']}/"))]
    return out


# ---------------------------------------------------------------------------
# The interface registry (contract-first S2)
# ---------------------------------------------------------------------------

class Registry:
    """interfaces/registry.json in the run folder. Changed only by the parent, versioned."""

    def __init__(self, items: list[dict], path: Path):
        self.items = {i["name"]: dict(i, users=list(i.get("users") or []), notes=i.get("notes") or "") for i in items}
        self.version = 1
        self.path = path
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.write()

    def as_list(self) -> list[dict]:
        return [dict(i) for i in self.items.values()]

    def data(self) -> bytes:
        return json.dumps({"version": self.version, "interfaces": self.as_list()}, indent=2).encode("utf-8")

    def write(self) -> None:
        with self._lock:
            self.written = self.data()
            self.path.write_bytes(self.written)

    def change(self, name: str, signature: str | None, notes: str | None) -> None:
        with self._lock:
            i = self.items[name]
            if signature:
                i["signature"] = signature
            if notes:
                i["notes"] = notes
            self.version += 1
            self.write()

    def matches_file(self, f: Path) -> bool:
        with self._lock:
            return (f.read_bytes() if f.is_file() else None) == getattr(self, "written", None)


def cross_links(children: list[dict], coupling: dict) -> list[dict]:
    """Activity links that cross children: {provider, user, kind, a, b}. For a dependency the
    child that runs first provides; for a shared service either side may."""
    where = {a: c["cid"] for c in children for a in c["activities"]}
    out = []
    for l in coupling.get("links") or []:
        ca, cb = where.get(l["a"]), where.get(l["b"])
        if ca and cb and ca != cb:
            out.append({"provider": ca, "user": cb, "kind": l["kind"], "a": l["a"], "b": l["b"]})
    return out


def validate_registry(items: list[dict], children: list[dict], coupling: dict) -> list[str]:
    errors = []
    cids = {c["cid"] for c in children}
    names = [i.get("name") for i in items]
    errors += [f"interface {n} is declared more than once" for n in sorted({n for n in names if names.count(n) > 1})]
    for i in items:
        if i.get("owner") not in cids:
            errors.append(f"interface {i.get('name')}: owner {i.get('owner')} isn't a child")
        bad = [u for u in i.get("users") or [] if u not in cids or u == i.get("owner")]
        if bad:
            errors.append(f"interface {i.get('name')}: users {', '.join(bad)} aren't other children")
        if not (i.get("signature") or "").strip():
            errors.append(f"interface {i.get('name')} has no signature")
    for l in cross_links(children, coupling):
        pair = {l["provider"], l["user"]}
        if l["kind"] == "dependency":
            ok = any(i.get("owner") == l["provider"] and l["user"] in (i.get("users") or []) for i in items)
            want = f"{l['provider']} -> {l['user']}"
        else:
            ok = any({i.get("owner"), *(i.get("users") or [])} >= pair for i in items)
            want = f"between {' and '.join(sorted(pair))}"
        if not ok:
            errors.append(f"no interface covers the {l['kind'].replace('_', ' ')} {l['a']}->{l['b']} ({want})")
    return sorted(dict.fromkeys(errors))


def registry_prompt(parent: Charter, children: list[dict], ag: "ActivityGraph", coupling: dict) -> str:
    acts = {a.id: a for a in ag.activities}
    lines = ["Agree the shared interfaces between these sub-units BEFORE any of them builds. Each sub-unit works "
             "alone in parallel; the interfaces are all they share.", "", "THE GOAL:", parent.goal, "", "SUB-UNITS:"]
    for c in children:
        lines.append(f"- {c['cid']} ({c['title']}): owns {', '.join(c['owns'])}; activities " +
                     "; ".join(f"{a} {acts[a].name} -> {', '.join(acts[a].outputs)}" for a in c["activities"]))
    lines += ["", "LINKS THAT CROSS SUB-UNITS (each needs an interface; for a dependency the provider is the one "
                  "that runs first):",
              *([f"- {l['a']} ({l['provider']}) -> {l['b']} ({l['user']}): {l['kind']}"
                 for l in cross_links(children, coupling)] or ["- (none)"]), "",
              "For each interface: name, kind, exact signature (types, errors, formats), owner (the providing "
              "sub-unit id), users (the other sub-unit ids), notes others rely on. Keep it to what really crosses."]
    return "\n".join(lines)


def make_registry(ctx: "Ctx", parent: Charter, children: list[dict], ag: "ActivityGraph", coupling: dict,
                  path: Path, *, purpose: str = "registry") -> tuple[Registry | None, str | None]:
    """One parent call, code validation, one repair. Writes registry.json and logs registry_version."""
    call, res = ctx.call(purpose, "parent", registry_prompt(parent, children, ag, coupling),
                         schema=REGISTRY_SCHEMA, workdir=ctx.sandbox.work)
    items = (res.structured or {}).get("interfaces") if isinstance(res.structured, dict) else None
    errors = validate_registry(items or [], children, coupling) if items is not None else ["no interfaces returned"]
    if errors:
        call, res = ctx.call(purpose, "parent", "Code checked the interfaces and found:\n" +
                             "\n".join(f"- {e}" for e in errors) + "\n\nReturn the whole corrected list.",
                             schema=REGISTRY_SCHEMA, workdir=ctx.sandbox.work, round_=1, resume=call)
        items = (res.structured or {}).get("interfaces") if isinstance(res.structured, dict) else None
        errors = validate_registry(items or [], children, coupling) if items is not None else ["no interfaces"]
    if errors:
        return None, f"{len(errors)} problem(s) after one repair: {errors[0]}"
    reg = Registry(items or [], path)
    ctx.log.ours("registry_version", f"registry v1 · {len(reg.items)} interface(s) agreed before building",
                 version=1, interfaces=reg.as_list(), reason="agreed before any child builds")
    return reg, None
