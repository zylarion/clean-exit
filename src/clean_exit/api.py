"""Local web app. It has no login: the approver picks their name, so it stays on localhost."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import cases, report
from .planner import Planner


class OpenCase(BaseModel):
    person_id: str
    opened_by: str


class Decision(BaseModel):
    decision: Literal["approved", "rejected"]
    decided_by: str
    note: str = Field(default="", max_length=500)


class Undo(BaseModel):
    undone_by: str
    note: str = Field(max_length=500)


def create_app(conn: sqlite3.Connection, planner: Planner | None = None) -> FastAPI:
    app = FastAPI(title="Clean Exit", description="Synthetic data only.")
    # Stops another website from reaching the app through a renamed local address.
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    lock = threading.Lock()  # one connection, one request at a time

    @app.exception_handler(cases.CaseError)
    def refused(_: Request, e: cases.CaseError):
        return JSONResponse({"detail": str(e)}, status_code=409)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(Path(__file__).parent / "web" / "index.html", headers={
            "Content-Security-Policy":
                "default-src 'none'; style-src 'unsafe-inline'; script-src 'self';"
                " connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"})

    @app.get("/app.js", include_in_schema=False)
    def script():
        return FileResponse(Path(__file__).parent / "web" / "app.js",
                            media_type="text/javascript")

    @app.get("/people")
    def people():
        with lock:
            return [dict(r) for r in conn.execute(
                """SELECT p.*, c.case_id FROM people p LEFT JOIN cases c USING (person_id)
                   ORDER BY p.name, p.person_id""")]

    @app.post("/cases", status_code=201)
    def open_case(body: OpenCase):
        with lock:
            try:
                case_id = cases.open_case(conn, body.person_id, body.opened_by, planner)
            except KeyError as e:
                raise HTTPException(404, "no such person") from e
            return cases.view(conn, case_id)

    @app.get("/cases/{case_id}")
    def get_case(case_id: str):
        with lock:
            return cases.view(conn, case_id)

    @app.post("/cases/{case_id}/steps/{step_id}/decision")
    def decide(case_id: str, step_id: str, body: Decision):
        with lock:
            cases.decide(conn, case_id, step_id, body.decision, body.decided_by, body.note)
            return cases.view(conn, case_id)

    @app.post("/cases/{case_id}/execute")
    def execute(case_id: str):
        with lock:
            cases.execute(conn, case_id)
            return cases.view(conn, case_id)

    @app.post("/cases/{case_id}/steps/{step_id}/undo")
    def undo(case_id: str, step_id: str, body: Undo):
        with lock:
            cases.undo_step(conn, case_id, step_id, body.undone_by, body.note)
            return cases.view(conn, case_id)

    @app.post("/cases/{case_id}/verify")
    def verify(case_id: str):
        with lock:
            return cases.verify(conn, case_id)

    @app.get("/cases/{case_id}/report.md", response_class=PlainTextResponse)
    def get_report(case_id: str):
        with lock:
            return report.markdown(report.build(conn, case_id))

    return app
