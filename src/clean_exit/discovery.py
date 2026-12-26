"""Reads the six apps and works out which accounts belong to one person.

Each match keeps the evidence behind it and one of three confidence levels:

- certain:  an HR id or an email that the company itself ties to the person
- likely:   the login is built from the person's unique handle, or the full name matches
            and nobody else in the company has it
- possible: the name matches, but someone else has it too, or another signal is weak
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from .db import APPS

LEVELS = {"possible": 1, "likely": 2, "certain": 3}


@dataclass(frozen=True)
class Match:
    app: str
    account_id: str
    login: str
    display_name: str
    status: str
    confidence: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class Findings:
    person: dict
    accounts: tuple[Match, ...]
    services: tuple[dict, ...]  # service accounts that name the person as owner
    unattributed: tuple[dict, ...]  # human accounts that point to nobody in the company


def get_person(conn: sqlite3.Connection, person_id: str) -> dict:
    row = conn.execute("SELECT * FROM people WHERE person_id=?", (person_id,)).fetchone()
    if row is None:
        raise KeyError(f"no person {person_id}")
    return dict(row)


def _handle_in(handle: str, login: str) -> bool:
    return handle in re.split(r"[^a-z0-9]+", login.lower())


class Matcher:
    """Company-wide lookups, built once and reused for each person."""

    def __init__(self, conn: sqlite3.Connection):
        self.people = {r["person_id"]: dict(r) for r in conn.execute("SELECT * FROM people")}
        self.by_email = {p["email"]: pid for pid, p in self.people.items()}
        for r in conn.execute("SELECT * FROM aliases"):
            self.by_email[r["email"]] = r["person_id"]
        self.by_handle = {p["handle"]: pid for pid, p in self.people.items()}
        self.by_name: dict[str, list[str]] = {}
        for pid, p in self.people.items():
            self.by_name.setdefault(p["name"].casefold(), []).append(pid)
        self.accounts = [dict(r) for r in conn.execute(
            "SELECT * FROM accounts ORDER BY app, account_id")]
        # A personal email confirmed in one app identifies the same person in the others.
        for a in self.accounts:
            pid = self.by_email.get(a["secondary_email"] or "")
            if pid and a["email"] and a["email"] not in self.by_email:
                self.by_email[a["email"]] = pid

    def owners(self, a: dict) -> dict[str, tuple[str, tuple[str, ...]]]:
        """Everyone this account may belong to: {person_id: (confidence, evidence)}."""
        strong: dict[str, list[str]] = {}
        if a["hr_id"] in self.people:
            strong.setdefault(a["hr_id"], []).append(f"HR id {a['hr_id']}")
        for column, label in (("email", "email"), ("secondary_email", "backup email")):
            pid = self.by_email.get(a[column] or "")
            if pid:
                strong.setdefault(pid, []).append(f"{label} {a[column]}")
        if strong:
            level = "certain" if len(strong) == 1 else "possible"
            return {pid: (level, tuple(ev)) for pid, ev in strong.items()}

        for handle, pid in self.by_handle.items():
            if _handle_in(handle, a["login"]):
                evidence = [f"login {a['login']} contains the unique handle {handle}"]
                if a["display_name"].casefold() == self.people[pid]["name"].casefold():
                    evidence.append("same full name")
                return {pid: ("likely", tuple(evidence))}

        same = self.by_name.get(a["display_name"].casefold(), [])
        if len(same) == 1:
            return {same[0]: ("likely", ("same full name, and nobody else has it",))}
        return {pid: ("possible", (f"same full name, shared by {len(same)} people",))
                for pid in same}

    def service_owner(self, a: dict) -> str | None:
        ref = (a["owner_ref"] or "").lower()
        return self.by_email.get(ref) or self.by_handle.get(ref)

    def find(self, person_id: str) -> Findings:
        matches, services, unattributed = [], [], []
        for a in self.accounts:
            if a["kind"] == "service":
                if self.service_owner(a) == person_id:
                    services.append(a)
                continue
            owners = self.owners(a)
            if not owners and a["status"] == "active":
                unattributed.append(
                    {k: a[k] for k in ("app", "account_id", "login", "display_name", "email")})
            if person_id in owners:
                level, evidence = owners[person_id]
                matches.append(Match(a["app"], a["account_id"], a["login"], a["display_name"],
                                     a["status"], level, evidence))
        matches.sort(key=lambda m: (APPS.index(m.app), -LEVELS[m.confidence], m.account_id))
        return Findings(self.people[person_id], tuple(matches), tuple(services),
                        tuple(unattributed))


def discover(conn: sqlite3.Connection, person_id: str) -> Findings:
    get_person(conn, person_id)
    return Matcher(conn).find(person_id)
