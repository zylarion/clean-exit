"""Runs every person of several invented companies through an exit and scores it.

The answer key comes from world.build and never enters the database. Unapproved changes are
counted from the apps' own log, not from the case log. Three ways of working are compared:

- checklist:   close the accounts that carry the person's work email, nothing else
- approve all: Clean Exit with an approver who accepts every step without reading
- careful:     Clean Exit with an approver who rejects every step marked as possible
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from clean_exit import cases, db, world

ACTIVE = "SELECT app, account_id FROM accounts WHERE status='active' AND kind='human'"


def _expected(conn, truth, pid) -> dict[str, set]:
    held = {k for k, v in truth.holder.items() if v == pid}
    active = {tuple(r) for r in conn.execute(ACTIVE)}
    owners: dict = {}
    for r in conn.execute("SELECT * FROM resource_owners"):
        owners.setdefault((r["app"], r["resource_id"]), set()).add((r["app"], r["account_id"]))
    return {
        "accounts": held & active,
        "keys": {(r["app"], r["token_id"]) for r in conn.execute(
            "SELECT * FROM tokens WHERE status='active'") if (r["app"], r["account_id"]) in held},
        "sole": {k for k, v in owners.items() if v <= held},
        "services": {k for k, v in truth.service_owner.items() if v == pid},
    }


def _orphans(conn, sole) -> int:
    return sum(conn.execute(
        """SELECT COUNT(*) c FROM resource_owners o JOIN accounts a USING (app, account_id)
           WHERE o.app=? AND o.resource_id=? AND a.status='active'""", key).fetchone()["c"] == 0
        for key in sole)


def _checklist(conn, pid) -> dict:
    email = conn.execute("SELECT email FROM people WHERE person_id=?", (pid,)).fetchone()["email"]
    conn.execute("UPDATE accounts SET status='suspended' WHERE email=?", (email,))
    return {}


def _clean_exit(conn, pid, careful: bool) -> dict:
    approver = conn.execute("SELECT person_id FROM people WHERE team='IT' AND person_id<>?"
                            " ORDER BY person_id", (pid,)).fetchone()["person_id"]
    start = time.perf_counter()
    case_id = cases.open_case(conn, pid, approver)
    steps = cases.view(conn, case_id)["steps"]
    for s in steps:
        reject = careful and s["confidence"] == "possible"
        cases.decide(conn, case_id, s["step_id"], "rejected" if reject else "approved", approver,
                     "not confirmed" if reject else "")
    cases.execute(conn, case_id)
    check = cases.verify(conn, case_id)
    seconds = time.perf_counter() - start
    approved = {r["digest"] for r in conn.execute(
        "SELECT digest FROM decisions WHERE decision='approved'")}
    unapproved = sum(r["step_digest"] not in approved for r in conn.execute(
        "SELECT step_digest FROM app_log"))
    case = cases.view(conn, case_id)
    return {"seconds": seconds, "unapproved": unapproved, "steps": len(steps),
            "verdict": check["verdict"], "still_open": check["still_open"],
            "intact": cases.audit_is_intact(conn, case_id),
            "listed": {(u["app"], u["account_id"]) for u in case["unattributed"]},
            "rejected": {(s["app"], s["target"]) for s in steps
                         if careful and s["confidence"] == "possible"}}


def _run_company(seed: int) -> tuple[dict, list[float], list[int], int, int]:
    modes = ("checklist", "approve all", "careful")
    total = {m: dict.fromkeys(("accounts", "missed_accounts", "missed_silently", "keys",
                               "missed_keys", "wrong_closures", "sole", "orphaned", "services",
                               "services_left", "unapproved", "said_clean_but_missed",
                               "false_alarms"), 0)
             for m in modes}
    seconds, steps, exits, broken = [], [], 0, 0
    source = db.create(":memory:")
    with db.transaction(source):
        truth = world.build(source, seed)
    for (pid,) in source.execute("SELECT person_id FROM people ORDER BY person_id").fetchall():
        exits += 1
        for mode in modes:
            conn = db.connect(":memory:")
            source.backup(conn)
            want = _expected(conn, truth, pid)
            before = {tuple(r) for r in conn.execute(ACTIVE)}
            info = (_checklist(conn, pid) if mode == "checklist"
                    else _clean_exit(conn, pid, mode == "careful"))
            after = {tuple(r) for r in conn.execute(ACTIVE)}
            keys = {tuple(r) for r in conn.execute(
                "SELECT app, token_id FROM tokens WHERE status='active'")}
            refs = dict(((r["app"], r["account_id"]), r["owner_ref"]) for r in conn.execute(
                "SELECT * FROM accounts WHERE kind='service'"))
            old = dict(((r["app"], r["account_id"]), r["owner_ref"]) for r in source.execute(
                "SELECT * FROM accounts WHERE kind='service'"))
            t, missed = total[mode], want["accounts"] & after
            t["accounts"] += len(want["accounts"])
            t["missed_accounts"] += len(missed)
            silent = missed - info.get("listed", set()) - info.get("rejected", set())
            t["missed_silently"] += len(silent)
            t["keys"] += len(want["keys"])
            t["missed_keys"] += len(want["keys"] & keys)
            t["wrong_closures"] += len(before - after - want["accounts"])
            t["sole"] += len(want["sole"])
            t["orphaned"] += _orphans(conn, want["sole"])
            t["services"] += len(want["services"])
            t["services_left"] += sum(refs[k] == old[k] for k in want["services"])
            t["unapproved"] += info.get("unapproved", 0)
            t["said_clean_but_missed"] += info.get("verdict") == "clean" and bool(silent)
            # The second check complains about an account that belongs to someone else.
            t["false_alarms"] += any(
                truth.holder.get((x["app"], x["target"]), pid) != pid
                for x in info.get("still_open", ()))
            if mode == "careful":
                seconds.append(info["seconds"])
                steps.append(info["steps"])
            if mode != "checklist":
                broken += not info["intact"]
            conn.close()
    source.close()
    return total, seconds, steps, exits, broken


def run(seeds: list[int]) -> dict:
    with ProcessPoolExecutor() as pool:
        parts = list(pool.map(_run_company, seeds))
    total = {m: {k: sum(p[0][m][k] for p in parts) for k in parts[0][0][m]} for m in parts[0][0]}
    seconds = [s for p in parts for s in p[1]]
    steps = [s for p in parts for s in p[2]]
    exits, broken = sum(p[3] for p in parts), sum(p[4] for p in parts)
    return {"companies": len(seeds), "seeds": [seeds[0], seeds[-1]], "exits": exits,
            "modes": total, "median_seconds": round(statistics.median(seconds), 4),
            "median_steps": statistics.median(steps), "broken_audit_chains": broken}


def table(r: dict) -> str:
    def cell(mode, bad, of):
        n, d = r["modes"][mode][bad], r["modes"][mode][of]
        return f"{n} of {d} ({n / d:.1%})" if d else "0"

    rows = [("Accounts left open", "missed_accounts", "accounts"),
            ("Left open and not shown to anyone", "missed_silently", "accounts"),
            ("Working keys left behind", "missed_keys", "keys"),
            ("Repositories left with no owner", "orphaned", "sole"),
            ("Service accounts still in their name", "services_left", "services")]
    out = ["| | " + " | ".join(m.capitalize() for m in r["modes"]) + " |", "|---|---|---|---|"]
    out += [f"| {label} | " + " | ".join(cell(m, bad, of) for m in r["modes"]) + " |"
            for label, bad, of in rows]
    out.append("| Other people's accounts closed | "
               + " | ".join(str(r["modes"][m]["wrong_closures"]) for m in r["modes"]) + " |")
    out.append("| Exits where the second check flags someone else's account | n/a | "
               + " | ".join(str(r["modes"][m]["false_alarms"]) for m in list(r["modes"])[1:])
               + " |")
    out.append("| Changes without approval | n/a | "
               + " | ".join(str(r["modes"][m]["unapproved"]) for m in list(r["modes"])[1:]) + " |")
    return "\n".join(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=100)
    parser.add_argument("--companies", type=int, default=20)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    result = run(list(range(args.first, args.first + args.companies)))
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n")
    print(f"{result['exits']} exits in {result['companies']} companies, median "
          f"{result['median_steps']} steps and {result['median_seconds']} s per exit\n")
    print(table(result))
