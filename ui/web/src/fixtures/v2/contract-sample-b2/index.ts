// B2 contract sample (one mode): the real run 830da318 with unit_choice / unit_choice_checked events
// inserted per the event contract in docs/one_mode_plan.md. The inserts live in insert.json (see its
// "about"); this builds the RunDetail the tests and screenshots use, without copying the 2.3 MB run.
import type { RunDetail, VsmEvent } from "../../../api";
import base from "../stage4_unfold_830da318.json";
import sample from "./insert.json";

type Insert = { after: number; task_id?: string; evidence_from?: number[]; event: Partial<VsmEvent> & { type: string; data: Record<string, unknown> } };

export function contractSampleB2(): RunDetail {
  const run = JSON.parse(JSON.stringify(base)) as RunDetail;
  const bySeq = new Map(run.events.map((e) => [e.seq, e]));
  const added = new Map<number, VsmEvent[]>();
  for (const ins of (sample as { insert: Insert[] }).insert) {
    const anchor = bySeq.get(ins.after);
    if (!anchor) throw new Error(`contract-sample-b2: no event #${ins.after}`);
    const list = added.get(ins.after) ?? [];
    const data = JSON.parse(JSON.stringify(ins.event.data)) as Record<string, unknown>;
    if (ins.evidence_from && !data.evidence) {
      const from = ins.evidence_from.map((s) => bySeq.get(s)?.data ?? {});
      const inputs = from.map((d) => d.inputs).filter(Boolean).sort((a, b) => Object.keys(b).length - Object.keys(a).length)[0];
      const candidates = from.map((d) => d.candidates).find(Array.isArray);
      data.evidence = { inputs: inputs ?? {}, candidates: candidates ?? [] };
    }
    list.push({
      run_id: run.run_id, engine: anchor.engine, src: "ours", call_id: null, turn: 0, worker: null, meaningful: true,
      parent_unit_id: null, ...ins.event, data,
      task_id: ins.task_id ?? null,
      seq: Math.round((ins.after + 0.01 * (list.length + 1)) * 100) / 100,
      time: anchor.time,
      summary: ins.event.summary ?? ins.event.type,
    } as VsmEvent);
    added.set(ins.after, list);
  }
  run.events = run.events.flatMap((e) => [e, ...(added.get(e.seq) ?? [])]);
  return run;
}
