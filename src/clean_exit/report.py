"""The evidence report: what was found, who decided, what ran and what the second check saw."""

from __future__ import annotations

import json

from .cases import audit_is_intact, verify, view
from .world import COMPANY


def _cell(text) -> str:
    """Account names are typed by users, so nothing from them may act as Markdown or HTML."""
    text = " ".join(str(text or "").split())
    for char in "\\`*_[]|":
        text = text.replace(char, "\\" + char)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build(conn, case_id) -> dict:
    check = verify(conn, case_id)
    case = view(conn, case_id)
    log = [dict(r) for r in conn.execute(
        "SELECT seq, at, actor, event, detail, hash FROM audit WHERE case_id=? ORDER BY seq",
        (case_id,))]
    return {"company": COMPANY, "case": case, "check": check, "audit": log,
            "audit_intact": audit_is_intact(conn, case_id)}


def markdown(data: dict) -> str:
    case, check, person = data["case"], data["check"], data["case"]["person"]
    out = [
        f"# Exit report: {_cell(person['name'])}", "",
        "> Synthetic data. The company, the people and the accounts are invented.", "",
        f"- **Verdict:** {check['verdict']}",
        f"- **Accounts that point to nobody:** {len(case['unattributed'])}"
        + (" (listed below; look at them before you call this finished)"
           if case["unattributed"] else ""),
        f"- **Case:** {case['case_id']}, opened {case['opened_at']}",
        f"- **Person:** {person['person_id']}, {_cell(person['title'])}, {person['team']}",
        f"- **Planner:** {case['planner']}",
        f"- **Second check:** {check['checked_at']}",
        f"- **Audit log:** {len(data['audit'])} entries, "
        + ("chain intact" if data["audit_intact"] else "CHAIN BROKEN"),
        "", "## Steps", "",
        "| Step | What | Evidence | Decision | Result |", "|---|---|---|---|---|",
    ]
    for s in case["steps"]:
        d = s["decision"]
        decision = f"{d['decision']} by {d['by_name']}" if d else "none"
        if d and d["note"]:
            decision += f": {d['note']}"
        result = s["status"] + (f": {s['result']}" if s["result"] not in (None, "ok") else "")
        out.append("| " + " | ".join([
            s["step_id"], _cell(s["label"]),
            _cell(f"{s['confidence']}: {'; '.join(s['evidence'])}"), _cell(decision),
            _cell(result)]) + " |")

    out += ["", "## Second check", ""]
    if check["still_open"]:
        out += ["Still open:", ""]
        out += [f"- {i['app']} {i['target']}: {_cell(i['what'])}" for i in check["still_open"]]
    else:
        out.append("Nothing that names this person is still open without an explanation.")
    if check["accepted"]:
        out += ["", "Left open on purpose:", ""]
        out += [f"- {i['app']} {i['target']}: {_cell(i['what'])}. Accepted by "
                f"{_cell(i['accepted_by'])}: {_cell(i['note'])}" for i in check["accepted"]]
    if check["unfinished_steps"]:
        out += ["", "Steps not finished: " + ", ".join(check["unfinished_steps"]) + "."]
    if case["unattributed"]:
        out += ["", "## Accounts that point to nobody", "",
                "No evidence ties these to anyone in the company. One could belong to the person"
                " who is leaving, so someone who knows them should look.", ""]
        out += [f"- {u['app']} {u['account_id']}: {_cell(u['login'])} ({_cell(u['email'])})"
                for u in case["unattributed"]]
    out += ["", "## Audit log", "", "| # | When (UTC) | Who | Event | Step | Hash |",
            "|---|---|---|---|---|---|"]
    for i, e in enumerate(data["audit"], 1):
        step = json.loads(e["detail"]).get("step_id", "")
        out.append(f"| {i} | {e['at']} | {_cell(e['actor'])} | {_cell(e['event'])} | {step} "
                   f"| {e['hash'][:12]} |")
    out += ["", "This record can support the evidence for access removal that SOC 2 criteria CC6.2"
            " and CC6.3 ask for. It is not a compliance statement.", ""]
    return "\n".join(out)
