from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
import sqlite3
from tempfile import TemporaryFile
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import ValidationError

from .curriculum import Curriculum, import_curriculum
from .db import MIGRATIONS, now
from .mastery import recompute
from .sessions import SessionError, conflict
from .text_journeys import final_report, interview_report, mastery_blockers, readiness

FORMAT = "personal-learning-coach"
VERSION = 1
TABLES = (
    "curricula", "skills", "courses", "sessions", "questions", "attempts", "assessments",
    "evidence", "assessment_overrides", "skill_state", "reopened_skills", "resume_profile", "recordings",
)
JSON_COLUMNS = {
    "document": dict, "prerequisites_json": list, "criteria_json": dict, "report_json": dict,
    "journey_report_json": dict, "verified_facts_json": list, "evidence_json": list,
    "feedback_json": dict, "observations_json": dict, "audio_metrics": dict,
    "verified_claims_json": list,
}
TIME_COLUMNS = {
    "imported_at", "started_at", "ended_at", "created_at", "answer_exposed_at", "submitted_at",
    "last_exposure_at", "last_independent_at", "next_review_at", "reopened_at",
}


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True).encode("utf-8")


def read_json(value):
    def invalid_constant(_value):
        raise ValueError("Non-finite numbers are invalid")

    return json.loads(value, parse_constant=invalid_constant)


def validate_value(value, column, table):
    name, kind = column["name"], column["type"]
    if value is None:
        if column["notnull"] or column["pk"]:
            raise ValueError(f"{table}.{name} is required")
        return
    if type(value) is not {"TEXT": str, "INTEGER": int}[kind]:
        raise ValueError(f"{table}.{name} has the wrong type")
    if kind == "INTEGER" and not -(2**63) <= value < 2**63:
        raise ValueError(f"{table}.{name} is out of range")
    if name in JSON_COLUMNS:
        if not isinstance(read_json(value), JSON_COLUMNS[name]):
            raise ValueError(f"{table}.{name} contains the wrong JSON type")
    if name in TIME_COLUMNS and datetime.fromisoformat(value).utcoffset() is None:
        raise ValueError(f"{table}.{name} needs a timezone")
    if kind == "TEXT" and ((name == "id" and table != "curricula") or name in {
        "skill_id", "course_id", "session_id", "question_id", "parent_attempt_id", "review_source_id",
        "attempt_id", "assessment_id", "final_session_id", "recording_id", "placement_override",
        "idempotency_key",
    }):
        if str(UUID(value)) != value:
            raise ValueError(f"{table}.{name} needs a canonical UUID")


def insert_rows(db, tables, *, portable=False):
    for table in TABLES:
        if portable and table in {"recordings", "skill_state"}:
            continue
        # Column names come only from the local schema, never from the imported file.
        names = [column["name"] for column in db.execute(f"PRAGMA table_info({table})")]

        def values(row):
            if not portable:
                return tuple(row[name] for name in names)
            row = dict(row)
            if table == "attempts":
                row["recording_id"] = row["evaluation_token"] = None
                if row["status"] == "evaluating":
                    row["status"] = "submitted"
            if table == "curricula":
                row["document"] = json.dumps(read_json(row["document"]), sort_keys=True, ensure_ascii=False)
            return tuple(row[name] for name in names)

        db.executemany(
            f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
            (values(row) for row in tables[table]),
        )


def validate_state(document, bundled):
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise ValueError("Select an exported Coach state JSON file")
    version = document.get("version")
    if type(version) is not int or version != VERSION:
        raise ValueError("This state format version is unsupported")
    tables = document.get("tables")
    if not isinstance(tables, dict) or set(tables) != set(TABLES):
        raise ValueError("The state file has missing or unexpected sections")
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        for migration in sorted(MIGRATIONS.glob("*.sql")):
            db.executescript(migration.read_text(encoding="utf-8"))
        for table, rows in tables.items():
            columns = {column["name"]: column for column in db.execute(f"PRAGMA table_info({table})")}
            if not isinstance(rows, list):
                raise ValueError(f"{table} must contain a list of rows")
            for row in rows:
                if not isinstance(row, dict) or set(row) != set(columns):
                    raise ValueError(f"{table} contains a row with unexpected or missing fields")
                for column in columns.values():
                    validate_value(row[column["name"]], column, table)
        for row in tables["curricula"]:
            curriculum = Curriculum.model_validate(read_json(row["document"]))
            if (curriculum.id, curriculum.version) != (row["id"], row["version"]):
                raise ValueError("A curriculum document does not match its ID and version")
            if (curriculum.id, curriculum.version) == (bundled["id"], bundled["version"]) and (
                read_json(row["document"]) != bundled
            ):
                raise ValueError("An imported curriculum conflicts with the bundled version")
        db.execute("BEGIN")
        db.execute("PRAGMA defer_foreign_keys = ON")
        insert_rows(db, tables)
        check_state_links(db)
        for row in db.execute("SELECT DISTINCT skill_id FROM evidence"):
            recompute(db, row["skill_id"])
        db.commit()
    return tables


def check_state_links(db):
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("The state has missing record references")
    for row in db.execute("SELECT * FROM curricula"):
        curriculum = Curriculum.model_validate(read_json(row["document"]))
        rows = db.execute("SELECT * FROM skills WHERE curriculum_id = ? AND version = ?",
                          (row["id"], row["version"]))
        by_id = {skill["external_id"]: skill for skill in rows}
        if set(by_id) != {skill.id for skill in curriculum.skills} or any(
            by_id[skill.id]["title"] != skill.title
            or by_id[skill.id]["target_level"] != skill.target_level
            or read_json(by_id[skill.id]["prerequisites_json"]) != skill.prerequisites
            or read_json(by_id[skill.id]["criteria_json"]) != {"criteria": skill.criteria, "mastery": skill.mastery_criteria}
            for skill in curriculum.skills
        ):
            raise ValueError("Stored skills do not match their curriculum")
        branches = {branch.id for branch in curriculum.branches}
        if any(session["branch_id"] not in branches for session in db.execute(
            "SELECT branch_id FROM sessions WHERE curriculum_id = ? AND curriculum_version = ?",
            (row["id"], row["version"]),
        )):
            raise ValueError("A session references an unknown curriculum branch")
    invalid = db.execute(
        """SELECT 1 FROM sessions s WHERE NOT EXISTS (SELECT 1 FROM questions q WHERE q.session_id = s.id)
           UNION ALL
           SELECT 1 FROM questions q JOIN sessions s ON s.id = q.session_id JOIN skills k ON k.id = q.skill_id
           WHERE k.curriculum_id != s.curriculum_id OR k.version != s.curriculum_version
           UNION ALL
           SELECT 1 FROM attempts a JOIN attempts p ON p.id = a.parent_attempt_id
           WHERE a.question_id != p.question_id OR a.ordinal <= p.ordinal
           UNION ALL
           SELECT 1 FROM attempts a LEFT JOIN assessments b ON b.attempt_id = a.id
           WHERE (a.status = 'evaluated') != (b.id IS NOT NULL)
           UNION ALL
           SELECT 1 FROM evidence e JOIN assessments b ON b.id = e.assessment_id
           JOIN attempts a ON a.id = b.attempt_id JOIN questions q ON q.id = a.question_id
           WHERE e.skill_id != q.skill_id OR a.submitted_at IS NULL
           UNION ALL
           SELECT 1 FROM attempts a JOIN recordings r ON r.id = a.recording_id
           WHERE r.attempt_id IS NOT a.id LIMIT 1"""
    ).fetchone()
    if invalid:
        raise ValueError("The state contains inconsistent sessions, attempts or evidence")
    for row in db.execute(
        """SELECT b.evidence_json, a.edited_transcript, a.artifact_text FROM assessments b
           JOIN attempts a ON a.id = b.attempt_id"""
    ):
        if any(not isinstance(quote, str) or not quote.strip()
               or not any(quote in source for source in (row["edited_transcript"], row["artifact_text"] or ""))
               for quote in read_json(row["evidence_json"])):
            raise ValueError("Assessment evidence must appear in the submitted answer or artifact")


class DataStore:
    def __init__(self, db, speech, bundled, clock):
        self.db = db
        self.speech = speech
        self.bundled = bundled
        self.clock = clock

    def snapshot(self, db):
        tables = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                  for table in TABLES}
        return {"format": FORMAT, "version": VERSION, "exported_at": now(), "tables": tables}

    def export(self):
        with self.db.connect() as db:
            return self.snapshot(db)

    def archive(self):
        output = TemporaryFile(mode="w+b")
        try:
            with self.db.connect(write=True) as db, ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
                state = self.snapshot(db)
                archive.writestr("state.json", encode(state))
                for row in state["tables"]["recordings"]:
                    path = self.speech.path(row)
                    if path.is_file():
                        archive.write(path, "audio/" + path.name)
            output.seek(0)
            return output
        except Exception:
            output.close()
            raise

    def preview(self, document):
        try:
            tables = validate_state(document, self.bundled)
            checksum = sha256(encode(document)).hexdigest()
        except (ValueError, sqlite3.Error, ValidationError, TypeError, KeyError, OverflowError, RecursionError) as error:
            message = str(error) if type(error) is ValueError else "The state file contains invalid records"
            raise SessionError(422, message) from error
        return {
            "checksum": checksum,
            "curricula": [{"id": row["id"], "version": row["version"], "title": read_json(row["document"])["title"]}
                          for row in tables["curricula"]],
            "sessions": len(tables["sessions"]), "attempts": len(tables["attempts"]),
            "assessments": len(tables["assessments"]), "recordings": len(tables["recordings"]),
        }

    def restore(self, document, checksum):
        preview = self.preview(document)
        if checksum != preview["checksum"]:
            conflict("This file changed after preview. Preview it again before restoring.")
        with self.replacing() as db:
            insert_rows(db, document["tables"], portable=True)
            for row in db.execute("SELECT DISTINCT skill_id FROM evidence"):
                recompute(db, row["skill_id"])
            import_curriculum(db, self.bundled)
        return preview

    def erase(self):
        with self.replacing() as db:
            import_curriculum(db, self.bundled)

    @contextmanager
    def replacing(self):
        with self.mutation() as (db, staged):
            self.require_idle(db)
            self.stage_audio(db.execute("SELECT * FROM recordings"), staged)
            db.execute("PRAGMA defer_foreign_keys = ON")
            for table in reversed(TABLES):
                db.execute(f"DELETE FROM {table}")
            yield db

    @contextmanager
    def mutation(self):
        staged = []
        try:
            with self.db.connect(write=True) as db:
                db.execute("PRAGMA secure_delete = ON")
                yield db, staged
        except Exception:
            for original, trash in reversed(staged):
                trash.replace(original)
            raise
        try:
            for _original, trash in staged:
                trash.unlink()
        except OSError as error:
            raise SessionError(503, "Records were removed. Restart the coach to retry cleanup of locked audio files.") from error

    def require_idle(self, db):
        if (db.execute("SELECT 1 FROM attempts WHERE status = 'evaluating' LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM recordings WHERE status IN ('recorded', 'transcribing') LIMIT 1").fetchone()):
            conflict("Wait for model evaluation and audio analysis to finish, or cancel the active job.")

    def stage_audio(self, recordings, staged):
        for row in recordings:
            original = self.speech.path(row)
            if original.is_file():
                trash = original.with_suffix(original.suffix + ".trash")
                try:
                    original.replace(trash)
                except OSError as error:
                    raise SessionError(409, "Close audio playback and retry the data operation.") from error
                staged.append((original, trash))

    def recover_audio(self):
        if not self.speech.directory.exists():
            return
        with self.db.connect(write=True) as db:
            tracked = {self.speech.path(row).name for row in db.execute("SELECT id, mime FROM recordings")}
            for trash in self.speech.directory.glob("*.trash"):
                original = trash.with_suffix("")
                try:
                    parsed = UUID(original.stem)
                except ValueError:
                    continue
                if str(parsed) != original.stem or original.suffix not in {".wav", ".webm", ".ogg", ".m4a"}:
                    continue
                if original.name in tracked and not original.exists():
                    trash.replace(original)
                else:
                    trash.unlink()

    def delete_attempt(self, attempt_id):
        with self.mutation() as (db, staged):
            self.require_idle(db)
            original = db.execute(
                """SELECT a.*, q.skill_id, q.session_id, s.course_id, s.journey
                   FROM attempts a JOIN questions q ON q.id = a.question_id
                   JOIN sessions s ON s.id = q.session_id WHERE a.id = ?""", (attempt_id,),
            ).fetchone()
            if original is None:
                raise SessionError(404, "Attempt not found")
            self.stage_audio(db.execute("SELECT * FROM recordings WHERE attempt_id = ?", (attempt_id,)), staged)
            db.execute("DELETE FROM recordings WHERE attempt_id = ?", (attempt_id,))
            assessment = db.execute("SELECT id FROM assessments WHERE attempt_id = ?", (attempt_id,)).fetchone()
            if assessment:
                key = (assessment["id"],)
                db.execute("DELETE FROM assessment_overrides WHERE assessment_id = ?", key)
                db.execute("DELETE FROM evidence WHERE assessment_id = ?", key)
                db.execute("UPDATE skill_state SET review_source_id = NULL WHERE review_source_id = ?", key)
                db.execute(
                    "UPDATE questions SET review_source_id = NULL, review_kind = 'practice' WHERE review_source_id = ?",
                    key,
                )
                db.execute("DELETE FROM assessments WHERE id = ?", key)
            db.execute("UPDATE attempts SET parent_attempt_id = ? WHERE parent_attempt_id = ?",
                       (original["parent_attempt_id"], attempt_id))
            db.execute("DELETE FROM attempts WHERE id = ?", (attempt_id,))
            self.refresh_after_delete(db, original)

    def refresh_after_delete(self, db, original):
        question_id = original["question_id"]
        assessment = db.execute(
            """SELECT b.feedback_json FROM attempts a LEFT JOIN assessments b ON b.attempt_id = a.id
               WHERE a.question_id = ? ORDER BY a.ordinal DESC LIMIT 1""", (question_id,),
        ).fetchone()
        answered = assessment and assessment["feedback_json"] and (
            read_json(assessment["feedback_json"]).get("outcome") != "clarify"
        )
        db.execute("UPDATE questions SET status = ? WHERE id = ? AND status != 'skipped'",
                   ("answered" if answered else "open", question_id))
        recompute(db, original["skill_id"])
        session = db.execute("SELECT * FROM sessions WHERE id = ?", (original["session_id"],)).fetchone()
        if session["journey"] == "interview" and session["status"] == "completed":
            report = interview_report(db, session["id"])
            db.execute("UPDATE sessions SET journey_report_json = ? WHERE id = ?",
                       (json.dumps(report), session["id"]))
        elif session["journey"] == "final":
            # Drop the cached review for the affected final before recalculating the latest one.
            db.execute("UPDATE sessions SET journey_report_json = NULL WHERE id = ?", (session["id"],))

        for course in db.execute(
            """SELECT * FROM courses WHERE curriculum_id = ? AND curriculum_version = ?
               AND (status = 'completed' OR id = ?)""",
            (session["curriculum_id"], session["curriculum_version"], session["course_id"]),
        ).fetchall():
            at = self.clock()
            if course["mode"] == "timeboxed":
                if course["status"] == "completed":
                    report = readiness(db, course, datetime.fromisoformat(course["ended_at"]))
                    db.execute("UPDATE courses SET report_json = ? WHERE id = ?", (json.dumps(report), course["id"]))
                continue
            if course["status"] == "completed" and mastery_blockers(db, course):
                db.execute("UPDATE courses SET status = 'reopened', ended_at = NULL, report_json = NULL WHERE id = ?",
                           (course["id"],))
            if session["journey"] == "final" and course["id"] == session["course_id"]:
                last = db.execute(
                    """SELECT * FROM sessions WHERE course_id = ? AND journey = 'final'
                       ORDER BY rowid DESC LIMIT 1""", (course["id"],),
                ).fetchone()
                if last["status"] == "completed":
                    report = final_report(db, last, course, at)
                    db.execute("UPDATE sessions SET journey_report_json = ? WHERE id = ?",
                               (json.dumps(report), last["id"]))
