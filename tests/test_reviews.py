from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from coach.api import create_app
from coach.config import Settings
from coach.tutor import Evaluation

ORIGIN = "http://127.0.0.1"
DEMONSTRATED = "I chose a staged rollout because the customer needed a tested fallback."
FAILED = "I did not consider the deployment constraint when choosing between options."
AMBIGUOUS = "It depends what you mean."


class Clock:
    at = datetime(2026, 2, 1, 9, tzinfo=UTC)

    def __call__(self):
        return self.at


class ScriptedEvaluator:
    model_id = "test-model"

    def evaluate(self, request):
        outcome, level = {
            DEMONSTRATED: ("demonstrated", 3),
            FAILED: ("practice", 0),
            AMBIGUOUS: ("clarify", 0),
        }[request.answer]
        return Evaluation(
            skill_id=request.skill_id, proposed_level=level, outcome=outcome,
            evidence_quotes=[request.answer],
            misconception="Ignored a deployment constraint" if outcome == "practice" else None,
        )


def browser(tmp_path, clock):
    return TestClient(
        create_app(Settings(data_dir=tmp_path), evaluator=ScriptedEvaluator(), clock=clock),
        base_url=ORIGIN, headers={"Origin": ORIGIN, "X-Coach-Request": "1"},
    )


def post(client, path, data=None, code=200):
    response = client.post("/api" + path, json=data)
    assert response.status_code == code, response.text
    return response.json()


def act(client, session, action, *, skill_id=None, code=200):
    question = session["question"]
    return post(client, f"/sessions/{session['id']}/next", {
        "action": action, "question_id": question["id"] if question else None, "skill_id": skill_id,
    }, code)


def submit(client, session, answer):
    attempt = post(client, "/attempts", {"question_id": session["question"]["id"]}, 201)
    return post(client, f"/attempts/{attempt['id']}/submit", {
        "text": answer, "idempotency_key": str(uuid4()),
    })["session"]


def practice(client):
    session = post(client, "/sessions", {}, 201)
    for _ in range(3):
        session = act(client, session, "skip")
    skill_id = session["placement"]["recommended_skill_id"]
    return act(client, session, "next", skill_id=skill_id), skill_id


def review(client, skill_id=None):
    return post(client, "/sessions", {"mode": "recall", "skill_id": skill_id}, 201)


def test_recall_progress_and_audited_correction_survive_restart(tmp_path):
    clock = Clock()
    with browser(tmp_path, clock) as client:
        session, skill_id = practice(client)
        session = submit(client, session, DEMONSTRATED)
        first_question = session["question"]["text"]
        assert session["progress"]["skills"][0]["mastery_level"] is None
        assert client.get("/api/reviews/due").json() == []
        post(client, f"/sessions/{session['id']}/complete")
    clock.at += timedelta(days=2)
    with browser(tmp_path, clock) as client:
        dashboard = client.get("/api/dashboard").json()
        assert dashboard["total"] == 23
        assert dashboard["assessed"] == 0
        assert dashboard["recommendation"]["skill_id"] == skill_id
        session = review(client)
        assert session["mode"] == "recall"
        assert review(client, skill_id)["id"] == session["id"]
        assert session["question"]["text"] != first_question
        act(client, session, "hint", code=409)
        act(client, session, "explain", code=409)
        session = submit(client, session, AMBIGUOUS)
        assert session["question"]["status"] == "open"
        session = submit(client, session, DEMONSTRATED)
        assert session["progress"]["skills"][0]["mastery_level"] == 3
        assert act(client, session, "next")["status"] == "completed"
        dashboard = client.get("/api/dashboard").json()
        assert (dashboard["assessed"], dashboard["mastery_percent"]) == (1, 60)
    clock.at += timedelta(days=2)
    with browser(tmp_path, clock) as client:
        session = review(client)
        session = submit(client, session, FAILED)
        assert session["progress"]["skills"][0]["mastery_level"] == 2
        act(client, session, "next")
        detail = client.get(f"/api/skills/{skill_id}").json()
        failure = detail["evidence"][0]
        assert failure["spaced"]
        assert (failure["before"], failure["after"]) == (3, 2)
        assert detail["misconception"] == "Ignored a deployment constraint"
        assert client.get("/api/reviews/due").json()[0]["review_kind"] == "practice"
        correction = post(client, f"/assessments/{failure['id']}/override", {
            "outcome": "clarify", "level": 0, "note": "The question was misunderstood.",
        })
        assert correction["mastery_level"] == 3
        assert correction["misconception"] is None
        assert correction["evidence"][0]["outcome"] == "practice"
        assert correction["evidence"][0]["reviews"][0]["note"] == "The question was misunderstood."
        assert correction["evidence"][0]["effective_outcome"] == "clarify"
    with browser(tmp_path, clock) as client:
        detail = client.get(f"/api/skills/{skill_id}").json()
        assert detail["mastery_level"] == 3
        assert len(detail["evidence"][0]["reviews"]) == 1


def test_review_waits_for_two_other_questions_when_the_session_stays_active(tmp_path):
    clock = Clock()
    with browser(tmp_path, clock) as client:
        session, skill_id = practice(client)
        session = submit(client, session, FAILED)
        assert client.get("/api/reviews/due").json() == []
        session = act(client, session, "skip")
        assert client.get("/api/reviews/due").json() == []
        session = act(client, session, "skip")
        session = act(client, session, "skip")
        due = client.get("/api/reviews/due").json()
        assert due[0]["skill_id"] == skill_id
        assert due[0]["review_kind"] == "practice"
