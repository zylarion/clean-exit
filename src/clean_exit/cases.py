"""An exit case: plan, decide, execute, undo, verify.

The rule that everything else depends on: a step runs only if a person approved exactly that
step. The approval stores a digest of the step's content, and the executor computes it again.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid

from . import apps
from .db import now, transaction
from .discovery import Matcher, get_person
from .planner import Planner, RulesPlanner, build_menu


class CaseError(Exception):
    """The request breaks a rule of the process."""


def _digest(case_id: str, step) -> str:
    params = step["params"]
    content = [case_id, step["step_id"], step["action"], step["app"], step["target"],
               params if isinstance(params, str) else json.dumps(params, sort_keys=True)]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def audit(conn, case_id, actor, event, detail) -> None:
    last = conn.execute("SELECT hash FROM audit WHERE case_id=? ORDER BY seq DESC LIMIT 1",
                        (case_id,)).fetchone()
    prev, at = last["hash"] if last else "0" * 64, now()
    body = json.dumps(detail, sort_keys=True, ensure_ascii=False)
    content = json.dumps([prev, case_id, at, actor, event, body])
    digest = hashlib.sha256(content.encode()).hexdigest()
    conn.execute(
        "INSERT INTO audit (case_id, at, actor, event, detail, prev_hash, hash)"
        " VALUES (?,?,?,?,?,?,?)", (case_id, at, actor, event, body, prev, digest))


def audit_is_intact(conn, case_id) -> bool:
    prev = "0" * 64
    for r in conn.execute("SELECT * FROM audit WHERE case_id=? ORDER BY seq", (case_id,)):
        content = [prev, r["case_id"], r["at"], r["actor"], r["event"], r["detail"]]
        if r["prev_hash"] != prev or r["hash"] != hashlib.sha256(
                json.dumps(content).encode()).hexdigest():
            return False
        prev = r["hash"]
    return True


def _case(conn, case_id) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    if row is None:
        raise CaseError(f"no case {case_id}")
    return row


def _step(conn, case_id, step_id) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM steps WHERE case_id=? AND step_id=?",
                       (case_id, step_id)).fetchone()
    if row is None:
        raise CaseError(f"no step {step_id} in {case_id}")
    return row


def _staff(conn, case_id, person_id) -> dict:
    """Decisions come from IT or the person's manager, never from the person leaving."""
    try:
        actor = get_person(conn, person_id)
    except KeyError as e:
        raise CaseError(str(e)) from e
    leaver = get_person(conn, _case(conn, case_id)["person_id"])
    if person_id == leaver["person_id"]:
        raise CaseError("the person who is leaving cannot decide on their own exit")
    if actor["team"] != "IT" and person_id != leaver["manager_id"]:
        raise CaseError("only IT or the person's manager can decide")
    if conn.execute("SELECT 1 FROM cases WHERE person_id=?", (person_id,)).fetchone():
        raise CaseError(f"{actor['name']} also has an exit in progress")
    return actor


def open_case(conn, person_id, opened_by, planner: Planner | None = None) -> str:
    get_person(conn, person_id)
    if conn.execute("SELECT 1 FROM cases WHERE person_id=?", (person_id,)).fetchone():
        raise CaseError("this person already has a case")
    matcher = Matcher(conn)
    findings = matcher.find(person_id)
    plan = (planner or RulesPlanner()).plan(findings, build_menu(conn, findings, matcher))
    case_id = f"EXIT-{uuid.uuid4().hex[:8]}"
    with transaction(conn):
        conn.execute("INSERT INTO cases VALUES (?,?,?,?,?,?,?,?)", (
            case_id, person_id, opened_by, now(), plan.planner, plan.summary,
            json.dumps(plan.usage), json.dumps(findings.unattributed)))
        for i, s in enumerate(plan.steps):
            conn.execute(
                "INSERT INTO steps (case_id, step_id, position, action, app, target, params, label,"
                " confidence, evidence, reason, reversible) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (case_id, s.step_id, i, s.action, s.app, s.target,
                 json.dumps(s.params, sort_keys=True), s.label, s.confidence,
                 json.dumps(s.evidence), s.reason, int(s.reversible)))
        audit(conn, case_id, opened_by, "case_opened",
              {"person_id": person_id, "planner": plan.planner, "steps": len(plan.steps)})
    return case_id


def decide(conn, case_id, step_id, decision, decided_by, note="") -> None:
    if decision not in ("approved", "rejected"):
        raise CaseError("a decision is approved or rejected")
    actor = _staff(conn, case_id, decided_by)
    if decision == "rejected" and not note.strip():
        raise CaseError("say why the step is rejected; the report needs it")
    with transaction(conn):
        step = _step(conn, case_id, step_id)
        if step["status"] not in ("proposed", "approved", "rejected", "failed", "undone"):
            raise CaseError(f"{step_id} is already {step['status']}")
        digest = _digest(case_id, step)
        conn.execute(
            "INSERT INTO decisions (case_id, step_id, decision, digest, decided_by, note, at)"
            " VALUES (?,?,?,?,?,?,?)",
            (case_id, step_id, decision, digest, decided_by, note.strip(), now()))
        conn.execute("UPDATE steps SET status=?, result=NULL WHERE case_id=? AND step_id=?",
                     (decision, case_id, step_id))
        audit(conn, case_id, decided_by, f"step_{decision}",
              {"step_id": step_id, "step": step["label"], "digest": digest,
               "by": actor["name"], "note": note.strip()})


def _approval(conn, case_id, step) -> sqlite3.Row:
    last = conn.execute(
        "SELECT * FROM decisions WHERE case_id=? AND step_id=? ORDER BY seq DESC LIMIT 1",
        (case_id, step["step_id"])).fetchone()
    if last is None or last["decision"] != "approved":
        raise CaseError(f"{step['step_id']} has no approval")
    if last["digest"] != _digest(case_id, step):
        raise CaseError(f"{step['step_id']} changed after it was approved")
    return last


def _run(conn, step, digest) -> dict:
    app, target, params = step["app"], step["target"], json.loads(step["params"])
    match step["action"]:
        case "suspend_account":
            return apps.suspend_account(conn, app, target, digest)
        case "revoke_token":
            return apps.revoke_token(conn, app, target, digest)
        case "add_owner":
            return apps.add_owner(conn, app, target, params["new_owner"], digest)
        case "reassign_service":
            return apps.set_service_owner(conn, app, target, params["owner_ref"], digest)
    raise CaseError(f"unknown action {step['action']}")


def execute_step(conn, case_id, step_id) -> str:
    """Runs one approved step. Returns its new status: done or failed."""
    try:
        with transaction(conn):
            step = _step(conn, case_id, step_id)
            if step["status"] not in ("approved", "failed"):
                raise CaseError(f"{step_id} is {step['status']}, not approved")
            approval = _approval(conn, case_id, step)
            before = _run(conn, step, approval["digest"])
            conn.execute("UPDATE steps SET status='done', result='ok', before=?"
                         " WHERE case_id=? AND step_id=?", (json.dumps(before), case_id, step_id))
            audit(conn, case_id, "executor", "step_done",
                  {"step_id": step_id, "step": step["label"], "digest": approval["digest"],
                   "approved_by": approval["decided_by"], "before": before})
        return "done"
    except apps.AppError as e:
        with transaction(conn):
            conn.execute("UPDATE steps SET status='failed', result=? WHERE case_id=? AND step_id=?",
                         (str(e), case_id, step_id))
            audit(conn, case_id, "executor", "step_failed", {"step_id": step_id, "error": str(e)})
        return "failed"


def execute(conn, case_id) -> dict[str, str]:
    """Runs every approved step, in plan order. Steps without approval are left alone."""
    _case(conn, case_id)
    ids = [r["step_id"] for r in conn.execute(
        "SELECT step_id FROM steps WHERE case_id=? AND status IN ('approved','failed')"
        " ORDER BY position", (case_id,))]
    return {step_id: execute_step(conn, case_id, step_id) for step_id in ids}


def undo_step(conn, case_id, step_id, undone_by, note) -> None:
    actor = _staff(conn, case_id, undone_by)
    if not note.strip():
        raise CaseError("say why the step is undone")
    with transaction(conn):
        step = _step(conn, case_id, step_id)
        if step["status"] != "done":
            raise CaseError(f"{step_id} has not run")
        if not step["reversible"]:
            raise CaseError("a revoked key cannot be restored; issue a new one instead")
        if step["action"] == "add_owner" and conn.execute(
            """SELECT 1 FROM steps s JOIN accounts a ON a.app=s.app AND a.account_id=s.target
               WHERE s.case_id=? AND s.action='suspend_account' AND s.status='done' AND s.app=?""",
            (case_id, step["app"])).fetchone():
            raise CaseError("undo the account suspension in this app first")
        before, digest = json.loads(step["before"]), _digest(case_id, step)
        if step["action"] == "suspend_account":
            apps.restore_account(conn, step["app"], step["target"], before, digest)
        elif step["action"] == "add_owner":
            apps.restore_owners(conn, step["app"], step["target"], before, digest)
        else:
            apps.set_service_owner(conn, step["app"], step["target"], before["owner_ref"], digest,
                                   action="restore_service_owner")
        conn.execute("UPDATE steps SET status='undone', result=? WHERE case_id=? AND step_id=?",
                     (note.strip(), case_id, step_id))
        audit(conn, case_id, undone_by, "step_undone",
              {"step_id": step_id, "step": step["label"], "by": actor["name"],
               "note": note.strip(), "restored": before})


def verify(conn, case_id) -> dict:
    """Second check. Reads the apps again and ignores what discovery and the plan concluded.

    It searches the text of every live record for anything that names the person, which is
    cruder than discovery on purpose: the two would have to be wrong in the same way.
    """
    person = get_person(conn, _case(conn, case_id)["person_id"])
    pid = person["person_id"]
    ids = {pid.casefold(), person["email"], person["handle"]}
    ids |= {r["email"] for r in conn.execute("SELECT email FROM aliases WHERE person_id=?", (pid,))}
    # Personal emails that an app lists next to a work email are the person's too.
    ids |= {r["email"] for r in conn.execute(
        "SELECT email, secondary_email FROM accounts WHERE email IS NOT NULL")
        if r["secondary_email"] in ids}
    others, other_handles = set(), set()
    for r in conn.execute("SELECT * FROM people WHERE person_id<>?", (pid,)):
        others |= {r["person_id"].casefold(), r["email"]}
        other_handles.add(r["handle"])
    others |= {r["email"] for r in conn.execute(
        "SELECT email FROM aliases WHERE person_id<>?", (pid,))}

    def names_person(*texts) -> bool:
        joined = " \n ".join(t.casefold() for t in texts if t)
        return any(re.search(rf"(?<![a-z0-9@.]){re.escape(i.casefold())}(?![a-z0-9])", joined)
                   for i in ids)

    mine, live = set(), []
    for a in conn.execute("SELECT * FROM accounts ORDER BY app, account_id"):
        fields = [a["login"], a["email"], a["secondary_email"], a["hr_id"]]
        key = (a["app"], a["account_id"])
        if a["kind"] == "service":
            if a["status"] == "active" and names_person(a["owner_ref"]):
                live.append({"app": a["app"], "target": a["account_id"],
                             "what": f"{a['login']} still names them as responsible"})
            continue
        # A namesake's account shares the name but carries the other person's email or handle.
        someone_else = (any((f or "").casefold() in others for f in fields[1:])
                        or not other_handles.isdisjoint(re.split(r"[^a-z0-9]+",
                                                                 a["login"].casefold())))
        same_name = a["display_name"].casefold() == person["name"].casefold()
        if names_person(*fields) or (same_name and not someone_else):
            mine.add(key)
            if a["status"] == "active":
                live.append({"app": a["app"], "target": a["account_id"],
                             "what": f"account {a['login']} is active"})
    for t in conn.execute("SELECT * FROM tokens WHERE status='active' ORDER BY app, token_id"):
        if (t["app"], t["account_id"]) in mine:
            live.append({"app": t["app"], "target": t["token_id"],
                         "what": f"key “{t['label']}” still works"})

    # Something still open is accepted only if a person rejected that exact step and said why.
    rejected = {(r["app"], r["target"]): r for r in conn.execute(
        """SELECT s.app, s.target, d.note, p.name FROM steps s
           JOIN decisions d ON d.seq=(SELECT MAX(seq) FROM decisions
                                      WHERE case_id=s.case_id AND step_id=s.step_id)
           JOIN people p ON p.person_id=d.decided_by
           WHERE s.case_id=? AND s.status='rejected'""", (case_id,))}
    still_open, accepted = [], []
    for item in live:
        why = rejected.get((item["app"], item["target"]))
        if why:
            accepted.append({**item, "accepted_by": why["name"], "note": why["note"]})
        else:
            still_open.append(item)
    pending = [r["step_id"] for r in conn.execute(
        "SELECT step_id FROM steps WHERE case_id=? AND status NOT IN ('done','rejected')"
        " ORDER BY position", (case_id,))]
    if still_open or pending:
        verdict = "not clean"
    else:
        verdict = "clean with exceptions" if accepted else "clean"
    result = {"verdict": verdict, "still_open": still_open, "accepted": accepted,
              "unfinished_steps": pending, "checked_at": now()}
    with transaction(conn):
        audit(conn, case_id, "verifier", "verified",
              {k: result[k] for k in ("verdict", "still_open", "accepted", "unfinished_steps")})
    return result


def view(conn, case_id) -> dict:
    case = dict(_case(conn, case_id))
    case["usage"] = json.loads(case["usage"])
    case["unattributed"] = json.loads(case["unattributed"])
    case["person"] = get_person(conn, case["person_id"])
    case["steps"] = []
    for r in conn.execute("SELECT * FROM steps WHERE case_id=? ORDER BY position", (case_id,)):
        s = dict(r)
        s["evidence"], s["params"] = json.loads(s["evidence"]), json.loads(s["params"])
        s["reversible"] = bool(s["reversible"])
        last = conn.execute(
            """SELECT d.decision, d.note, d.at, p.name AS by_name FROM decisions d
               JOIN people p ON p.person_id=d.decided_by
               WHERE d.case_id=? AND d.step_id=? ORDER BY d.seq DESC LIMIT 1""",
            (case_id, s["step_id"])).fetchone()
        s["decision"] = dict(last) if last else None
        case["steps"].append(s)
    return case
