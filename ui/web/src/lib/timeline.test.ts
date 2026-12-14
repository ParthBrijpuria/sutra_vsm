import { describe, expect, test } from "vitest";
import type { VsmEvent } from "../api";
import { buildRows, groupByUnit, isKnown } from "./timeline";

let seq = 0;
function ev(p: Partial<VsmEvent>): VsmEvent {
  return { seq: seq++, run_id: "r", engine: "claude", src: "agent", type: "message", time: "2026-12-14T00:00:00Z",
    unit_id: null, parent_unit_id: null, turn: 0, summary: "", data: {}, meaningful: true, ...p };
}

describe("timeline", () => {
  test("tool results fold into their call; hidden events need showAll", () => {
    const evs = [ev({ type: "tool_call", data: { call_id: "c1", tool: "Bash" } }),
      ev({ type: "tool_result", data: { call_id: "c1", output: "ok" }, meaningful: false }),
      ev({ type: "thinking", meaningful: false })];
    const rows = buildRows(evs, false);
    expect(rows).toHaveLength(1);
    expect(rows[0].result?.data.output).toBe("ok");
    expect(buildRows(evs, true)).toHaveLength(2);
  });

  test("unknown event types are kept and flagged generic", () => {
    const e = ev({ type: "s3_star_audit", src: "ours", data: { verdict: "pass" } });
    expect(isKnown(e)).toBe(false);
    expect(buildRows([e], false)).toHaveLength(1);
  });

  test("no unit ids -> one flat group; unit ids -> grouped with depth", () => {
    expect(groupByUnit(buildRows([ev({}), ev({})], false))).toHaveLength(1);
    const rows = buildRows([ev({}), ev({ unit_id: "u1" }), ev({ unit_id: "u2", parent_unit_id: "u1" }), ev({ unit_id: "u1" })], false);
    const g = groupByUnit(rows);
    expect(g.map((x) => x.unit)).toEqual([null, "u1", "u2"]);
    expect(g.map((x) => x.depth)).toEqual([0, 1, 2]);
    expect(g[1].rows).toHaveLength(2);
  });
});
