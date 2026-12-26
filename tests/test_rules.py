"""The promises that make this safe to run."""

import json

import pytest

from clean_exit import cases, report
from clean_exit.discovery import discover

from .conftest import approve_all, with_trap


def apps_state(conn):
    return [[tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1,2,3")]  # noqa: S608
            for t in ("accounts", "tokens", "resource_owners")]


def first_step(conn, case_id, **want):
    return next(s for s in cases.view(conn, case_id)["steps"]
                if all(s[k] == v for k, v in want.items()))


def open_for(company, trap, who):
    conn, truth = company
    return cases.open_case(conn, with_trap(truth, conn, trap), who)


def test_planning_changes_nothing(company, it_person):
    before = apps_state(company[0])
    open_for(company, "alias", it_person)
    assert apps_state(company[0]) == before


def test_nothing_runs_without_approval(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    before = apps_state(conn)
    assert cases.execute(conn, case_id) == {}
    with pytest.raises(cases.CaseError, match="not approved"):
        cases.execute_step(conn, case_id, "S01")
    assert apps_state(conn) == before


def test_status_alone_is_not_an_approval(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    conn.execute("UPDATE steps SET status='approved'")
    with pytest.raises(cases.CaseError, match="no approval"):
        cases.execute(conn, case_id)


def test_a_step_changed_after_approval_does_not_run(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    cases.decide(conn, case_id, "S01", "approved", it_person)
    other = conn.execute("SELECT account_id FROM accounts WHERE app='directory'"
                         " ORDER BY account_id DESC").fetchone()["account_id"]
    conn.execute("UPDATE steps SET target=? WHERE step_id='S01'", (other,))
    with pytest.raises(cases.CaseError, match="changed after"):
        cases.execute(conn, case_id)


def test_a_later_rejection_wins(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    cases.decide(conn, case_id, "S01", "approved", it_person)
    cases.decide(conn, case_id, "S01", "rejected", it_person, "wait until Friday")
    assert cases.execute(conn, case_id) == {}


def test_who_can_decide(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    leaver = cases.view(conn, case_id)["person"]
    outsider = conn.execute(
        "SELECT person_id FROM people WHERE team NOT IN ('IT', ?) LIMIT 1", (leaver["team"],)
    ).fetchone()["person_id"]
    for who in (leaver["person_id"], outsider, "HR-9999"):
        with pytest.raises(cases.CaseError):
            cases.decide(conn, case_id, "S01", "approved", who)
    cases.decide(conn, case_id, "S01", "approved", leaver["manager_id"])


def test_a_rejection_needs_a_reason(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    with pytest.raises(cases.CaseError, match="say why"):
        cases.decide(conn, case_id, "S01", "rejected", it_person, "  ")


def test_last_owner_is_not_closed_before_the_handover(company, conn, it_person):
    case_id = open_for(company, "only owner of a repository", it_person)
    close = first_step(conn, case_id, action="suspend_account", app="code")
    cases.decide(conn, case_id, close["step_id"], "approved", it_person)
    assert cases.execute(conn, case_id) == {close["step_id"]: "failed"}
    assert conn.execute("SELECT status FROM accounts WHERE account_id=?",
                        (close["target"],)).fetchone()["status"] == "active"
    approve_all(conn, case_id, it_person)
    assert set(cases.execute(conn, case_id).values()) == {"done"}


def test_service_accounts_keep_running(company, conn, it_person):
    case_id = open_for(company, "service account in their name", it_person)
    step = first_step(conn, case_id, action="reassign_service")
    approve_all(conn, case_id, it_person)
    cases.execute(conn, case_id)
    row = conn.execute("SELECT * FROM accounts WHERE account_id=?", (step["target"],)).fetchone()
    assert row["status"] == "active" and row["owner_ref"] == step["params"]["owner_ref"]
    assert conn.execute("SELECT status FROM tokens WHERE account_id=?",
                        (step["target"],)).fetchone()["status"] == "active"


def test_undo_restores_everything_but_keys(company, conn, it_person):
    case_id = open_for(company, "only owner of a repository", it_person)
    before = apps_state(conn)
    approve_all(conn, case_id, it_person)
    cases.execute(conn, case_id)
    assert apps_state(conn) != before
    for s in reversed(cases.view(conn, case_id)["steps"]):
        if s["reversible"]:
            cases.undo_step(conn, case_id, s["step_id"], it_person, "wrong person")
        else:
            with pytest.raises(cases.CaseError, match="cannot be restored"):
                cases.undo_step(conn, case_id, s["step_id"], it_person, "wrong person")
    accounts, _, owners = apps_state(conn)
    assert accounts == before[0] and owners == before[2]
    assert cases.verify(conn, case_id)["verdict"] == "not clean"


def test_an_undone_step_needs_a_new_approval(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    cases.decide(conn, case_id, "S01", "approved", it_person)
    cases.execute(conn, case_id)
    cases.undo_step(conn, case_id, "S01", it_person, "too early")
    assert cases.execute(conn, case_id) == {}
    cases.decide(conn, case_id, "S01", "approved", it_person)
    assert cases.execute(conn, case_id) == {"S01": "done"}


def test_second_check_catches_what_the_plan_missed(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    email = cases.view(conn, case_id)["person"]["email"]
    approve_all(conn, case_id, it_person)
    cases.execute(conn, case_id)
    assert cases.verify(conn, case_id)["verdict"] == "clean"
    conn.execute("INSERT INTO accounts VALUES ('chat','late','late','Late',?,NULL,NULL,'human',"
                 "NULL,'active')", (email,))
    check = cases.verify(conn, case_id)
    assert check["verdict"] == "not clean" and check["still_open"][0]["target"] == "late"


def test_rejected_steps_show_up_as_exceptions(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    approve_all(conn, case_id, it_person)
    cases.decide(conn, case_id, "S01", "rejected", it_person, "legal hold")
    cases.execute(conn, case_id)
    check = cases.verify(conn, case_id)
    assert check["verdict"] == "clean with exceptions"
    assert check["accepted"][0]["note"] == "legal hold"


def test_editing_the_audit_log_is_noticed(company, conn, it_person):
    case_id = open_for(company, "alias", it_person)
    cases.decide(conn, case_id, "S01", "approved", it_person)
    assert cases.audit_is_intact(conn, case_id)
    conn.execute("UPDATE audit SET actor='someone else' WHERE event='step_approved'")
    assert not cases.audit_is_intact(conn, case_id)


def test_namesakes_are_never_more_than_possible(company, conn):
    a, b = conn.execute(
        "SELECT MIN(person_id), MAX(person_id) FROM people GROUP BY name HAVING COUNT(*)=2"
    ).fetchone()
    ids = [{(m.app, m.account_id) for m in discover(conn, p).accounts
            if m.confidence != "possible"} for p in (a, b)]
    assert not ids[0] & ids[1]


def test_second_check_does_not_blame_a_namesake(company, conn, it_person):
    """Two people share a name, and one of them kept an old contract login with no HR id."""
    pid = "HR-1037"
    assert "namesake" in company[1].traps[pid]
    case_id = cases.open_case(conn, pid, it_person)
    for s in cases.view(conn, case_id)["steps"]:
        doubt = s["confidence"] == "possible"
        cases.decide(conn, case_id, s["step_id"], "rejected" if doubt else "approved", it_person,
                     "belongs to the other one" if doubt else "")
    cases.execute(conn, case_id)
    assert cases.verify(conn, case_id)["still_open"] == []


def test_report_escapes_text_from_the_apps(company, conn, it_person):
    truth = company[1]
    pid = with_trap(truth, conn, "alias")
    conn.execute("UPDATE accounts SET login='<img src=x>|[a](b)' WHERE app='chat' AND account_id IN"
                 " (SELECT account_id FROM accounts WHERE app='chat' AND email IN"
                 " (SELECT email FROM aliases WHERE person_id=?))", (pid,))
    text = report.markdown(report.build(conn, cases.open_case(conn, pid, it_person)))
    assert "<img" not in text and "&lt;img src=x&gt;\\|\\[a\\](b)" in text


def test_answer_key_is_not_in_the_database(conn):
    dump = json.dumps([list(map(str, r)) for t in ("people", "accounts", "resources")
                       for r in conn.execute(f"SELECT * FROM {t}")])  # noqa: S608
    assert "pseudonym" not in dump and "trap" not in dump
