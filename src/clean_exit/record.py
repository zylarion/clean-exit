"""Records real cases for the static demo in site/.

The plan, the evidence and what the second check sees come from the engine. The visitor's
decisions are replayed in the browser by site/replay.js, and tests/test_demo.py checks that the
replay gives the same result as the engine.
"""

from __future__ import annotations

import json

from . import cases, db, world

CASES = (
    ("vera", 7, "HR-1007", "Old contract, forgotten key"),
    ("farah", 7, "HR-1037", "Two people, one name"),
    ("lars", 14, "HR-1008", "Admin login and a robot"),
)


def prepare(seed: int, person_id: str):
    """A fresh company with one open case. Returns (conn, truth, approver, case_id)."""
    conn = db.create(":memory:")
    with db.transaction(conn):
        truth = world.build(conn, seed)
    approver = conn.execute(
        "SELECT person_id FROM people WHERE team='IT' AND person_id<>? ORDER BY person_id",
        (person_id,)).fetchone()["person_id"]
    return conn, truth, approver, cases.open_case(conn, person_id, approver)


def _is_theirs(conn, truth, person_id, step) -> bool:
    app, target = step["app"], step["target"]
    if step["action"] == "reassign_service":
        return truth.service_owner[(app, target)] == person_id
    if step["action"] == "revoke_token":
        target = conn.execute("SELECT account_id FROM tokens WHERE app=? AND token_id=?",
                              (app, target)).fetchone()["account_id"]
    if step["action"] == "add_owner":
        return any(truth.holder[(app, r["account_id"])] == person_id for r in conn.execute(
            "SELECT account_id FROM resource_owners WHERE app=? AND resource_id=?",
            (app, target)))
    return truth.holder[(app, target)] == person_id


def _item(conn, step) -> str:
    """The short name that the demo puts on its board."""
    app, target = step["app"], step["target"]
    if step["action"] == "revoke_token":
        return conn.execute("SELECT label FROM tokens WHERE app=? AND token_id=?",
                            (app, target)).fetchone()["label"]
    if step["action"] == "add_owner":
        return conn.execute("SELECT name FROM resources WHERE app=? AND resource_id=?",
                            (app, target)).fetchone()["name"]
    return conn.execute("SELECT login FROM accounts WHERE app=? AND account_id=?",
                        (app, target)).fetchone()["login"]


def record(slug: str, seed: int, person_id: str, title: str) -> dict:
    conn, truth, approver, case_id = prepare(seed, person_id)
    case = cases.view(conn, case_id)
    seen = {(i["app"], i["target"]): i["what"]
            for i in cases.verify(conn, case_id)["still_open"]}
    steps = []
    for s in case["steps"]:
        # The app refuses to close the last owner of a repository until someone else owns it.
        needs = [] if s["action"] != "suspend_account" else [
            o["step_id"] for o in case["steps"]
            if o["action"] == "add_owner" and o["app"] == s["app"] and conn.execute(
                "SELECT 1 FROM resource_owners WHERE app=? AND resource_id=? AND account_id=?",
                (s["app"], o["target"], s["target"])).fetchone()]
        steps.append({
            "id": s["step_id"], "action": s["action"], "app": s["app"], "item": _item(conn, s),
            "label": s["label"],
            "reason": s["reason"], "confidence": s["confidence"], "evidence": s["evidence"],
            "reversible": s["reversible"], "needs": needs,
            "open": seen.pop((s["app"], s["target"]), None),
            "theirs": _is_theirs(conn, truth, person_id, s)})
    if seen:
        raise RuntimeError(f"the second check sees something the plan does not: {seen}")
    person = case["person"]
    unlinked = {(u["app"], u["account_id"]) for u in case["unattributed"]}
    result = {
        "slug": slug, "title": title, "seed": seed, "person_id": person_id,
        "name": person["name"], "team": person["team"], "role": person["title"],
        "approver": conn.execute("SELECT name FROM people WHERE person_id=?",
                                 (approver,)).fetchone()["name"],
        "steps": steps, "unattributed": len(unlinked),
        "unattributed_theirs": sum(truth.holder[k] == person_id for k in unlinked)}
    conn.close()
    return result


def dump() -> str:
    data = [record(*c) for c in CASES]
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"
