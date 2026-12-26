"""The demo in the browser must behave like the engine it was recorded from."""

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from clean_exit import cases, record

SITE = Path(__file__).parent.parent / "site"
SCRIPT = """
const R = require(process.argv[1]);
const jobs = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(jobs.map(({ kase, decisions, undo }) => {
  let status = R.run(kase, { ...R.start(kase), ...decisions });
  const first = R.verify(kase, status), refused = [];
  for (const id of undo) {
    if (R.whyNotUndo(kase, status, id)) refused.push(id); else status[id] = "undone";
  }
  return { first, refused, status, last: R.verify(kase, status) };
})));
"""


def test_the_recorded_cases_are_current():
    assert (SITE / "cases.json").read_text(encoding="utf-8") == record.dump()


def _engine(case_args, decisions, undo):
    conn, _, who, case_id = record.prepare(*case_args)
    for step_id, decision in decisions.items():
        cases.decide(conn, case_id, step_id, decision, who, "a reason")
    cases.execute(conn, case_id)

    def check():
        ids = {(s["app"], s["target"]): s["step_id"] for s in cases.view(conn, case_id)["steps"]}
        r = cases.verify(conn, case_id)
        return {"verdict": r["verdict"], "unfinished": r["unfinished_steps"],
                "stillOpen": sorted(ids[i["app"], i["target"]] for i in r["still_open"]),
                "accepted": sorted(ids[i["app"], i["target"]] for i in r["accepted"])}

    first, refused = check(), []
    for step_id in undo:
        try:
            cases.undo_step(conn, case_id, step_id, who, "a reason")
        except cases.CaseError:
            refused.append(step_id)
    status = {s["step_id"]: s["status"] for s in cases.view(conn, case_id)["steps"]}
    result = {"first": first, "refused": refused, "status": status, "last": check()}
    conn.close()
    return result


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_replay_matches_the_engine():
    rng, jobs, expected = random.Random(1), [], []
    for kase in json.loads((SITE / "cases.json").read_text(encoding="utf-8")):
        ids = [s["id"] for s in kase["steps"]]
        for n in range(25):
            pick = ["approved"] if n == 0 else ["approved", "approved", "rejected", None]
            decisions = {i: d for i in ids if (d := rng.choice(pick))}
            undo = rng.sample(ids, 4)
            jobs.append({"kase": kase, "decisions": decisions, "undo": undo})
            expected.append(_engine((kase["seed"], kase["person_id"]), decisions, undo))
    out = subprocess.run(["node", "-e", SCRIPT, str(SITE / "replay.js")], check=True,
                         input=json.dumps(jobs), capture_output=True, text=True, timeout=60)
    assert json.loads(out.stdout) == expected
