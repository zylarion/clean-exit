"""What a model may and may not do to a plan. No network, no paid calls."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from clean_exit import cases
from clean_exit.discovery import Matcher
from clean_exit.planner import ClaudePlanner, apply_review, build_menu

from .conftest import with_trap


@pytest.fixture
def menu(company):
    conn, truth = company
    matcher = Matcher(conn)
    return build_menu(conn, matcher.find(with_trap(truth, conn, "alias")), matcher)


def test_a_model_cannot_add_change_or_drop_steps(menu):
    answer = {"summary": "", "steps": [
        {"step_id": "S99", "reason": "suspend the CEO", "doubtful": False},
        {"step_id": "S01", "reason": "ok", "doubtful": False, "target": "di-0001"}]}
    merged = apply_review(menu, answer)
    key = [(s.step_id, s.action, s.app, s.target, s.params) for s in menu]
    assert [(s.step_id, s.action, s.app, s.target, s.params) for s in merged] == key
    assert "did not comment" in merged[1].reason


def test_a_model_can_lower_confidence_but_not_raise_it(menu):
    doubt = apply_review(menu, {"steps": [{"step_id": "S01", "reason": "?", "doubtful": True}]})
    assert menu[0].confidence == "certain" and doubt[0].confidence == "possible"
    sure = {"steps": [{"step_id": "S01", "reason": "", "doubtful": False}]}
    back = apply_review(list(doubt), sure)
    assert back[0].confidence == "possible"


class Stub(BaseHTTPRequestHandler):
    stop_reason, seen = "end_turn", []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen.append(body)
        steps = json.loads(body["messages"][0]["content"])["steps"]
        text = json.dumps({"summary": "Two doubts.", "steps": [
            {"step_id": s["step_id"], "reason": "Tied by email.", "doubtful": False}
            for s in steps]})
        reply = json.dumps({
            "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                        {"type": "text", "text": text}],
            "stop_reason": Stub.stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 900, "output_tokens": 200}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *_):
        pass


@pytest.fixture
def client(monkeypatch):
    anthropic = pytest.importorskip("anthropic")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Stub.seen, Stub.stop_reason = [], "end_turn"
    yield anthropic.Anthropic(api_key="test", max_retries=0,
                              base_url=f"http://127.0.0.1:{server.server_port}")
    server.shutdown()
    server.server_close()


def test_the_real_sdk_sends_one_call_and_records_tokens(company, client, it_person):
    conn, truth = company
    case_id = cases.open_case(conn, with_trap(truth, conn, "alias"), it_person,
                              ClaudePlanner(client))
    case = cases.view(conn, case_id)
    assert len(Stub.seen) == 1
    assert Stub.seen[0]["output_config"]["format"]["type"] == "json_schema"
    assert case["usage"]["input_tokens"] == 900 and case["summary"] == "Two doubts."
    assert cases.execute(conn, case_id) == {}


def test_a_cut_off_answer_opens_no_case(company, client, it_person):
    conn, truth = company
    Stub.stop_reason = "max_tokens"
    with pytest.raises(RuntimeError, match="max_tokens"):
        cases.open_case(conn, with_trap(truth, conn, "alias"), it_person, ClaudePlanner(client))
    assert conn.execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0
