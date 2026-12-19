from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import LOOPBACK, ROOT, STATIC, Settings
from .curriculum import CurriculumConflict, Identifier, Level, import_curriculum
from .data_api import mount_data
from .data_store import DataStore
from .db import Database
from .learning import dashboard, due_reviews, override, skill_detail
from .openai_compatible import ModelUnavailable, OpenAICompatibleEvaluator
from .sessions import SessionError, Sessions
from .speech import Speech
from .speech_api import mount_speech
from .text_content import CourseMode, FeedbackPolicy, InterviewTrack, explanation_input, intent_for, requested_branch
from .text_journeys import course_row, course_view, create_course, document_for, read_resume, readiness, save_resume
from .tutor import Evaluator, MockEvaluator, Outcome, PILOT_CURRICULUM


class StartSession(BaseModel):
    curriculum_id: Identifier = PILOT_CURRICULUM[0]
    curriculum_version: Identifier = PILOT_CURRICULUM[1]
    branch_id: Identifier | None = None
    mode: Literal["diagnostic", "learning", "recall", "interview"] = "diagnostic"
    skill_id: UUID | None = None
    course_id: UUID | None = None
    track: InterviewTrack = "architecture"
    feedback_policy: FeedbackPolicy = "question"


class NextAction(BaseModel):
    action: Literal["next", "hint", "skip", "explain"]
    question_id: UUID | None = None
    skill_id: UUID | None = None


class StartAttempt(BaseModel):
    question_id: UUID
    input_type: Literal["text"] = "text"
    parent_attempt_id: UUID | None = None


class Artifact(BaseModel):
    kind: Literal["text", "code", "diagram"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=20000)]

    @property
    def payload(self) -> dict:
        if not self.text.strip():
            raise HTTPException(422, "Enter the artifact content")
        return self.model_dump()


class Draft(BaseModel):
    text: str = Field(max_length=20_000)
    artifact: Artifact | None = None
    recording_id: UUID | None = None


class Submission(BaseModel):
    text: str | None = Field(default=None, max_length=20_000)
    idempotency_key: UUID
    artifact: Artifact | None = None


class ManualNote(BaseModel):
    text: str = Field(max_length=4000)


class Intent(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    intent: Literal["auto", "quick", "tutor"] = "auto"
    curriculum_id: Identifier = PILOT_CURRICULUM[0]
    version: Identifier = PILOT_CURRICULUM[1]
    branch_id: Identifier | None = None
    course_id: UUID | None = None


class NewCourse(BaseModel):
    mode: CourseMode
    curriculum_id: Identifier = PILOT_CURRICULUM[0]
    version: Identifier = PILOT_CURRICULUM[1]


class LearnerCommand(BaseModel):
    command: Literal["show progress", "harder", "easier", "just tell me", "save state", "resume from"]
    question_id: UUID | None = None
    state_id: UUID | None = None


class ResumeProfile(BaseModel):
    text: str = Field(max_length=30_000)
    verified_claims: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]] = Field(
        default_factory=list, max_length=25
    )


class AssessmentOverride(BaseModel):
    outcome: Outcome
    level: Level
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    quote: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None


def local_write(request: Request) -> None:
    origin = f"{request.url.scheme}://{request.headers['host']}"
    if request.headers.get("origin") != origin or request.headers.get("x-coach-request") != "1":
        raise HTTPException(403, "Writes require the local Coach interface")


def create_app(settings: Settings | None = None, *, evaluator: Evaluator | None = None,
               clock: Callable[[], datetime] | None = None) -> FastAPI:
    settings = settings or Settings.load()
    if evaluator is None:
        if settings.model.provider == "mock":
            evaluator = MockEvaluator()
        elif settings.model.provider == "openai-compatible":
            evaluator = OpenAICompatibleEvaluator(settings.model)
        else:
            raise ValueError("model.provider must be mock or openai-compatible")
    db = Database(settings.data_dir / "coach.sqlite3")
    sessions = Sessions(db, evaluator, clock)
    speech = Speech(db, settings.speech, sessions.inference_lock, model_key_env=settings.model.api_key_env)
    bundled = json.loads((ROOT / "CURRICULUM.json").read_text(encoding="utf-8-sig"))
    data_store = DataStore(db, speech, bundled, sessions.clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.initialize()
        with db.connect(write=True) as connection:
            import_curriculum(connection, bundled)
        data_store.recover_audio()
        speech.start()
        try:
            yield
        finally:
            speech.stop()

    app = FastAPI(
        title="Personal Learning & Interview Coach", lifespan=lifespan,
        docs_url=None, redoc_url=None,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[LOOPBACK, "localhost"])
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    guard = [Depends(local_write)]
    mount_speech(app, guard, speech, sessions)
    mount_data(app, guard, data_store)

    @app.middleware("http")
    async def protect_responses(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(SessionError)
    async def session_error(_request: Request, error: SessionError):
        return JSONResponse({"detail": str(error)}, status_code=error.status)

    @app.exception_handler(LookupError)
    async def unknown_record(_request: Request, error: LookupError):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    def health():
        with db.connect() as connection:
            connection.execute("SELECT 1 FROM schema_migrations").fetchone()
        llm = evaluator.health() if isinstance(evaluator, OpenAICompatibleEvaluator) else "mock"
        return {"database": "ready", "llm": llm, "stt": speech.health()}

    @app.get("/api/settings")
    def read_settings():
        return {"model": {"provider": settings.model.provider, "id": evaluator.model_id},
                "speech": {"backend": settings.speech.backend}}

    @app.post("/api/curricula", status_code=201, dependencies=guard)
    def add_curriculum(document: dict):
        try:
            with db.connect(write=True) as connection:
                curriculum = import_curriculum(connection, document)
            return {"id": curriculum.id, "version": curriculum.version}
        except ValidationError as error:
            raise HTTPException(422, error.errors(include_url=False, include_context=False, include_input=False)) from error
        except CurriculumConflict as error:
            raise HTTPException(409, str(error)) from error

    @app.get("/api/curricula/{curriculum_id}")
    def read_curriculum(curriculum_id: Identifier, version: Identifier | None = None):
        with db.connect() as connection:
            if version:
                row = connection.execute(
                    "SELECT document FROM curricula WHERE id = ? AND version = ?", (curriculum_id, version)
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT document FROM curricula WHERE id = ? ORDER BY imported_at DESC LIMIT 1", (curriculum_id,)
                ).fetchone()
        if row is None:
            raise HTTPException(404, "Curriculum not found")
        return json.loads(row["document"])

    @app.get("/api/curricula")
    def list_curricula():
        with db.connect() as connection:
            return [
                {"id": row["id"], "version": row["version"], "title": json.loads(row["document"])["title"]}
                for row in connection.execute("SELECT id, version, document FROM curricula ORDER BY imported_at, id")
            ]

    @app.get("/api/sessions")
    def list_sessions():
        return sessions.list_open()

    @app.post("/api/sessions", status_code=201, dependencies=guard)
    def start_session(body: StartSession):
        course_id = str(body.course_id) if body.course_id else None
        if body.mode == "recall":
            return sessions.start_review(str(body.skill_id) if body.skill_id else None, course_id)
        if body.mode == "learning":
            if body.skill_id is None:
                raise HTTPException(422, "Choose a skill to practise")
            return sessions.start_practice(str(body.skill_id), course_id)
        if body.mode == "interview":
            return sessions.start_interview((body.curriculum_id, body.curriculum_version), body.track,
                                            body.feedback_policy, course_id)
        return sessions.create(body.curriculum_id, body.curriculum_version, body.branch_id, course_id)

    @app.post("/api/tutor/intent", dependencies=guard)
    def handle_intent(body: Intent):
        intent = intent_for(body.text) if body.intent == "auto" else body.intent
        if intent == "clarify":
            return {"intent": "clarify", "choices": ["quick", "tutor"]}
        if intent == "tutor":
            course_id = str(body.course_id) if body.course_id else None
            with db.connect() as connection:
                course = course_row(connection, course_id) if course_id else None
                curriculum = (course["curriculum_id"], course["curriculum_version"]) if course else (
                    body.curriculum_id, body.version,
                )
                branch = body.branch_id or requested_branch(document_for(connection, *curriculum), body.text)
            return {"intent": "tutor", "session": sessions.create(*curriculum, branch, course_id)}
        with db.connect() as connection:
            document = document_for(connection, body.curriculum_id, body.version)
        explain = getattr(evaluator, "explain", MockEvaluator().explain)
        try:
            with sessions.inference_lock:
                answer = explain(explanation_input(body.text, document))
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 4000:
                raise ValueError("The model returned an invalid explanation")
        except ModelUnavailable as error:
            raise HTTPException(503, str(error)) from error
        except (OSError, RuntimeError, ValueError) as error:
            raise HTTPException(503, "Explanation is temporarily unavailable") from error
        return {"intent": "quick", "answer": answer}

    @app.get("/api/resume")
    def get_resume():
        with db.connect() as connection:
            return read_resume(connection)

    @app.put("/api/resume", dependencies=guard)
    def put_resume(body: ResumeProfile):
        try:
            with db.connect(write=True) as connection:
                return save_resume(connection, body.text, body.verified_claims)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/api/courses")
    def list_courses():
        with db.connect() as connection:
            rows = connection.execute("SELECT * FROM courses ORDER BY started_at DESC, rowid DESC LIMIT 20").fetchall()
            return [course_view(connection, course, sessions.clock()) for course in rows]

    @app.post("/api/courses", status_code=201, dependencies=guard)
    def start_course(body: NewCourse):
        with db.connect(write=True) as connection:
            current = sessions.clock()
            return course_view(connection, create_course(connection, body.curriculum_id, body.version, body.mode, current), current)

    @app.get("/api/courses/{course_id}")
    def get_course(course_id: UUID):
        with db.connect() as connection:
            return course_view(connection, course_row(connection, str(course_id)), sessions.clock())

    @app.post("/api/courses/{course_id}/complete", dependencies=guard)
    def complete_course(course_id: UUID):
        with db.connect(write=True) as connection:
            current = sessions.clock()
            course = course_row(connection, str(course_id))
            if course["status"] != "completed":
                if course["mode"] == "mastery":
                    raise HTTPException(409, "A mastery course ends after a passing mixed final assessment")
                evaluating = connection.execute(
                    """SELECT 1 FROM attempts t JOIN questions q ON q.id = t.question_id
                       JOIN sessions s ON s.id = q.session_id
                       WHERE s.course_id = ? AND t.status = 'evaluating' LIMIT 1""",
                    (str(course_id),),
                ).fetchone()
                if evaluating:
                    raise HTTPException(409, "Wait for the current assessment to finish")
                report = readiness(connection, course, current)
                connection.execute(
                    "UPDATE courses SET status = 'completed', ended_at = ?, report_json = ? WHERE id = ?",
                    (current.isoformat(), json.dumps(report), str(course_id)),
                )
            return course_view(connection, course_row(connection, str(course_id)), current)

    @app.post("/api/courses/{course_id}/final", status_code=201, dependencies=guard)
    def start_final(course_id: UUID):
        return sessions.start_final(str(course_id))

    @app.get("/api/dashboard")
    def read_dashboard(curriculum_id: Identifier = PILOT_CURRICULUM[0],
                       version: Identifier = PILOT_CURRICULUM[1]):
        try:
            with db.connect() as connection:
                return dashboard(connection, sessions.clock(), curriculum_id, version)
        except LookupError as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/api/reviews/due")
    def read_due_reviews():
        with db.connect() as connection:
            return due_reviews(connection, sessions.clock())

    @app.get("/api/skills/{skill_id}")
    def read_skill(skill_id: UUID):
        try:
            with db.connect() as connection:
                return skill_detail(connection, str(skill_id))
        except LookupError as error:
            raise HTTPException(404, str(error)) from error

    @app.post("/api/assessments/{assessment_id}/override", dependencies=guard)
    def correct_assessment(assessment_id: UUID, body: AssessmentOverride):
        try:
            with db.connect(write=True) as connection:
                return override(connection, str(assessment_id), body.outcome, body.level,
                                body.quote, body.note, sessions.clock())
        except LookupError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/api/sessions/{session_id}")
    def read_session(session_id: UUID):
        return sessions.get(str(session_id))

    @app.post("/api/sessions/{session_id}/pause", dependencies=guard)
    def pause_session(session_id: UUID):
        return sessions.set_status(str(session_id), "paused")

    @app.post("/api/sessions/{session_id}/resume", dependencies=guard)
    def resume_session(session_id: UUID):
        return sessions.set_status(str(session_id), "active")

    @app.post("/api/sessions/{session_id}/complete", dependencies=guard)
    def complete_session(session_id: UUID):
        return sessions.set_status(str(session_id), "completed")

    @app.post("/api/sessions/{session_id}/next", dependencies=guard)
    def next_step(session_id: UUID, body: NextAction):
        return sessions.act(
            str(session_id), str(body.question_id) if body.question_id else None, body.action,
            str(body.skill_id) if body.skill_id else None,
        )

    @app.post("/api/sessions/{session_id}/command", dependencies=guard)
    def command(session_id: UUID, body: LearnerCommand):
        current = str(session_id)
        question_id = str(body.question_id) if body.question_id else None
        if body.command == "show progress":
            session = sessions.get(current)
            if session["status"] == "active" and session["mode"] in {"interview", "final"}:
                raise HTTPException(409, "Progress is available after this assessment or from the dashboard")
            with db.connect() as connection:
                return {"progress": dashboard(connection, sessions.clock(), session["curriculum_id"], session["curriculum_version"])}
        if body.command in {"harder", "easier"}:
            return {"session": sessions.difficulty(current, question_id, body.command)}
        if body.command == "just tell me":
            return {"session": sessions.act(current, question_id, "explain", None)}
        if body.command == "save state":
            return {"state_id": current, "session": sessions.set_status(current, "paused")}
        return {"session": sessions.set_status(str(body.state_id or session_id), "active")}

    @app.post("/api/attempts", status_code=201, dependencies=guard)
    def start_attempt(body: StartAttempt):
        return sessions.create_attempt(str(body.question_id), str(body.parent_attempt_id) if body.parent_attempt_id else None)

    @app.get("/api/attempts/{attempt_id}")
    def read_attempt(attempt_id: UUID):
        return sessions.get_attempt(str(attempt_id))

    @app.patch("/api/attempts/{attempt_id}/transcript", dependencies=guard)
    def save_draft(attempt_id: UUID, body: Draft):
        return sessions.save_draft(str(attempt_id), body.text, body.artifact.payload if body.artifact else None,
                                   replace_artifact="artifact" in body.model_fields_set,
                                   recording_id=str(body.recording_id) if body.recording_id else None)

    @app.post("/api/attempts/{attempt_id}/submit", dependencies=guard)
    def submit_answer(attempt_id: UUID, body: Submission):
        return sessions.submit(str(attempt_id), body.text, str(body.idempotency_key),
                               body.artifact.payload if body.artifact else None,
                               replace_artifact="artifact" in body.model_fields_set)

    @app.post("/api/attempts/{attempt_id}/cancel", dependencies=guard)
    def cancel_evaluation(attempt_id: UUID):
        return sessions.cancel_evaluation(str(attempt_id))

    @app.patch("/api/attempts/{attempt_id}/note", dependencies=guard)
    def save_note(attempt_id: UUID, body: ManualNote):
        return sessions.note(str(attempt_id), body.text)

    return app
