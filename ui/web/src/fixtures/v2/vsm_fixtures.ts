// The VSM tab's fixtures (one mode, part B1). Real runs as GET /api/runs/<id> returns them.
// ADD A FIXTURE WITH ONE LINE in VSM_FIXTURES below: every check in src/run/vsm/vsm.test.ts
// (model, every replay step, layout, captions) then runs over it too. The screenshot script
// (ui/web/scripts/vsm_screenshots.mjs) serves every *.json run in this folder and contract-sample/.
import type { RunDetail } from "../../api";
import unfold830 from "./stage4_unfold_830da318.json";
import delegate2de from "./stage2_delegate_2de459f0.json";
import execute534 from "./stage1_execute_534ae1ab.json";
import handout62f from "./goal_handout_62fd9a8d.json";
import contract from "./contract-sample/contract_sample_830da318.json";
import live4c5 from "./one_mode_calendar_4c54ba5d.json";
import fakePromote from "./fake_promote_midwork.json";
import restructure from "../stage5_restructure_run.json";
import recursive from "../stage4_recursive_run.json";

export const VSM_FIXTURES: Record<string, RunDetail> = {
  "unfold 830da318 (2 levels)": unfold830 as unknown as RunDetail,
  "delegate 2de459f0": delegate2de as unknown as RunDetail,
  "execute 534ae1ab": execute534 as unknown as RunDetail,
  "hand out 62fd9a8d (alarm, integration round)": handout62f as unknown as RunDetail,
  "CONTRACT SAMPLE (830da318 + unit_choice)": contract as unknown as RunDetail,
  "one mode live 4c54ba5d (calendar, worked itself)": live4c5 as unknown as RunDetail,
  "FAKE ENGINE: a task divides mid-work (promote)": fakePromote as unknown as RunDetail,
  "stage 5 restructure + rollback": restructure as unknown as RunDetail,
  "stage 4 recursive": recursive as unknown as RunDetail,
};
