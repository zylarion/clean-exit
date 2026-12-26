"""Command line: seed, serve, mcp, record and a full demo that needs no browser."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import cases, db, record, report, world
from .planner import ClaudePlanner, RulesPlanner

DEFAULT_DB = Path("data/clean-exit.db")


def _seed(path: Path, seed: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.create(path)
    with db.transaction(conn):
        truth = world.build(conn, seed)
    return conn, truth


def _open(path: Path, seed: int):
    return db.connect(path) if path.exists() else _seed(path, seed)[0]


def demo(planner, seed: int) -> str:
    """One exit from start to report, in memory. Prints as it goes, returns the report."""
    conn = db.create(":memory:")
    with db.transaction(conn):
        truth = world.build(conn, seed)
    # The person with the most traps, among those who have a manager to take things over.
    managed = [r["person_id"] for r in conn.execute(
        "SELECT person_id FROM people WHERE manager_id IS NOT NULL ORDER BY person_id")]
    leaver = max(managed, key=lambda p: len(truth.traps.get(p, ())))
    approver = conn.execute(
        "SELECT person_id FROM people WHERE team='IT' AND person_id<>? ORDER BY person_id",
        (leaver,)).fetchone()["person_id"]
    case_id = cases.open_case(conn, leaver, approver, planner)
    case = cases.view(conn, case_id)
    print(f"{case['person']['name']} is leaving. {case['summary']}\n", file=sys.stderr)
    for s in case["steps"]:
        doubtful = s["confidence"] == "possible"
        print(f"  {s['step_id']} [{s['confidence']}] {s['label']}\n      {s['reason']}",
              file=sys.stderr)
        cases.decide(conn, case_id, s["step_id"], "rejected" if doubtful else "approved", approver,
                     "The manager says it belongs to someone else." if doubtful else "")
    cases.execute(conn, case_id)
    data = report.build(conn, case_id)
    print(f"\nVerdict: {data['check']['verdict']}", file=sys.stderr)
    return report.markdown(data)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="clean-exit", description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--seed", type=int, default=7, help="which invented company to build")
    parser.add_argument("--planner", choices=("rules", "claude"), default="rules")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed", help="build the invented company, replacing the current one")
    serve = sub.add_parser("serve", help="open the web app on localhost")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("mcp", help="run the MCP server over stdio")
    run = sub.add_parser("demo", help="run one exit in memory and print the report")
    run.add_argument("--out", type=Path, help="write the report here instead")
    rec = sub.add_parser("record", help="record the cases that the static demo replays")
    rec.add_argument("--out", type=Path, default=Path("site/cases.json"))
    args = parser.parse_args(argv)
    planner = ClaudePlanner() if args.planner == "claude" else RulesPlanner()

    if args.command == "seed":
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(f"{args.db}{suffix}").unlink(missing_ok=True)
        _seed(args.db, args.seed)
        print(f"Built {world.COMPANY} in {args.db}")
    elif args.command == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(create_app(_open(args.db, args.seed), planner), host="127.0.0.1",
                    port=args.port)
    elif args.command == "record":
        args.out.write_text(record.dump(), encoding="utf-8")
        print(f"Cases written to {args.out}")
    elif args.command == "mcp":
        from .mcp_server import create_server

        create_server(_open(args.db, args.seed)).run()
    else:
        text = demo(planner, args.seed)
        if args.out:
            args.out.write_text(text, encoding="utf-8")
            print(f"Report written to {args.out}", file=sys.stderr)
        else:
            print(text)


if __name__ == "__main__":
    main()
