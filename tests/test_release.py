from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import sys
from threading import Event, Lock, Thread
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from coach.api import create_app
from coach.config import STATIC, ModelConfig, Settings, SpeechConfig
from coach.db import Database
from coach.openai_compatible import local_base_url
from coach.speech import Speech
from coach.tutor import MockEvaluator
from test_sessions import ANSWER, HEADERS, ORIGIN, begin_answer, start, write
from test_voice import browser as voice_browser, finished, upload, wav


@pytest.fixture
def model_server():
    requests = []
    replies = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, status=200):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization"), None))
            self.reply({"data": [{"id": "omlx-fixture"}]})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), data))
            status, content = replies.pop(0)
            self.reply({"choices": [{"finish_reason": "stop", "message": {"content": content}}]}, status)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests, replies
        finally:
            server.shutdown()
            thread.join(5)


def browser(settings, evaluator=None):
    return TestClient(create_app(settings, evaluator=evaluator), base_url=ORIGIN, headers=HEADERS)


def test_openai_http_adapter_repairs_grounding_and_retries_after_restart(tmp_path, model_server, monkeypatch):
    url, requests, replies = model_server
    monkeypatch.setenv("COACH_TEST_MODEL_KEY", "fixture-secret")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    settings = Settings(data_dir=tmp_path, model=ModelConfig(
        provider="openai-compatible", base_url=url, model_id="omlx-fixture", api_key_env="COACH_TEST_MODEL_KEY",
    ))
    with browser(settings) as client:
        assert client.get("/api/health").json()["llm"] == "ready"
        replies.append((200, "A fixture explanation."))
        result = write(client, "/tutor/intent", {"text": "Explain this", "intent": "quick"})
        assert result["answer"] == "A fixture explanation."
        state = start(client)
        attempt = begin_answer(client, state)
        path = f"/attempts/{attempt['id']}"
        body = {"text": ANSWER, "idempotency_key": str(uuid4())}
        replies.append((503, "Unavailable"))
        write(client, path + "/submit", body, expected=503)
        assert client.get("/api" + path).json()["attempt"]["edited_transcript"] == ANSWER
        write(client, path + "/note", {"text": "Manual review only"}, method="PATCH")
        submitted_request = json.loads(requests[-1][2]["messages"][1]["content"])
        assert set(submitted_request) == {
            "mode", "skill_id", "question", "criteria", "target_level", "assistance_level", "answer",
            "artifact_kind", "artifact_text", "verified_facts", "experience_question", "prior_answers", "prior_evidence",
        }
        skill = submitted_request["skill_id"]
    with browser(settings) as client:
        replies.extend([
            (200, json.dumps({"skill_id": skill, "proposed_level": 1, "outcome": "demonstrated",
                              "evidence_quotes": ["fabricated quotation"]})),
            (200, json.dumps({"skill_id": skill, "proposed_level": 1, "outcome": "demonstrated",
                              "evidence_quotes": [ANSWER]})),
        ])
        first = write(client, path + "/submit", body)
        assert first["attempt"]["manual_note"] == "Manual review only"
        assert requests[-2][2]["response_format"]["type"] == "json_schema"
        assert "response_format" not in requests[-1][2]
        assert write(client, path + "/submit", body)["attempt"]["status"] == "evaluated"
        assert not replies
        assert all(endpoint in {"/v1/models", "/v1/chat/completions"} and key == "Bearer fixture-secret"
                   for endpoint, key, _ in requests)
        state = client.get("/api/export").json()
        assert len(state["tables"]["assessments"]) == 1
        assert state["tables"]["assessments"][0]["model_id"] == "omlx-fixture"
        assert state["tables"]["assessments"][0]["prompt_version"] == "tutor-policy-2.0-chat-completions-1"
        assert "fixture-secret" not in json.dumps(state)


def test_schema_fallback_and_endpoint_restrictions(tmp_path, model_server):
    for url in ["http://192.168.1.20:8011/v1", "https://api.openai.com/v1", "http://8.8.8.8/v1",
                "http://user@localhost/v1", "http://127.0.0.1/v1?token=1"]:
        with pytest.raises(ValueError):
            local_base_url(ModelConfig(base_url=url))
    assert local_base_url(ModelConfig(base_url="http://192.168.1.20:8011/v1", allow_lan=True)).endswith("/v1")
    url, requests, replies = model_server
    settings = Settings(data_dir=tmp_path, model=ModelConfig(
        provider="openai-compatible", base_url=url, model_id="omlx-fixture",
    ))
    with browser(settings) as client:
        state = start(client)
        attempt = begin_answer(client, state)
        replies.extend([(400, "unsupported schema"), (200, "invalid JSON")])
        key = str(uuid4())
        write(client, f"/attempts/{attempt['id']}/submit", {"text": ANSWER, "idempotency_key": key}, expected=503)
        assert len(requests) == 2
        assert "response_format" in requests[0][2] and "response_format" not in requests[1][2]


def test_configuration_rejects_unsafe_paths_and_invalid_lan_opt_in(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="static directory"):
        Settings(data_dir=STATIC / "private")
    with pytest.raises(ValueError, match="booleans"):
        ModelConfig(base_url="http://192.168.1.20/v1", allow_lan="false")
    with pytest.raises(ValueError, match="environment variable"):
        ModelConfig(api_key_env="invalid variable name")
    config = tmp_path / "coach.toml"
    monkeypatch.setenv("COACH_CONFIG", str(config))
    config.write_text("[app]\nportt = 8001\n", encoding="utf-8")
    with pytest.raises(ValueError, match="app section"):
        Settings.load()
    config.write_text("[model]\nallow_lan = false\n", encoding="utf-8")
    assert Settings.load().model.allow_lan is False


def test_speech_tool_does_not_inherit_model_credential(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_TEST_MODEL_KEY", "test-only-value")
    speech = Speech(Database(tmp_path / "coach.sqlite3"), SpeechConfig(), Lock(),
                    model_key_env="COACH_TEST_MODEL_KEY")
    speech.run_tool(
        [sys.executable, "-c", "import os; assert 'COACH_TEST_MODEL_KEY' not in os.environ"],
        lambda: False, "Model credential was passed to the speech process",
    )


def test_export_restore_delete_and_failed_import_preserve_data(tmp_path):
    with voice_browser(tmp_path) as client:
        state = start(client)
        attempt = begin_answer(client, state)
        pcm = wav((1, 3000))
        clip = finished(client, upload(client, f"/attempts/{attempt['id']}/audio", pcm))
        path = f"/attempts/{attempt['id']}"
        write(client, path + "/submit", {"text": ANSWER, "idempotency_key": str(uuid4())})
        write(client, f"/sessions/{state['id']}/pause")
        document = client.get("/api/export").json()
        assert document["tables"]["skill_state"]
        assert document["tables"]["curricula"][0]["version"] == "2.0"
        with ZipFile(BytesIO(client.get("/api/export?format=zip").content)) as backup:
            assert backup.read(f"audio/{clip['id']}.wav") == pcm
            assert json.loads(backup.read("state.json"))["tables"]["attempts"] == document["tables"]["attempts"]
        preview = write(client, "/state/import/preview", document)
        assert (preview["sessions"], preview["attempts"], preview["assessments"], preview["recordings"]) == (1, 1, 1, 1)
        assert client.post("/api/state/import", json=document).status_code == 422
        changed = {**document, "exported_at": "changed"}
        confirmation = {"X-Coach-State-Confirmation": preview["checksum"]}
        assert client.post("/api/state/import", json=changed, headers=confirmation).status_code == 409
        broken = json.loads(json.dumps(document))
        broken["tables"]["evidence"][0]["skill_id"] = str(uuid4())
        assert client.post("/api/state/import/preview", json=broken).status_code == 422
        assert client.get(f"/api/recordings/{clip['id']}/audio").content == pcm
        assert client.delete("/api/data").status_code == 422
        assert client.delete("/api" + path, headers={"Origin": "https://example.test"}).status_code == 403
        write(client, path, method="DELETE")
        assert client.get("/api" + path).status_code == 404
        assert client.get(f"/api/recordings/{clip['id']}/audio").status_code == 404
        assert not client.get("/api/export").json()["tables"]["evidence"]
        assert client.post("/api/state/import", json=document, headers=confirmation).status_code == 200
    with voice_browser(tmp_path) as client:
        resumed = write(client, f"/sessions/{state['id']}/resume")
        assert resumed["attempt"]["edited_transcript"] == ANSWER
        assert resumed["attempt"]["status"] == "evaluated"
        assert client.get("/api/export").json()["tables"]["skill_state"] == document["tables"]["skill_state"]
        write(client, "/data?confirmation=DELETE", method="DELETE")
        cleaned = client.get("/api/export").json()["tables"]
        assert cleaned["curricula"]
        assert all(not rows for name, rows in cleaned.items() if name not in {"curricula", "skills"})


def test_cancellation_rejects_an_inflight_result_and_allows_retry(tmp_path):
    class SlowEvaluator(MockEvaluator):
        def evaluate(self, request):
            entered.set()
            assert released.wait(8)
            return super().evaluate(request)

    entered, released = Event(), Event()
    with browser(Settings(data_dir=tmp_path), SlowEvaluator()) as client, ThreadPoolExecutor() as pool:
        attempt = begin_answer(client, start(client))
        path = f"/api/attempts/{attempt['id']}"
        body = {"text": ANSWER, "idempotency_key": str(uuid4())}
        future = pool.submit(client.post, path + "/submit", json=body)
        try:
            assert entered.wait(5)
            assert client.delete(path).status_code == 409
            result = client.post(path + "/cancel").json()
            assert result["attempt"]["status"] == "submitted"
        finally:
            released.set()
        assert future.result(timeout=5).status_code == 409
        assert client.post(path + "/submit", json=body).status_code == 200
        with Database(tmp_path / "coach.sqlite3").connect() as db:
            assert db.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == 1
def test_startup_diagnostics(tmp_path, monkeypatch, capsys):
    from coach import __main__ as startup
    from coach.config import Settings, ModelConfig, SpeechConfig
    from coach.openai_compatible import OpenAICompatibleEvaluator
    import shutil
    import uvicorn

    settings = Settings(data_dir=tmp_path)
    assert "simulated" in " ".join(startup.service_messages(settings))
    model = tmp_path / "model.bin"
    model.write_bytes(b"fixture")
    monkeypatch.setattr(shutil, "which", lambda value: "/fixture/tool")
    monkeypatch.setattr(OpenAICompatibleEvaluator, "health", lambda self: "ready")
    configured = Settings(data_dir=tmp_path, model=ModelConfig(
        provider="openai-compatible", base_url="http://127.0.0.1:8011/v1", model_id="fixture"),
        speech=SpeechConfig(backend="whisper.cpp", model=str(model)))
    assert "Configured model is ready." in startup.service_messages(configured)
    monkeypatch.setattr(OpenAICompatibleEvaluator, "health", lambda self: "unavailable")
    monkeypatch.setattr(shutil, "which", lambda value: None)
    model.unlink()
    messages = " ".join(startup.service_messages(configured))
    for key in ("speech.ffmpeg", "speech.whisper_cli", "speech.model", "model.base_url", "retry"):
        assert key in messages
    monkeypatch.setattr(startup.Settings, "load", lambda: configured)
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))
    startup.main()
    assert calls[0]["host"] == "127.0.0.1"
    assert "Coach URL: http://127.0.0.1:8000" in capsys.readouterr().out

