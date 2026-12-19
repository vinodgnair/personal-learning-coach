from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .db import new_id
from .sessions import Sessions, conflict
from .speech import EXERCISES, MAX_TEXT, Speech, recognize_type


class Correction(BaseModel):
    text: str = Field(max_length=MAX_TEXT)
    comfort_after: int | None = Field(default=None, ge=1, le=5)


def mount_speech(app: FastAPI, guard, speech: Speech, sessions: Sessions):
    async def save_upload(request, **options):
        content_type = request.headers.get("content-type", "")
        if content_type.split(";", 1)[0].strip().lower() != "multipart/form-data":
            raise HTTPException(415, "Send a multipart audio file")
        limit = speech.config.max_upload_bytes

        async def bounded_stream():
            received = 0
            async for chunk in request.stream():
                received += len(chunk)
                if received > limit + 16 * 1024:
                    raise HTTPException(413, "Recording exceeds the local upload size limit")
                yield chunk

        try:
            form = await MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=0).parse()
        except MultiPartException as error:
            raise HTTPException(422, "Send a single audio file in the audio field") from error
        try:
            upload = form.get("audio")
            if not isinstance(upload, UploadFile):
                raise HTTPException(422, "Select a recording")
            if upload.size is not None and upload.size > limit:
                raise HTTPException(413, "Recording exceeds the local upload size limit")
            mime = recognize_type(upload.content_type, await upload.read(12))
            await upload.seek(0)
            return await run_in_threadpool(speech.save, new_id(), upload.file, mime, **options)
        finally:
            await form.close()

    def audio_response(record):
        path = speech.path(record)
        if not path.is_file():
            raise HTTPException(404, "The local audio file is missing")
        return FileResponse(path, media_type=record["mime"], filename=path.name,
                            content_disposition_type="inline")

    @app.get("/api/voice")
    def voice_practice():
        return {
            "exercises": [{"id": key, "title": title, "prompt": prompt}
                          for key, (title, prompt) in EXERCISES.items()],
            "recordings": speech.list(None),
            "max_duration_seconds": speech.config.max_duration_seconds,
            "stt": speech.health(),
        }

    @app.post("/api/voice", status_code=202, dependencies=guard)
    async def record_practice(request: Request, exercise: Literal["read", "familiar", "impromptu", "interview"],
                              comfort_before: int | None = Query(default=None, ge=1, le=5)):
        return await save_upload(request, exercise=exercise, comfort=comfort_before)

    @app.get("/api/attempts/{attempt_id}/recordings")
    def attempt_recordings(attempt_id: UUID):
        with speech.db.connect() as db:
            sessions._attempt(db, str(attempt_id))
        return speech.list(str(attempt_id))

    @app.get("/api/sessions/{session_id}/recordings")
    def session_recordings(session_id: UUID):
        with speech.db.connect() as db:
            session = sessions._session(db, str(session_id))
            if session["status"] != "completed":
                conflict("Finish the session before reviewing all recordings")
        return speech.for_session(str(session_id))

    @app.post("/api/attempts/{attempt_id}/audio", status_code=202, dependencies=guard)
    async def record_answer(request: Request, attempt_id: UUID):
        def validate(db):
            attempt = sessions._attempt(db, str(attempt_id))
            question, _session = sessions._active_question(db, attempt["question_id"])
            if attempt["status"] != "draft" or question["status"] != "open":
                conflict("Record audio for an open answer")
            return question["text"]

        return await save_upload(request, attempt_id=str(attempt_id), validate=validate)

    @app.get("/api/attempts/{attempt_id}/audio")
    def latest_audio(attempt_id: UUID):
        records = speech.list(str(attempt_id))
        if not records:
            raise HTTPException(404, "This attempt has no recording")
        return audio_response(records[0])

    @app.get("/api/recordings/{recording_id}/audio")
    def recording_audio(recording_id: UUID):
        return audio_response(speech.get(str(recording_id)))

    @app.patch("/api/recordings/{recording_id}/transcript", dependencies=guard)
    def correct_transcript(recording_id: UUID, body: Correction):
        return speech.edit(str(recording_id), body.text, body.comfort_after)

    @app.delete("/api/recordings/{recording_id}", dependencies=guard)
    def delete_recording(recording_id: UUID):
        speech.delete(str(recording_id))
        return {"deleted": True}

    @app.get("/api/jobs/{job_id}")
    def read_job(job_id: UUID):
        return speech.get(str(job_id))

    @app.post("/api/jobs/{job_id}/retry", status_code=202, dependencies=guard)
    def retry_job(job_id: UUID):
        return speech.action(str(job_id), "retry")

    @app.post("/api/jobs/{job_id}/cancel", dependencies=guard)
    def cancel_job(job_id: UUID):
        return speech.action(str(job_id), "cancel")
