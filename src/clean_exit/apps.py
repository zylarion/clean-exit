"""The only code that changes the simulated apps.

Every change needs a digest of the approved step. The app writes it to its own log, so an
unapproved change would be visible even if the case log said otherwise.
"""

from __future__ import annotations

import json
import sqlite3

from .db import now


class AppError(Exception):
    """The app refused the change."""


def _log(conn, app, action, target, digest, before, after) -> None:
    conn.execute(
        "INSERT INTO app_log (at, app, action, target, step_digest, before, after)"
        " VALUES (?,?,?,?,?,?,?)",
        (now(), app, action, target, digest, json.dumps(before), json.dumps(after)),
    )


def _set_account(conn, app, account_id, status, action, digest) -> dict:
    row = conn.execute(
        "SELECT status FROM accounts WHERE app=? AND account_id=?", (app, account_id)
    ).fetchone()
    if row is None:
        raise AppError(f"{app} has no account {account_id}")
    before = {"status": row["status"]}
    conn.execute(
        "UPDATE accounts SET status=? WHERE app=? AND account_id=?", (status, app, account_id)
    )
    _log(conn, app, action, account_id, digest, before, {"status": status})
    return before


def suspend_account(conn: sqlite3.Connection, app: str, account_id: str, digest: str) -> dict:
    sole = conn.execute(
        """SELECT r.name FROM resources r
           JOIN resource_owners mine ON mine.app=r.app AND mine.resource_id=r.resource_id
           WHERE r.app=? AND mine.account_id=? AND NOT EXISTS (
             SELECT 1 FROM resource_owners o JOIN accounts a
               ON a.app=o.app AND a.account_id=o.account_id
             WHERE o.app=r.app AND o.resource_id=r.resource_id
               AND o.account_id<>mine.account_id AND a.status='active')""",
        (app, account_id),
    ).fetchall()
    if sole:
        names = ", ".join(r["name"] for r in sole)
        raise AppError(f"{account_id} is the last active owner of {names}; transfer it first")
    return _set_account(conn, app, account_id, "suspended", "suspend_account", digest)


def restore_account(conn, app, account_id, before: dict, digest) -> None:
    _set_account(conn, app, account_id, before["status"], "restore_account", digest)


def revoke_token(conn, app, token_id, digest) -> dict:
    row = conn.execute(
        "SELECT status FROM tokens WHERE app=? AND token_id=?", (app, token_id)
    ).fetchone()
    if row is None:
        raise AppError(f"{app} has no key {token_id}")
    conn.execute("UPDATE tokens SET status='revoked' WHERE app=? AND token_id=?", (app, token_id))
    before = {"status": row["status"]}
    _log(conn, app, "revoke_token", token_id, digest, before, {"status": "revoked"})
    return before


def _owners(conn, app, resource_id) -> list[str]:
    return [r["account_id"] for r in conn.execute(
        "SELECT account_id FROM resource_owners WHERE app=? AND resource_id=? ORDER BY account_id",
        (app, resource_id))]


def add_owner(conn, app, resource_id, new_owner, digest) -> dict:
    active = conn.execute(
        "SELECT 1 FROM accounts WHERE app=? AND account_id=? AND status='active'", (app, new_owner)
    ).fetchone()
    if active is None:
        raise AppError(f"the new owner {new_owner} has no active account in {app}")
    before = {"owners": _owners(conn, app, resource_id)}
    conn.execute("INSERT OR IGNORE INTO resource_owners VALUES (?,?,?)",
                 (app, resource_id, new_owner))
    _log(conn, app, "add_owner", resource_id, digest, before,
         {"owners": _owners(conn, app, resource_id)})
    return before


def restore_owners(conn, app, resource_id, before: dict, digest) -> None:
    current = {"owners": _owners(conn, app, resource_id)}
    conn.execute("DELETE FROM resource_owners WHERE app=? AND resource_id=?", (app, resource_id))
    conn.executemany("INSERT INTO resource_owners VALUES (?,?,?)",
                     [(app, resource_id, o) for o in before["owners"]])
    _log(conn, app, "restore_owners", resource_id, digest, current, before)


def set_service_owner(conn, app, account_id, owner_ref, digest,
                      action="reassign_service") -> dict:
    row = conn.execute(
        "SELECT owner_ref FROM accounts WHERE app=? AND account_id=? AND kind='service'",
        (app, account_id)).fetchone()
    if row is None:
        raise AppError(f"{app} has no service account {account_id}")
    conn.execute("UPDATE accounts SET owner_ref=? WHERE app=? AND account_id=?",
                 (owner_ref, app, account_id))
    before = {"owner_ref": row["owner_ref"]}
    _log(conn, app, action, account_id, digest, before, {"owner_ref": owner_ref})
    return before
