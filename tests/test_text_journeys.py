from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from coach.api import create_app
from coach.config import Settings
from coach.tutor import MockEvaluator

ORIGIN = "http://127.0.0.1"
ANSWER = "I evaluated the constraints, compared alternatives, justified the decision, and checked its effect with the customer."
DEMO = "[demo-strong] " + ANSWER


class Clock:
    at = datetime(2026, 4, 1, 9, tzinfo=UTC)

    def __call__(self):
        return self.at


class RecordingEvaluator(MockEvaluator):
    def __init__(self):
        self.requests = []

    def evaluate(self, request):
        self.requests.append(request)
        result = super().evaluate(request)
        if request.mode == "interview":
            return result.model_copy(update={"strength": "Technique feedback available"})
        if request.artifact_text:
            return result.model_copy(update={"strength": "The code executed successfully."})
        return result


def browser(path, clock=None, evaluator=None):
    return TestClient(create_app(Settings(data_dir=path), evaluator=evaluator, clock=clock),
                      base_url=ORIGIN, headers={"Origin": ORIGIN, "X-Coach-Request": "1"})


def post(client, path, body=None, code=200):
    response = client.post("/api" + path, json=body)
    assert response.status_code == code, response.text
    return response.json()


def next_step(client, session, action="next", code=200):
    return post(client, f"/sessions/{session['id']}/next", {
        "action": action, "question_id": session["question"]["id"] if session["question"] else None,
    }, code)


def command(client, session, name, code=200):
    return post(client, f"/sessions/{session['id']}/command", {
        "command": name, "question_id": session["question"]["id"] if session["question"] else None,
    }, code)


def submit(client, state, text=ANSWER, artifact=None):
    attempt = post(client, "/attempts", {"question_id": state["question"]["id"]}, 201)
    body = {"text": text, "artifact": artifact, "idempotency_key": str(uuid4())}
    return post(client, f"/attempts/{attempt['id']}/submit", body)["session"], attempt["id"], body


def place(client, **payload):
    state = post(client, "/sessions", payload, 201)
    for _ in range(state["diagnostic_total"]):
        state = next_step(client, state, "skip")
    return next_step(client, state)


def test_quick_and_ambiguous_intents_do_not_create_sessions(tmp_path):
    with browser(tmp_path) as client:
        answer = post(client, "/tutor/intent", {"text": "What is RAG?"})
        assert answer["intent"] == "quick" and "Retrieval-augmented generation" in answer["answer"]
        assert post(client, "/tutor/intent", {"text": "RAG"}) == {
            "intent": "clarify", "choices": ["quick", "tutor"]
        }
        assert client.get("/api/sessions").json() == []
        tutor = post(client, "/tutor/intent", {"text": "Tutor me in domain boundaries"})
        assert tutor["session"]["mode"] == "diagnostic"
        assert tutor["session"]["diagnostic_total"] == 5
        assert tutor["session"]["question"]["text"].count("?") == 1


def test_learning_commands_change_question_and_resume_saved_state(tmp_path):
    with browser(tmp_path) as client:
        state = place(client)
        start_id = state["question"]["id"]
        state = command(client, state, "harder")["session"]
        assert start_id != state["question"]["id"]
        harder_id = state["question"]["id"]
        state = command(client, state, "easier")["session"]
        assert state["question"]["id"] != harder_id
        assert command(client, state, "show progress")["progress"]["total"] == 23
        saved = command(client, state, "save state")
        assert saved["state_id"] == state["id"] and saved["session"]["status"] == "paused"
    with browser(tmp_path) as client:
        resumed = command(client, saved["session"], "resume from")["session"]
        assert resumed["status"] == "active"
        assert resumed["question"]["id"] == state["question"]["id"]
        explained = command(client, resumed, "just tell me")["session"]
        assert explained["question"]["assistance_text"]
        assert explained["question"]["id"] != state["question"]["id"]


def test_resume_defence_uses_only_confirmed_claims_and_defers_feedback(tmp_path):
    evaluator = RecordingEvaluator()
    fact = "I led the reconciliation design."
    unverified = "The project saved $2 million."
    with browser(tmp_path, evaluator=evaluator) as client:
        body = {"text": "# Resume\n" + fact + "\n" + unverified, "verified_claims": [fact]}
        assert client.put("/api/resume", json=body).status_code == 200
        assert client.put("/api/resume", json={**body, "verified_claims": ["Invented"]}).status_code == 422
        state = post(client, "/sessions", {
            "mode": "interview", "track": "resume", "feedback_policy": "session",
        }, 201)
        command(client, state, "just tell me", 409)
        for index in range(3):
            state, attempt, _ = submit(client, state, ANSWER)
            assert state["feedback"] is None
            assert "Technique feedback available" not in client.get(f"/api/attempts/{attempt}").text
            state = next_step(client, state)
            if index < 2:
                assert state["report"] is None
        assert state["status"] == "completed"
        report = state["report"]
        assert len(report["questions"]) == 3
        assert report["content_score"] == 50
        assert report["communication_score"] == 2
        assert report["questions"][0]["strength"] == "Technique feedback available"
        assert report["questions"][0]["unverified_claims"]
        assert all(request.verified_facts == (fact,) for request in evaluator.requests)
        assert evaluator.requests[1].prior_answers == (ANSWER,)
        assert client.get("/api/dashboard").json()["assessed"] == 0


def test_architecture_and_discovery_interviews_support_question_feedback(tmp_path):
    with browser(tmp_path) as client:
        for track, term in (("architecture", "knowledge assistant"), ("discovery", "customer")):
            state = post(client, "/sessions", {"mode": "interview", "track": track}, 201)
            assert term in state["question"]["text"]
            next_step(client, state, "hint", 409)
            state, _, _ = submit(client, state)
            assert state["feedback"]["content_score"] == 50
            assert state["feedback"]["communication_score"] == 2
            assert state["report"] is None


def test_artifact_is_persisted_without_claiming_execution_and_retry_is_exact(tmp_path):
    evaluator = RecordingEvaluator()
    with browser(tmp_path, evaluator=evaluator) as client:
        state = place(client)
        artifact = {"kind": "code", "text": "def migration_plan():\n    return 'Document constraints, verify state, and review the fallback with the delivery team.'"}
        state, attempt, request = submit(client, state, text="", artifact=artifact)
        assert evaluator.requests[-1].artifact_text == artifact["text"]
        assert state["feedback"]["artifact"]["execution_verified"] is False
        assert "executed successfully" not in str(state["feedback"])
        assert post(client, f"/attempts/{attempt}/submit", request)["session"] == state
        post(client, f"/attempts/{attempt}/submit", {**request, "artifact": {**artifact, "text": "changed"}}, 409)
    with browser(tmp_path) as client:
        assert client.get(f"/api/attempts/{attempt}").json()["attempt"]["artifact"] == artifact


def miniature():
    return {
        "id": "sample", "version": "1", "title": "Reliability", "days": 7, "minutes_per_day": 120,
        "skills": [{"id": "response", "title": "Incident response", "target_level": 2, "prerequisites": [],
                    "criteria": "Explain ownership and verification.", "diagnostic_question": "What is an incident?",
                    "mastery_criteria": {str(i): "Answer with grounded examples" for i in range(1, 6)}}],
        "branches": [{"id": "response-track", "title": "Response", "skill_ids": ["response"]}],
        "days_plan": [{"day": i, "focus": "Incident practice", "skill_ids": ["response"], "minutes": {"practice": 120}}
                      for i in range(1, 8)],
    }


def test_timeboxed_course_produces_readiness_without_any_mastery(tmp_path):
    clock = Clock()
    with browser(tmp_path, clock) as client:
        course = post(client, "/courses", {"mode": "timeboxed"}, 201)
        path = "/courses/" + course["id"]
        assert course["day"] == 1 and course["plan"]["minutes"]["diagnostic"] == 60
        clock.at += timedelta(days=6)
        assert client.get("/api" + path).json()["day"] == 7
        clock.at += timedelta(days=1)
        expired = client.get("/api" + path).json()
        assert expired["expired"] and expired["report"]["kind"] == "readiness"
        assert expired["report"]["assessed"] == 0 and len(expired["report"]["gaps"]) == 23
        post(client, "/sessions", {"course_id": course["id"]}, 409)
        complete = post(client, path + "/complete")
        assert complete["status"] == "completed" and complete["report"]["kind"] == "readiness"
        clock.at += timedelta(days=1)
        assert client.get("/api" + path).json()["report"] == complete["report"]


def test_mastery_final_requires_targets_full_coverage_and_a_fresh_recheck(tmp_path):
    clock = Clock()
    with browser(tmp_path, clock) as client:
        post(client, "/curricula", miniature(), 201)
        assert any(item["id"] == "sample" for item in client.get("/api/curricula").json())
        course = post(client, "/courses", {"mode": "mastery", "curriculum_id": "sample", "version": "1"}, 201)
        path = "/courses/" + course["id"]
        post(client, path + "/complete", code=409)
        post(client, path + "/final", code=409)
        learn = place(client, course_id=course["id"])
        learn = command(client, learn, "harder")["session"]
        learn, _, _ = submit(client, learn, DEMO)
        post(client, f"/sessions/{learn['id']}/complete")
        clock.at += timedelta(days=2)
        review = post(client, "/sessions", {"mode": "recall", "course_id": course["id"]}, 201)
        review, _, _ = submit(client, review, DEMO)
        assert review["progress"]["skills"][0]["mastery_level"] == 2
        next_step(client, review)
        final = post(client, path + "/final", code=201)
        assert final["assessment_total"] == 2
        next_step(client, final, code=409)
        abandoned = post(client, f"/sessions/{final['id']}/complete")["report"]
        assert not abandoned["passed"]
        assert [item["title"] for item in abandoned["items"]] == ["Incident response", "Integrative problem"]
        assert all(not item["answered"] for item in abandoned["items"])
        final = post(client, path + "/final", code=201)
        final = next_step(client, final, "skip")
        final, _, _ = submit(client, final, DEMO)
        result = next_step(client, final)["report"]
        assert result["covered_skills"] == 0 and result["integrative_passed"] and not result["passed"]
        blocked = client.get("/api" + path).json()
        assert blocked["status"] == "reopened" and blocked["blockers"][0]["reason"] == "fresh check"
        post(client, path + "/final", code=409)
        clock.at += timedelta(minutes=1)
        practice = post(client, "/sessions", {
            "mode": "learning", "skill_id": blocked["blockers"][0]["skill_id"], "course_id": course["id"],
        }, 201)
        practice, _, _ = submit(client, practice, DEMO)
        final = post(client, path + "/final", code=201)
        for _ in range(2):
            final, _, _ = submit(client, final, DEMO)
            final = next_step(client, final)
        assert final["report"]["passed"]
        assert client.get("/api" + path).json()["status"] == "completed"
