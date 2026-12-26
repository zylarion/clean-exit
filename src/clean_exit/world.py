"""Builds an invented company of 50 people and six apps, with planted traps.

Everything here is made up. Domains end in `.example`, which RFC 2606 reserves, so no
address can belong to anyone. The answer key ("truth") is returned separately and never
written to the database, so the agent has no way to read it.
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass, field

DOMAIN = "quillmark.example"
PERSONAL = "homemail.example"
COMPANY = "Quillmark Freight (invented)"

FIRST = (
    "Ada Bruno Chiara Dmitri Elif Farah Goran Hana Imani Jonas Keiko Lars Mei Nadia Otis Priya "
    "Quentin Rosa Sven Tala Ugo Vera Wanda Xenia Yusuf Zofia Amara Bjorn Celeste Dario Esme Felix"
).split()
LAST = (
    "Abara Brandt Castell Drummond Eklund Farrow Grieg Holloway Ibarra Jansen Kaminski Lindqvist "
    "Moreau Nakata Okafor Petrov Quist Rahimi Sorensen Tanaka Ulrich Vasquez Whitlock Yilmaz Zeman"
).split()
TEAMS = {
    "Engineering": "Software Engineer",
    "Platform": "Platform Engineer",
    "IT": "IT Specialist",
    "Finance": "Analyst",
    "Sales": "Account Manager",
    "Support": "Support Agent",
}
TECHNICAL = {"Engineering", "Platform", "IT"}
PSEUDONYMS = "nightheron tinybrick saltmarsh oakpixel lowtide papermoth redkettle".split()


@dataclass
class Truth:
    """Who really holds what. Only the tests and the evaluation may look at this."""

    holder: dict[tuple[str, str], str] = field(default_factory=dict)  # (app, account) -> person
    service_owner: dict[tuple[str, str], str] = field(default_factory=dict)
    traps: dict[str, set[str]] = field(default_factory=dict)  # person -> trap names


class _Builder:
    def __init__(self, conn: sqlite3.Connection, rng: random.Random):
        self.conn, self.rng, self.truth, self.n = conn, rng, Truth(), 0

    def next_id(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n:04d}"

    def trap(self, person_id: str, name: str) -> None:
        self.truth.traps.setdefault(person_id, set()).add(name)

    def account(self, app, person, *, login=None, name=None, email=None, secondary=None,
                hr_id=None, status="active") -> str:
        account_id = self.next_id(f"{app[:2]}-")
        self.conn.execute(
            "INSERT INTO accounts VALUES (?,?,?,?,?,?,?,'human',NULL,?)",
            (app, account_id, login or person["handle"], name or person["name"], email,
             secondary, hr_id, status),
        )
        self.truth.holder[(app, account_id)] = person["person_id"]
        return account_id

    def service(self, app, person, label, owner_ref) -> str:
        account_id = self.next_id(f"{app[:2]}-")
        self.conn.execute(
            "INSERT INTO accounts VALUES (?,?,?,?,NULL,NULL,NULL,'service',?,'active')",
            (app, account_id, f"svc-{label}", f"{label} automation", owner_ref),
        )
        self.truth.service_owner[(app, account_id)] = person["person_id"]
        self.token(app, account_id, f"{label} pipeline")
        return account_id

    def token(self, app, account_id, label) -> None:
        self.conn.execute(
            "INSERT INTO tokens VALUES (?,?,?,?,'active')",
            (app, self.next_id("tk-"), account_id, label),
        )

    def resource(self, app, name, owners) -> None:
        resource_id = self.next_id("rs-")
        self.conn.execute("INSERT INTO resources VALUES (?,?,?)", (app, resource_id, name))
        for owner in owners:
            self.conn.execute(
                "INSERT INTO resource_owners VALUES (?,?,?)", (app, resource_id, owner)
            )


def _people(b: _Builder, size: int) -> list[dict]:
    rng = b.rng
    names = rng.sample([f"{f} {last}" for f in FIRST for last in LAST], size - 2)
    names += rng.sample(names, 2)  # two pairs of namesakes
    people, handles = [], {}
    teams = list(TEAMS)
    for i, name in enumerate(names):
        first, last = name.lower().split()
        base = first[0] + last
        handles[base] = handles.get(base, 0) + 1
        handle = base if handles[base] == 1 else f"{base}{handles[base]}"
        team = teams[i % len(teams)]
        people.append({
            "person_id": f"HR-{1001 + i}", "name": name, "handle": handle,
            "email": f"{handle}@{DOMAIN}", "team": team, "title": TEAMS[team],
            "manager_id": None if i < len(teams) else f"HR-{1001 + i % len(teams)}",
            "kind": "employee",
        })
    for name in names[-2:]:
        for p in people:
            if p["name"] == name:
                b.trap(p["person_id"], "namesake")
    return people


def build(conn: sqlite3.Connection, seed: int = 7, size: int = 50) -> Truth:
    rng = random.Random(seed)
    b = _Builder(conn, rng)
    people = _people(b, size)
    code_accounts: dict[str, str] = {}

    for p in people:
        pid, email = p["person_id"], p["email"]
        first, last = p["name"].lower().split()
        technical = p["team"] in TECHNICAL
        contractor = rng.random() < 0.12
        conn.execute(
            "INSERT INTO people VALUES (:person_id,:name,:email,:handle,:team,:title,"
            ":manager_id,:kind)", p,
        )
        alias = f"{first}.{last}.{pid[-2:]}@{DOMAIN}"
        documented = rng.random() < 0.7
        uses_alias = rng.random() < 0.3
        if uses_alias and documented:
            conn.execute("INSERT INTO aliases VALUES (?,?)", (alias, pid))
        if uses_alias:
            b.trap(pid, "alias" if documented else "undocumented alias")

        b.account("directory", p, email=email, hr_id=pid)
        b.account("mail", p, email=email, hr_id=pid)
        b.account("chat", p, email=alias if uses_alias else email)
        if rng.random() < 0.9:
            old = rng.random() < 0.12
            helpdesk = b.account("helpdesk", p, email=email,
                                 status="suspended" if old else "active")
            if old:  # someone closed the account and forgot its API key
                b.token("helpdesk", helpdesk, "reporting key")
                b.trap(pid, "live key on a closed account")

        if contractor:  # hired after a contract, and the first identity was never closed
            b.account("directory", p, login=f"ctr-{p['handle']}",
                      email=f"ctr-{p['handle']}@{DOMAIN}")
            b.account("chat", p, login=f"ctr-{p['handle']}", email=f"ctr-{p['handle']}@{DOMAIN}")
            b.trap(pid, "second identity from an old contract")

        if not technical:
            continue

        style = rng.random()
        personal = f"{first}{last}{rng.randint(10, 99)}@{PERSONAL}"
        if style < 0.55:
            code = b.account("code", p, email=email)
        elif style < 0.75:
            code = b.account("code", p, login=f"{first}-codes", email=personal, secondary=email)
            b.trap(pid, "personal email with a work backup")
        elif style < 0.92:
            code = b.account("code", p, login=f"{first}-codes", email=personal)
            b.trap(pid, "personal email, same name")
        else:
            nick = f"{rng.choice(PSEUDONYMS)}{rng.randint(1, 99)}"
            code = b.account("code", p, login=nick, name=nick, email=f"{nick}@{PERSONAL}")
            b.trap(pid, "pseudonym with no link to the person")
        code_accounts[pid] = code
        if rng.random() < 0.5:
            b.token("code", code, "laptop")

        cloud = b.account("cloud", p, email=email)
        if rng.random() < 0.35:
            b.token("cloud", cloud, "access key")
        if p["team"] != "Engineering" and rng.random() < 0.6:
            login = f"adm-{p['handle']}"
            admin = b.account("cloud", p, login=login, name=login)
            b.token("cloud", admin, "admin access key")
            b.trap(pid, "separate admin account")
        if rng.random() < 0.3:
            label = rng.choice(["deploy", "backup", "billing", "metrics", "invoice"])
            app = rng.choice(["code", "cloud"])
            b.service(app, p, f"{label}-{pid[-2:]}", rng.choice([email, p["handle"]]))
            b.trap(pid, "service account in their name")

    # Repositories: most have two owners, some depend on one person.
    pids = list(code_accounts)
    for i, pid in enumerate(pids):
        if rng.random() < 0.3:
            b.resource("code", f"freight-{i:02d}-solo", [code_accounts[pid]])
            b.trap(pid, "only owner of a repository")
        other = rng.choice([x for x in pids if x != pid])
        b.resource("code", f"freight-{i:02d}", [code_accounts[pid], code_accounts[other]])
    return b.truth
