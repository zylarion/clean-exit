import asyncio
import re

from evals.run import _run_company
from fastapi.testclient import TestClient

from clean_exit.api import create_app
from clean_exit.cli import main
from clean_exit.mcp_server import create_server

from .conftest import with_trap


def test_a_whole_exit_over_http(company, it_person):
    conn, truth = company
    http = TestClient(create_app(conn))
    pid = with_trap(truth, conn, "only owner of a repository")
    case = http.post("/cases", json={"person_id": pid, "opened_by": it_person}).json()
    base = f"/cases/{case['case_id']}"
    assert http.post(f"{base}/verify").json()["verdict"] == "not clean"
    for s in case["steps"]:
        r = http.post(f"{base}/steps/{s['step_id']}/decision",
                      json={"decision": "approved", "decided_by": it_person})
        assert r.status_code == 200
    assert {s["status"] for s in http.post(f"{base}/execute").json()["steps"]} == {"done"}
    assert http.post(f"{base}/verify").json()["verdict"] == "clean"
    assert "**Verdict:** clean" in http.get(f"{base}/report.md").text


def test_http_refusals(company, it_person):
    conn, truth = company
    http = TestClient(create_app(conn))
    assert http.post("/cases", json={"person_id": "x", "opened_by": it_person}).status_code == 404
    pid = with_trap(truth, conn, "alias")
    case = http.post("/cases", json={"person_id": pid, "opened_by": it_person}).json()
    url = f"/cases/{case['case_id']}/steps/S01/decision"
    assert http.post(url, json={"decision": "approved", "decided_by": pid}).status_code == 409
    assert http.get("/people", headers={"Host": "evil.example"}).status_code == 400
    assert http.get("/").status_code == http.get("/app.js").status_code == 200


def test_mcp_offers_no_way_to_approve(conn):
    tools = {t.name for t in asyncio.run(create_server(conn).list_tools())}
    assert tools == {"find_people", "open_exit", "get_exit", "run_approved_steps", "verify_exit",
                     "exit_report"}
    assert not any(re.search("approve$|decide|reject|undo", t) for t in tools)


def test_demo_prints_a_report(capsys):
    main(["demo"])
    out = capsys.readouterr()
    assert out.out.startswith("# Exit report") and "Verdict: clean" in out.err


def test_evaluation_keeps_its_guarantees():
    total, _, _, exits, broken = _run_company(100)
    assert exits == 50 and broken == 0
    for mode in ("approve all", "careful"):
        assert total[mode]["unapproved"] == total[mode]["orphaned"] == 0
        assert total[mode]["missed_silently"] == total[mode]["false_alarms"] == 0
    assert total["careful"]["wrong_closures"] == 0
    assert total["careful"]["missed_accounts"] < total["checklist"]["missed_accounts"]
