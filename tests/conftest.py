import pytest

from clean_exit import cases, db, world


@pytest.fixture
def company():
    conn = db.create(":memory:")
    with db.transaction(conn):
        truth = world.build(conn, 7)
    yield conn, truth
    conn.close()


@pytest.fixture
def conn(company):
    return company[0]


@pytest.fixture
def it_person(conn):
    return conn.execute("SELECT person_id FROM people WHERE team='IT' AND manager_id IS NOT NULL"
                        " ORDER BY person_id").fetchone()["person_id"]


def with_trap(truth, conn, name):
    managed = {r[0] for r in conn.execute(
        "SELECT person_id FROM people WHERE manager_id IS NOT NULL AND team<>'IT'")}
    return next(p for p, traps in sorted(truth.traps.items()) if name in traps and p in managed)


def approve_all(conn, case_id, who):
    for s in cases.view(conn, case_id)["steps"]:
        cases.decide(conn, case_id, s["step_id"], "approved", who)
