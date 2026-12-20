from io import BytesIO
import struct
from threading import Event
from time import monotonic, sleep
from uuid import uuid4
import wave

from fastapi.testclient import TestClient
import pytest

from coach.api import create_app
from coach.config import Settings, SpeechConfig
from coach.db import Database
from coach.speech import Speech
from coach.tutor import MockEvaluator
from test_sessions import ANSWER, HEADERS, ORIGIN, begin_answer, start, write


def wav(*segments):
    data = BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((1, 2, 16_000, 0, "NONE", ""))
        for seconds, amplitude in segments:
            audio.writeframes(struct.pack("<hh", amplitude, -amplitude) * round(8_000 * seconds))
    return data.getvalue()


def browser(path, *, evaluator=None, **speech):
    return TestClient(
        create_app(Settings(data_dir=path, speech=SpeechConfig(**{"backend": "mock", **speech})), evaluator=evaluator),
        base_url=ORIGIN, headers=HEADERS,
    )


def upload(client, path, audio, mime="audio/wav", status=202):
    response = client.post("/api" + path, files={"audio": ("mock.wav", audio, mime)})
    assert response.status_code == status, response.text
    return response.json()


def finished(client, recording):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        result = client.get(f"/api/jobs/{recording['id']}").json()
        if result["status"] not in {"recorded", "transcribing"}:
            return result
        sleep(0.025)
    pytest.fail("The local speech job did not finish")


def test_voice_correction_is_explicit_and_only_submitted_text_reaches_evaluation(tmp_path):
    class CapturingEvaluator(MockEvaluator):
        def evaluate(self, request):
            answers.append(request.answer)
            return super().evaluate(request)

    answers = []
    audio = wav((0.5, 0), (1, 3000), (2.5, 0), (1, 3000), (0.5, 0))
    with browser(tmp_path, evaluator=CapturingEvaluator()) as client:
        state = start(client)
        attempt = begin_answer(client, state)
        path = f"/attempts/{attempt['id']}"
        record = finished(client, upload(client, path + "/audio", audio))
        assert record["status"] == "transcript_ready", record
        assert record["transcript_source"] == "mock"
        assert record["metrics"]["duration_s"] == 5.5
        assert record["metrics"]["leading_silence_s"] == 0.5
        assert record["metrics"]["trailing_silence_s"] == 0.5
        assert record["metrics"]["pauses"] == [[1.5, 4.0]]
        assert record["metrics"]["speech_s"] == 2
        assert record["metrics"]["relative_rms_dbfs"] < 0
        assert client.get("/api" + path).json()["attempt"]["edited_transcript"] == ""
        assert not answers
        playable = client.get("/api" + path + "/audio", headers={"Range": "bytes=0-11"})
        assert (playable.status_code, playable.content) == (206, audio[:12])
        corrected = "Um, you know, the umbra matters. " + ANSWER
        patch = f"/recordings/{record['id']}/transcript"
        draft = {"text": corrected, "recording_id": record["id"]}
        write(client, path + "/transcript", draft, 409, method="PATCH")
        edited = write(client, patch, {"text": corrected}, method="PATCH")
        assert edited["raw_transcript"] == record["raw_transcript"]
        assert edited["metrics"]["fillers"]["um"] == edited["metrics"]["fillers"]["you know"] == 1
        assert edited["metrics"]["wpm"] == round(edited["metrics"]["words"] * 60 / 5.5, 1)
        assert write(client, path + "/transcript", draft, method="PATCH")["input_type"] == "voice"
        write(client, f"/sessions/{state['id']}/pause")
    with browser(tmp_path, evaluator=CapturingEvaluator()) as client:
        resumed = write(client, f"/sessions/{state['id']}/resume")
        assert resumed["attempt"]["has_recordings"]
        assert resumed["attempt"]["edited_transcript"] == corrected
        submission = {"idempotency_key": str(uuid4())}
        for _ in range(2):
            write(client, path + "/submit", submission)
        assert answers == [corrected]
        write(client, f"/sessions/{state['id']}/complete")
        history = client.get(f"/api/sessions/{state['id']}/recordings").json()
        assert history[0]["id"] == record["id"]
        write(client, f"/recordings/{record['id']}", method="DELETE")
        assert client.get("/api" + path + "/audio").status_code == 404
        assert client.get("/api" + path).json()["attempt"]["edited_transcript"] == corrected
        assert list((tmp_path / "recordings").glob("*.wav")) == []


def test_upload_limits_silence_corruption_and_standalone_practice(tmp_path):
    with browser(tmp_path, max_duration_seconds=2, max_upload_bytes=100_000) as client:
        path = "/voice?exercise=read&comfort_before=2"
        upload(client, path, b"<html>", "text/html", 415)
        upload(client, path, b"<html>", status=422)
        upload(client, path, wav((4, 3000)), status=413)
        corrupt = finished(client, upload(client, path, b"RIFF" + b"\x00" * 4 + b"WAVE"))
        assert corrupt["status"] == "failed"
        too_long = finished(client, upload(client, path, wav((2.1, 3000))))
        assert too_long["status"] == "failed" and "duration limit" in too_long["error"]
        silent = finished(client, upload(client, path, wav((2, 0))))
        assert silent["raw_transcript"] == ""
        assert silent["metrics"]["quality_flags"] == ["no_speech_detected"]
        assert silent["metrics"]["wpm"] is None
        correction = write(client, f"/recordings/{silent['id']}/transcript",
                           {"text": "", "comfort_after": 4}, method="PATCH")
        assert (correction["comfort_before"], correction["comfort_after"]) == (2, 4)
        assert client.get("/api/sessions").json() == []
        with Database(tmp_path / "coach.sqlite3").connect() as db:
            for table in ["attempts", "assessments", "evidence"]:
                assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_transcription_receives_canonical_pcm_without_uploaded_metadata(tmp_path, monkeypatch):
    pcm = wav((1, 3000))
    payload = b"untrusted metadata"
    chunk = b"bext" + struct.pack("<I", len(payload)) + payload
    if len(payload) % 2:
        chunk += b"\x00"
    original = pcm[:4] + struct.pack("<I", len(pcm) - 8 + len(chunk)) + pcm[8:12] + chunk + pcm[12:]
    inputs = []

    def record_pcm(self, path, cancelled):
        inputs.append(path.read_bytes())
        return "A fixture transcript."

    monkeypatch.setattr(Speech, "transcribe", record_pcm)
    with browser(tmp_path) as client:
        recording = finished(client, upload(client, "/voice?exercise=read", original))
        assert recording["status"] == "transcript_ready"
        assert inputs == [pcm]
        assert client.get(f"/api/recordings/{recording['id']}/audio").content == original


def test_failure_retry_and_cancel_preserve_audio(tmp_path, monkeypatch):
    original = Speech.transcribe
    entered, release = Event(), Event()
    invocations = []

    def transcribe(self, pcm, cancelled):
        invocations.append(1)
        if len(invocations) == 1:
            raise ValueError("Mock transcription failure")
        if len(invocations) == 2:
            entered.set()
            assert release.wait(5)
            assert cancelled()
            return "This outdated result must never be saved."
        return original(self, pcm, cancelled)

    monkeypatch.setattr(Speech, "transcribe", transcribe)
    audio = wav((1, 2000))
    with browser(tmp_path) as client:
        voice = finished(client, upload(client, "/voice?exercise=impromptu", audio))
        assert voice["status"] == "failed"
        job = f"/jobs/{voice['id']}"
        try:
            write(client, job + "/retry", expected=202)
            assert entered.wait(5)
            assert write(client, job + "/cancel")["status"] == "cancelled"
            write(client, job + "/retry", expected=202)
        finally:
            release.set()
        ready = finished(client, voice)
        assert ready["retry_count"] == 2
        assert ready["transcript_source"] == "mock"
        assert "outdated" not in ready["raw_transcript"]
        assert client.get(f"/api/recordings/{voice['id']}/audio").content == audio
    with Database(tmp_path / "coach.sqlite3").connect(write=True) as db:
        db.execute("UPDATE recordings SET status = 'transcribing'")
    with browser(tmp_path) as client:
        assert "interrupted" in client.get("/api" + job).json()["error"]
        assert client.get(f"/api/recordings/{voice['id']}/audio").content == audio


def test_text_fallback_with_unavailable_whisper(tmp_path):
    with browser(tmp_path, backend="whisper.cpp", whisper_cli="no-local-whisper", model="missing.bin") as client:
        assert client.get("/api/health").json()["stt"] == "unavailable"
        state = start(client)
        attempt = begin_answer(client, state)
        path = f"/attempts/{attempt['id']}"
        recording = finished(client, upload(client, path + "/audio", wav((0.5, 3000))))
        assert recording["status"] == "failed"
        assert "Configure whisper-cli" in recording["error"]
        assert write(client, path + "/submit", {
            "text": ANSWER, "idempotency_key": str(uuid4()),
        })["attempt"]["input_type"] == "text"
