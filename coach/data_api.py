from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .data_store import DataStore, read_json

MAX_STATE_BYTES = 64 * 1024 * 1024


def mount_data(app: FastAPI, guard, store: DataStore):
    async def state_document(request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "Select a Coach state JSON file")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_STATE_BYTES:
                raise HTTPException(413, "The state file is larger than the 64 MiB import limit")
        try:
            return await run_in_threadpool(read_json, body)
        except (ValueError, RecursionError) as error:
            raise HTTPException(422, "The state file is not valid JSON") from error

    @app.get("/api/export")
    @app.get("/api/state/export")
    def export_data(format: Literal["json", "zip"] = "json"):
        if format == "json":
            return JSONResponse(store.export(), headers={"Content-Disposition": 'attachment; filename="coach-state.json"'})
        archive = store.archive()
        return StreamingResponse(
            iter(lambda: archive.read(128 * 1024), b""), media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="coach-backup.zip"'},
            background=BackgroundTask(archive.close),
        )

    @app.post("/api/state/import/preview", dependencies=guard)
    async def preview_import(request: Request):
        return await run_in_threadpool(store.preview, await state_document(request))

    @app.post("/api/state/import", dependencies=guard)
    async def import_state(request: Request):
        checksum = request.headers.get("x-coach-state-confirmation")
        if not checksum:
            raise HTTPException(422, "Preview the state and confirm replacement first")
        return await run_in_threadpool(store.restore, await state_document(request), checksum)

    @app.delete("/api/attempts/{attempt_id}", dependencies=guard)
    def delete_attempt(attempt_id: UUID):
        store.delete_attempt(str(attempt_id))
        return {"deleted": True}

    @app.get("/api/data/attempts")
    def list_attempts(offset: int = Query(default=0, ge=0)):
        with store.db.connect() as db:
            rows = db.execute(
                """SELECT a.id, q.text AS question, a.created_at, a.status FROM attempts a
                   JOIN questions q ON q.id = a.question_id ORDER BY a.created_at DESC, a.rowid DESC
                   LIMIT 21 OFFSET ?""", (offset,),
            ).fetchall()
        return {"attempts": [dict(row) for row in rows[:20]], "more": len(rows) > 20}

    @app.delete("/api/data", dependencies=guard)
    def delete_all(confirmation: Literal["DELETE"]):
        store.erase()
        return {"deleted": True}
