from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from coach.api import create_app
from coach.config import Settings
from coach.db import Database
from coach.tutor import Evaluation, MockEvaluator, validate_evaluation, EvaluationInput

ORIGIN = "http://127.0.0.1"
HEADERS = {"Origin": ORIGIN, "X-Coach-Request": "1"}
ANSWER = "I owned the deployment plan and confirmed the supported rollout window with our customer."


def browser(data_dir, evaluator=None):
    return TestClient(create_app(Settings(data_dir=data_dir), evaluator=evaluator), base_url=ORIGIN, headers=HEADERS)


@pytest.fixture
def client(tmp_path):
    with browser(tmp_path) as instance:
        yield instance


def write(client, path, body=None, expected=200, *, method="POST"):
    response = client.request(method, "/api" + path, json=body)
    assert response.status_code == expected, response.text
    return response.json()


def start(client):
    return write(client, "/sessions", {}, 201)


def step(client, session, action="next", skill=None, expected=200):
    return write(client, "/sessions/" + session["id"] + "/next", {
        "action": action, "question_id": session["question"]["id"] if session["question"] else None,
        "skill_id": skill,
    }, expected)


def begin_answer(client, state):
    return write(client, "/attempts", {"question_id": state["question"]["id"]}, 201)


def answer(client, state, text=ANSWER):
    attempt = begin_answer(client, state)
    return write(client, "/attempts/" + attempt["id"] + "/submit", {
        "idempotency_key": str(uuid4()), "text": text,
    })["session"]


def finish_diagnostic(client, state):
    for _ in range(3):
        state = step(client, state, "skip")
    return state


def test_one_question_diagnostic_and_provisional_override(client):
    state = start(client)
    question_ids = set()
    for index in range(3):
        question = state["question"]
        assert question["text"].count("?") == 1
        question_ids.add(question["id"])
        step(client, state, "hint", expected=409)
        step(client, state, "explain", expected=409)
        if index == 1:
            state = step(client, state, "skip")
        else:
            state = answer(client, state, "I don't know")
            assert state["feedback"] is None
            assert state["question"]["assistance_text"] is None
            state = step(client, state)
    assert len(question_ids) == 3
    assert state["question"] is None
    placement = {item["key"]: item for item in state["placement"]["skills"]}
    assert placement["resume"]["provisional_level"] is None
    assert placement["narrative"]["provisional_level"] == 0
    state = step(client, state, skill=placement["resume"]["id"])
    assert state["mode"] == "learning"
    assert "personally owned" in state["question"]["text"]
    assert state["question"]["assistance_level"] == 0


def test_hint_then_fresh_check_is_independent(client):
    state = step(client, finish_diagnostic(client, start(client)))
    original = state["question"]["id"]
    step(client, state, "hint", expected=409)
    state = answer(client, state, "Unsure")
    state = step(client, state, "hint")
    assert state["question"]["assistance_level"] == 2
    assert state["question"]["id"] == original
    state = answer(client, state)
    assert state["attempt"]["assistance_level"] == 2
    assert state["attempt"]["parent_attempt_id"]
    state = step(client, state)
    assert state["question"]["id"] != original
    assert state["question"]["assistance_level"] == 0
    assert state["feedback"] is None


def test_two_failures_trigger_explanation_and_distinct_question(client):
    state = step(client, finish_diagnostic(client, start(client)))
    original = state["question"]["id"]
    state = step(client, answer(client, state, "Unsure"))
    assert state["question"]["id"] == original
    state = answer(client, state, "Still unsure")
    assert state["question"]["id"] != original
    assert state["question"]["assistance_text"]
    assert state["question"]["assistance_level"] == 0


def test_direct_explanation_starts_fresh_question(client):
    state = step(client, finish_diagnostic(client, start(client)))
    explained = step(client, state, "explain")
    assert explained["question"]["text"] != state["question"]["text"]
    assert explained["question"]["assistance_text"]
    assert explained["question"]["assistance_level"] == 0


def test_stale_question_action_cannot_advance_second_question(client):
    state = start(client)
    following = step(client, state, "skip")
    step(client, state, "skip", expected=409)
    assert client.get("/api/sessions/" + state["id"]).json()["question"]["id"] == following["question"]["id"]


def test_local_write_requires_host_origin_and_custom_header(client):
    assert client.post("/api/sessions", json={}, headers={"Origin": "http://example.test"}).status_code == 403
    assert client.post("/api/sessions", json={}, headers={"X-Coach-Request": ""}).status_code == 403
    assert client.post("/api/sessions", json={}, headers={"Host": "example.test"}).status_code == 400
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    response = client.get("/api/export")
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def test_pause_and_resume_after_restart(tmp_path):
    with browser(tmp_path) as client:
        state = start(client)
        attempt = begin_answer(client, state)
        write(client, "/attempts/" + attempt["id"] + "/transcript", {"text": ANSWER}, method="PATCH")
        assert write(client, "/sessions/" + state["id"] + "/pause")["status"] == "paused"
    with browser(tmp_path) as client:
        assert client.get("/api/sessions").json()[0]["id"] == state["id"]
        restored = write(client, "/sessions/" + state["id"] + "/resume")
        assert restored["question"]["id"] == state["question"]["id"]
        assert restored["attempt"]["edited_transcript"] == ANSWER


class InterruptOnce(MockEvaluator):
    def __init__(self):
        self.calls = 0

    def evaluate(self, request):
        self.calls += 1
        if self.calls == 1:
            raise ConnectionError("Simulated model interruption")
        return super().evaluate(request)


def test_retry_after_restart_and_duplicate_submit_commit_once(tmp_path):
    evaluator = InterruptOnce()
    with browser(tmp_path, evaluator) as client:
        attempt = begin_answer(client, start(client))
        path = "/attempts/" + attempt["id"]
        body = {"idempotency_key": str(uuid4()), "text": ANSWER}
        write(client, path + "/submit", body, 503)
        saved = client.get("/api" + path).json()["attempt"]
        assert saved["status"] == "submitted"
        assert saved["edited_transcript"] == ANSWER
        assert saved["idempotency_key"] == body["idempotency_key"]
    with browser(tmp_path, evaluator) as client:
        result = write(client, path + "/submit", body)
        assert result["attempt"]["status"] == "evaluated"
        assert write(client, path + "/submit", body) == result
        write(client, path + "/submit", {**body, "text": "Changed answer"}, 409)
    assert evaluator.calls == 2
    with Database(tmp_path / "coach.sqlite3").connect() as db:
        assert db.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == 1


def test_diagnostic_timebox_leaves_untested_skills_unassessed(tmp_path):
    with browser(tmp_path) as client:
        state = start(client)
        with Database(tmp_path / "coach.sqlite3").connect(write=True) as db:
            db.execute(
                "UPDATE sessions SET started_at = ? WHERE id = ?",
                ((datetime.now(UTC) - timedelta(minutes=61)).isoformat(), state["id"]),
            )
        expired = client.get("/api/sessions/" + state["id"]).json()
        assert expired["question"] is None
        assert all(skill["provisional_level"] is None for skill in expired["placement"]["skills"])
        assert step(client, expired)["mode"] == "learning"


def test_evaluation_rejects_invented_quotes():
    request = EvaluationInput("learning", "skill", "Question?", "Criteria", 3, 0, "Actual answer")
    with pytest.raises(ValueError, match="does not match"):
        validate_evaluation(Evaluation(
            skill_id="skill", proposed_level=1, outcome="demonstrated", evidence_quotes=["Invented answer"]
        ), request)
