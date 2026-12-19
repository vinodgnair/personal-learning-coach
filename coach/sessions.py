from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import json
import sqlite3
from threading import Lock

from .db import Database, new_id
from .learning import due_reviews
from .mastery import record_evidence
from .openai_compatible import ModelUnavailable
from .text_content import INTERVIEWS, INTERVIEW_SKILLS, bank, branch_for, diagnostic, final_question
from .text_journeys import (
    assessment_feedback, course_row, deadline, document_for, final_report,
    interview_report, mastery_blockers, read_resume,
)
from .tutor import (
    ASSISTANCE, DIAGNOSTIC_LIMIT_MINUTES, FAILURES_BEFORE_EXPLANATION,
    PILOT_BRANCH, PILOT_CURRICULUM, PROMPT_VERSION, EvaluationInput, Evaluator, Question,
    validate_evaluation,
)


class SessionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def require_row(row: sqlite3.Row | None, label: str) -> sqlite3.Row:
    if row is None:
        raise SessionError(404, f"{label} not found")
    return row


def conflict(message: str) -> None:
    raise SessionError(409, message)


class Sessions:
    def __init__(self, db: Database, evaluator: Evaluator, clock: Callable[[], datetime] | None = None):
        self.db = db
        self.evaluator = evaluator
        self.inference_lock = Lock()
        self.clock = clock or (lambda: datetime.now(UTC))

    def _now(self) -> str:
        return self.clock().isoformat()

    def create(self, curriculum_id: str, version: str, branch_id: str | None, course_id=None) -> dict:
        session_id = new_id()
        with self.db.connect(write=True) as db:
            course = self._open_course(db, course_id)
            if course:
                curriculum_id, version = course["curriculum_id"], course["curriculum_version"]
            document = document_for(db, curriculum_id, version)
            branch = next((item for item in document["branches"] if item["id"] == branch_id), None)
            if branch is None and branch_id is not None:
                raise SessionError(422, "Choose a branch in this curriculum")
            branch = branch or document["branches"][0]
            session = self._create_session(
                db, session_id, "diagnostic", (curriculum_id, version), branch["id"], course=course
            )
            self._add_question(db, session, diagnostic(document, branch)[0], 1)
            return self._snapshot(db, session_id)

    def _create_session(self, db, session_id, mode, curriculum=PILOT_CURRICULUM, branch=PILOT_BRANCH,
                        *, course=None, journey=None, track=None, feedback="question"):
        db.execute(
            """INSERT INTO sessions
               (id, curriculum_id, curriculum_version, branch_id, status, mode, course_mode, started_at,
                diagnostic_finished, course_id, journey, interview_track, feedback_policy)
                VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (session_id, *curriculum, branch, mode, course["mode"] if course else "timeboxed", self._now(),
             mode == "learning", course["id"] if course else None, journey, track, feedback),
        )
        return self._session(db, session_id)

    def _open_course(self, db, course_id):
        if course_id is None:
            return None
        course = course_row(db, course_id)
        if course["status"] == "completed":
            conflict("This course has ended")
        if course["mode"] == "timeboxed" and self.clock() >= deadline(course, self._document(db, course)):
            conflict("The preparation period has ended. Open the course readiness report.")
        return course

    @staticmethod
    def _document(db, owner):
        return document_for(db, owner["curriculum_id"], owner["curriculum_version"])

    @staticmethod
    def _diagnostic_bank(document, session):
        branch = next(branch for branch in document["branches"] if branch["id"] == session["branch_id"])
        return diagnostic(document, branch)

    def start_review(self, skill_id: str | None, course_id=None) -> dict:
        with self.db.connect(write=True) as db:
            course = self._open_course(db, course_id)
            due = next((
                item for item in due_reviews(db, self.clock())
                if (skill_id is None or item["skill_id"] == skill_id) and (
                    not course or (item["curriculum_id"], item["version"]) ==
                    (course["curriculum_id"], course["curriculum_version"])
                )
            ), None)
            if due is None:
                conflict("No review is due for this selection")
            existing = db.execute(
                """SELECT s.id FROM sessions s JOIN questions q ON q.session_id = s.id
                   WHERE q.review_source_id = ? AND q.status = 'open' AND s.status != 'completed'""",
                (due["review_source_id"],),
            ).fetchone()
            if existing:
                return self._snapshot(db, existing["id"])

            seen = self._seen_scenarios(db, due["skill_id"])
            document = document_for(db, due["curriculum_id"], due["version"])
            variants = bank(document, due["external_id"], recall=True)
            target = max(due["mastery_level"] or 0, due["demonstrated_level"])
            suitable = [item for item in variants if item.target_level >= target] or list(variants)
            unseen = [item for item in suitable if item.scenario not in seen]
            question = min(unseen, key=lambda item: item.target_level) if unseen else min(
                suitable, key=lambda item: seen[item.scenario]
            )
            session = self._create_session(
                db, new_id(), "learning", (due["curriculum_id"], due["version"]),
                branch_for(document, due["external_id"])["id"], course=course,
            )
            self._add_question(db, session, question, 1,
                               review_kind=due["review_kind"], review_source=due["review_source_id"])
            return self._snapshot(db, session["id"])

    def start_practice(self, skill_id: str, course_id=None) -> dict:
        with self.db.connect(write=True) as db:
            course = self._open_course(db, course_id)
            skill = require_row(db.execute(
                "SELECT external_id, curriculum_id, version FROM skills WHERE id = ?", (skill_id,),
            ).fetchone(), "Skill")
            curriculum = (skill["curriculum_id"], skill["version"])
            if course and curriculum != (course["curriculum_id"], course["curriculum_version"]):
                conflict("Choose a skill in this course's curriculum")
            document = document_for(db, *curriculum)
            branch = branch_for(document, skill["external_id"])
            placed = db.execute(
                """SELECT 1 FROM sessions WHERE curriculum_id = ? AND curriculum_version = ?
                   AND branch_id = ? AND diagnostic_finished = 1
                   AND EXISTS (SELECT 1 FROM questions q WHERE q.session_id = sessions.id
                               AND q.mode = 'diagnostic') LIMIT 1""", (*curriculum, branch["id"]),
            ).fetchone()
            if placed is None:
                conflict("Complete the diagnostic before starting practice from the dashboard")
            session = self._create_session(db, new_id(), "learning", curriculum, branch["id"], course=course)
            item = self._next_variant(db, session, skill["external_id"])
            self._add_question(db, session, item, 1)
            return self._snapshot(db, session["id"])

    def start_interview(self, curriculum, track, feedback, course_id=None):
        with self.db.connect(write=True) as db:
            course = self._open_course(db, course_id)
            if course:
                curriculum = course["curriculum_id"], course["curriculum_version"]
            document = document_for(db, *curriculum)
            skill = self._interview_skill(document, track)
            session = self._create_session(db, new_id(), "learning", curriculum, branch_for(document, skill)["id"],
                                           course=course, journey="interview", track=track, feedback=feedback)
            self._add_journey_question(db, session, 1)
            return self._snapshot(db, session["id"])

    def start_final(self, course_id):
        with self.db.connect(write=True) as db:
            course = self._open_course(db, course_id)
            if course["mode"] != "mastery":
                conflict("Final assessments require a mastery course")
            active = db.execute(
                """SELECT id FROM sessions WHERE course_id = ? AND journey = 'final'
                   AND status != 'completed'""", (course_id,),
            ).fetchone()
            if active:
                return self._snapshot(db, active["id"])
            if mastery_blockers(db, course):
                conflict("Reach every target and complete any reopened skill checks before the final assessment")
            if db.execute(
                """SELECT COUNT(*) FROM sessions WHERE curriculum_id = ? AND curriculum_version = ?
                   AND journey = 'final'""", (course["curriculum_id"], course["curriculum_version"]),
            ).fetchone()[0] >= 16:
                conflict("The mock final-assessment bank has no unseen sets left for this curriculum")
            document = self._document(db, course)
            session = self._create_session(
                db, new_id(), "learning", (course["curriculum_id"], course["curriculum_version"]),
                document["branches"][0]["id"], course=course, journey="final", feedback="session",
            )
            self._add_journey_question(db, session, 1)
            return self._snapshot(db, session["id"])

    @staticmethod
    def _interview_skill(document, track):
        key = INTERVIEW_SKILLS[track]
        return key if any(skill["id"] == key for skill in document["skills"]) else document["skills"][0]["id"]

    def _add_journey_question(self, db, session, ordinal):
        document = self._document(db, session)
        if session["journey"] == "interview":
            track = session["interview_track"]
            item = Question(self._interview_skill(document, track), f"interview-{track}-{ordinal}",
                            INTERVIEWS[track][ordinal - 1], 4)
            facts = read_resume(db)["verified_claims"][:5] if track == "resume" else []
            self._add_question(db, session, item, ordinal, verified_facts=facts)
        else:
            round_number = db.execute(
                """SELECT COUNT(*) FROM sessions WHERE curriculum_id = ? AND curriculum_version = ?
                   AND journey = 'final' AND rowid <= (SELECT rowid FROM sessions WHERE id = ?)""",
                (session["curriculum_id"], session["curriculum_version"], session["id"]),
            ).fetchone()[0]
            item = final_question(document, ordinal, round_number)
            rubric = None
            if ordinal > len(document["skills"]):
                rubric = json.dumps({
                    "criteria": "Connect multiple skills in a coherent architecture and justify material trade-offs.",
                    "skills": [{"title": skill["title"], "criteria": skill["criteria"]}
                               for skill in document["skills"][:3]],
                })
            self._add_question(db, session, item, ordinal, rubric_override=rubric)

    def _close_journey(self, db, session):
        report = None
        if session["journey"] == "interview":
            report = interview_report(db, session["id"])
        elif session["journey"] == "final":
            report = final_report(db, session, course_row(db, session["course_id"]), self.clock())
        db.execute(
            "UPDATE sessions SET status = 'completed', ended_at = ?, journey_report_json = ? WHERE id = ?",
            (self._now(), json.dumps(report) if report else None, session["id"]),
        )

    def _journey_action(self, db, session, question, action):
        if action not in {"next", "skip"}:
            conflict("This assessment requires independent answers")
        if action == "next" and question["status"] != "answered":
            conflict("Answer or skip the current question")
        if question["status"] == "open":
            self._skip_question(db, question["id"])
        document = self._document(db, session)
        size = len(INTERVIEWS[session["interview_track"]]) if session["journey"] == "interview" else len(document["skills"]) + 1
        if question["ordinal"] >= size:
            self._close_journey(db, session)
        else:
            self._add_journey_question(db, session, question["ordinal"] + 1)

    def list_open(self) -> list[dict]:
        with self.db.connect() as db:
            return [dict(row) for row in db.execute(
                """SELECT s.id, s.status, s.started_at,
                          CASE WHEN s.journey IS NOT NULL THEN s.journey
                               WHEN q.review_kind IS NOT NULL THEN 'recall' ELSE s.mode END AS mode
                   FROM sessions s JOIN questions q ON q.rowid = (
                       SELECT rowid FROM questions WHERE session_id = s.id ORDER BY ordinal DESC LIMIT 1
                   ) LEFT JOIN courses c ON c.id = s.course_id
                   WHERE s.status != 'completed' AND (c.id IS NULL OR c.status != 'completed')
                   ORDER BY s.started_at DESC LIMIT 20"""
            )]

    def get(self, session_id: str) -> dict:
        with self.db.connect() as db:
            return self._snapshot(db, session_id)

    def difficulty(self, session_id, question_id, direction):
        with self.db.connect(write=True) as db:
            session = self._session(db, session_id)
            self._require_active(session)
            self._open_course(db, session["course_id"])
            question = self._current_question(db, session_id)
            if question["id"] != question_id:
                conflict("The current question changed. Refresh your session")
            if session["journey"] or session["mode"] != "learning" or question["review_kind"]:
                conflict("Difficulty changes are available during learning")
            self._require_idle(self._latest_attempt(db, question_id))
            skill = self._skill_key(db, question["skill_id"])
            delta = 1 if direction == "harder" else -1
            item = self._next_variant(db, session, skill, harder_than=question["target_level"] if delta > 0 else None,
                                      easier_than=question["target_level"] if delta < 0 else None)
            if not item:
                conflict(f"No unused {direction} question is available for this skill in this session")
            if question["status"] == "open":
                self._skip_question(db, question_id)
            self._add_question(db, session, item, question["ordinal"] + 1)
            db.execute("UPDATE sessions SET failed_attempts_for_idea = 0 WHERE id = ?", (session_id,))
            return self._snapshot(db, session_id)

    def set_status(self, session_id: str, status: str) -> dict:
        with self.db.connect(write=True) as db:
            session = self._session(db, session_id)
            if session["status"] == "completed" and status != "completed":
                conflict("This session has ended")
            if status == "active":
                self._open_course(db, session["course_id"])
            if session["status"] != status:
                question = self._current_question(db, session_id)
                self._require_idle(self._latest_attempt(db, question["id"]))
                if status == "completed" and session["journey"]:
                    self._close_journey(db, session)
                else:
                    db.execute("UPDATE sessions SET status = ?, ended_at = ? WHERE id = ?",
                               (status, self._now() if status == "completed" else None, session_id))
            return self._snapshot(db, session_id)

    def act(self, session_id: str, current_question: str | None, action: str, skill_id: str | None) -> dict:
        with self.db.connect(write=True) as db:
            session = self._session(db, session_id)
            self._require_active(session)
            self._open_course(db, session["course_id"])
            question = self._current_question(db, session_id)
            attempt = self._latest_attempt(db, question["id"])
            self._require_idle(attempt)
            if self._diagnostic_finished(session):
                if current_question is not None or action != "next":
                    conflict("The diagnostic has ended. Choose a skill to start learning")
                self._start_learning(db, session, question, skill_id)
            else:
                if question["id"] != current_question:
                    conflict("The current question changed. Refresh your session")
                if skill_id is not None:
                    conflict("Choose a skill after the diagnostic")
                if session["journey"]:
                    self._journey_action(db, session, question, action)
                elif session["mode"] == "diagnostic":
                    self._diagnostic_action(db, session, question, action)
                elif question["review_kind"]:
                    self._review_action(db, session, question, action)
                else:
                    self._learning_action(db, session, question, attempt, action)
            return self._snapshot(db, session_id)

    def create_attempt(self, question_id: str, parent_id: str | None) -> dict:
        with self.db.connect(write=True) as db:
            question, _session = self._active_question(db, question_id)
            latest = self._latest_attempt(db, question_id)
            if latest and latest["status"] != "evaluated":
                return self._attempt_view(latest)
            if question["status"] != "open":
                conflict("This question has already been answered")
            ordinal = latest["ordinal"] + 1 if latest else 1
            expected_parent = latest["id"] if latest else None
            if parent_id is not None and parent_id != expected_parent:
                conflict("The parent attempt must be the preceding attempt on this question")
            attempt_id = new_id()
            db.execute(
                """INSERT INTO attempts (id, question_id, parent_attempt_id, ordinal, status, input_type,
                   assistance_level, created_at) VALUES (?, ?, ?, ?, 'draft', 'text', ?, ?)""",
                (attempt_id, question_id, expected_parent, ordinal, question["assistance_level"], self._now()),
            )
            return self._attempt_view(self._attempt(db, attempt_id))

    def save_draft(self, attempt_id: str, text: str, artifact=None, *, replace_artifact=False,
                   recording_id=None) -> dict:
        with self.db.connect(write=True) as db:
            attempt = self._attempt(db, attempt_id)
            question, session = self._active_question(db, attempt["question_id"], allow_expired=True)
            if attempt["status"] != "draft":
                conflict("This answer has already been submitted")
            kind, content = self._artifact(attempt, question, session, artifact, replace_artifact)
            if recording_id:
                source = db.execute(
                    "SELECT * FROM recordings WHERE id = ? AND attempt_id = ?", (recording_id, attempt_id)
                ).fetchone()
                if source is None or not text.strip() or source["edited_transcript"] != text:
                    conflict("Save the reviewed transcript for this answer before using it")
            db.execute(
                """UPDATE attempts SET edited_transcript = ?, artifact_kind = ?, artifact_text = ?,
                   recording_id = COALESCE(?, recording_id) WHERE id = ?""",
                (text, kind, content, recording_id, attempt_id),
            )
            return self._attempt_view(self._attempt(db, attempt_id))

    def get_attempt(self, attempt_id: str) -> dict:
        with self.db.connect() as db:
            return self._attempt_result(db, attempt_id)

    def cancel_evaluation(self, attempt_id: str) -> dict:
        with self.db.connect(write=True) as db:
            attempt = self._attempt(db, attempt_id)
            if attempt["status"] not in {"evaluating", "submitted"}:
                conflict("Only an unevaluated submission can be cancelled")
            db.execute(
                """UPDATE attempts SET status = 'submitted', evaluation_token = NULL
                   WHERE id = ? AND status = 'evaluating'""", (attempt_id,),
            )
            return self._attempt_result(db, attempt_id)

    def note(self, attempt_id: str, text: str) -> dict:
        with self.db.connect(write=True) as db:
            self._attempt(db, attempt_id)
            db.execute("UPDATE attempts SET manual_note = ? WHERE id = ?", (text, attempt_id))
            return self._attempt_view(self._attempt(db, attempt_id))

    def _require_evaluation(self, db, attempt_id, token):
        attempt = db.execute("SELECT status, evaluation_token FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if attempt is None or tuple(attempt) != ("evaluating", token):
            conflict("Evaluation was cancelled. The saved answer can be retried.")

    @staticmethod
    def _artifact(attempt, question, session, artifact, replace_artifact):
        if not replace_artifact:
            return attempt["artifact_kind"], attempt["artifact_text"]
        if artifact is None:
            return None, None
        if session["journey"] == "interview" or question["mode"] != "learning" or question["review_kind"]:
            conflict("Artifacts are available in learning and final assessment")
        return artifact["kind"], artifact["text"]

    def submit(self, attempt_id: str, text: str | None, key: str, artifact=None, *, replace_artifact=False) -> dict:
        with self.db.connect(write=True) as db:
            attempt = self._attempt(db, attempt_id)
            answer = (text if text is not None else attempt["edited_transcript"]).strip()
            original_artifact = attempt["artifact_kind"], attempt["artifact_text"]
            if replace_artifact:
                proposed_artifact = (artifact["kind"], artifact["text"]) if artifact else (None, None)
            else:
                proposed_artifact = original_artifact
            if not answer and not proposed_artifact[1]:
                raise SessionError(422, "Enter an answer, submit an artifact, or use Skip")
            if attempt["idempotency_key"] is not None and (
                key != attempt["idempotency_key"] or answer != attempt["edited_transcript"]
                or proposed_artifact != original_artifact
            ):
                conflict("Retry this attempt using the original answer and submission key")
            if attempt["status"] == "evaluated":
                return self._attempt_result(db, attempt_id)
            self._require_idle(attempt)
            # A previously accepted submission can be retried even if the diagnostic clock expired.
            question, session = self._active_question(
                db, attempt["question_id"], allow_expired=attempt["status"] == "submitted"
            )
            kind, content = self._artifact(attempt, question, session, artifact, replace_artifact)
            duplicate = db.execute("SELECT id FROM attempts WHERE idempotency_key = ?", (key,)).fetchone()
            if duplicate and duplicate["id"] != attempt_id:
                conflict("This submission key is already in use")
            token = new_id()
            db.execute(
                """UPDATE attempts SET status = 'evaluating', edited_transcript = ?, idempotency_key = ?,
                   submitted_at = COALESCE(submitted_at, ?), artifact_kind = ?, artifact_text = ?,
                   evaluation_token = ? WHERE id = ?""",
                (answer, key, self._now(), kind, content, token, attempt_id),
            )
            skill = db.execute("SELECT criteria_json FROM skills WHERE id = ?", (question["skill_id"],)).fetchone()
            prior = tuple(
                row["edited_transcript"][:500] for row in db.execute(
                    """SELECT t.edited_transcript FROM attempts t JOIN questions q ON q.id = t.question_id
                       WHERE q.session_id = ? AND q.ordinal < ? AND t.status = 'evaluated'
                       ORDER BY q.ordinal DESC, t.ordinal DESC LIMIT 2""",
                    (session["id"], question["ordinal"]),
                )
            ) if session["journey"] == "interview" else ()
            request = EvaluationInput(
                session["journey"] or ("recall" if question["review_kind"] else session["mode"]),
                question["skill_id"], question["text"], question["rubric_override"] or skill["criteria_json"],
                question["target_level"], attempt["assistance_level"], answer, kind, content,
                tuple(json.loads(question["verified_facts_json"] or "[]")),
                session["interview_track"] == "resume", prior,
            )

        try:
            with self.inference_lock:
                with self.db.connect() as db:
                    self._require_evaluation(db, attempt_id, token)
                evaluation = validate_evaluation(self.evaluator.evaluate(request), request)
            with self.db.connect(write=True) as db:
                self._require_evaluation(db, attempt_id, token)
                assessment_id = new_id()
                quotes = list(dict.fromkeys(
                    quote for quote in [
                        *evaluation.evidence_quotes, evaluation.transfer_quote,
                        evaluation.edge_case_quote, evaluation.teach_back_quote,
                    ] if quote is not None
                ))
                if not quotes or (evaluation.outcome == "demonstrated" and not evaluation.proposed_level):
                    evaluation = evaluation.model_copy(update={"outcome": "clarify"})
                feedback = assessment_feedback(evaluation, content)
                feedback.update(
                    transfer_observed=bool(evaluation.transfer_quote),
                    edge_case_observed=bool(evaluation.edge_case_quote),
                    teach_back_observed=bool(evaluation.teach_back_quote),
                )
                db.execute(
                    """INSERT INTO assessments (id, attempt_id, model_id, prompt_version, evidence_json,
                       feedback_json, proposed_level, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        assessment_id, attempt_id, self.evaluator.model_id,
                        getattr(self.evaluator, "prompt_version", PROMPT_VERSION),
                        json.dumps(quotes), json.dumps(feedback),
                        min(evaluation.proposed_level, 3) if request.assistance_level >= 2
                        else evaluation.proposed_level,
                        self._now(),
                    ),
                )
                db.execute("UPDATE attempts SET status = 'evaluated', evaluation_token = NULL WHERE id = ?", (attempt_id,))
                needs_clarification = evaluation.outcome == "clarify"
                status = "open" if needs_clarification else "answered"
                db.execute("UPDATE questions SET status = ? WHERE id = ?", (status, question["id"]))
                if not session["journey"]:
                    record_evidence(db, assessment_id, self._attempt(db, attempt_id), question, evaluation)
                if question["mode"] == "learning" and not session["journey"] and not needs_clarification and evaluation.gap:
                    db.execute("UPDATE questions SET answer_exposed_at = ? WHERE id = ?", (self._now(), question["id"]))
                if (question["mode"] == "learning" and not session["journey"]
                        and not question["review_kind"] and not needs_clarification):
                    self._after_learning_evaluation(db, session, question, evaluation.outcome)
                return self._attempt_result(db, attempt_id)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            with self.db.connect(write=True) as db:
                db.execute(
                    """UPDATE attempts SET status = 'submitted', evaluation_token = NULL
                       WHERE id = ? AND status = 'evaluating' AND evaluation_token = ?""",
                    (attempt_id, token),
                )
            detail = str(error) if isinstance(error, ModelUnavailable) else "Evaluation is unavailable. Retry evaluation."
            raise SessionError(503, "Your answer has been saved. " + detail) from error

    def _diagnostic_action(self, db, session, question, action):
        if action not in {"next", "skip"}:
            conflict("Diagnostic questions allow independent answers and skips")
        if action == "next" and question["status"] != "answered":
            conflict("Answer or skip the current diagnostic question")
        if action == "skip" and question["status"] != "answered":
            self._skip_question(db, question["id"])
        prompts = self._diagnostic_bank(self._document(db, session), session)
        count = session["diagnostic_count"] + 1
        db.execute(
            "UPDATE sessions SET diagnostic_count = ?, diagnostic_finished = ? WHERE id = ?",
            (count, count == len(prompts), session["id"]),
        )
        if count < len(prompts):
            self._add_question(db, session, prompts[count], question["ordinal"] + 1)

    def _start_learning(self, db, session, question, skill_id):
        placement = self._placement(db, session)
        recommended = self._recommended(placement)
        chosen = skill_id or recommended
        selection = next((skill for skill in placement if skill["id"] == chosen), None)
        if selection is None:
            raise SessionError(422, "Choose a skill in this branch")
        db.execute(
            """UPDATE sessions SET diagnostic_finished = 1, mode = 'learning', placement_override = ?
               WHERE id = ?""",
            (chosen if chosen != recommended else None, session["id"]),
        )
        learning_session = self._session(db, session["id"])
        item = self._next_variant(db, learning_session, selection["key"])
        self._add_question(db, learning_session, item, question["ordinal"] + 1)

    def _review_action(self, db, session, question, action):
        if action not in {"next", "skip"}:
            conflict("Recall requires an independent answer")
        if action == "next" and question["status"] != "answered":
            conflict("Answer or skip the review question")
        if question["status"] == "open":
            self._skip_question(db, question["id"])
        db.execute("UPDATE sessions SET status = 'completed', ended_at = ? WHERE id = ?",
                   (self._now(), session["id"]))

    def _learning_action(self, db, session, question, attempt, action):
        skill = self._skill_key(db, question["skill_id"])
        if action == "explain":
            self._explain_and_check(db, session, question, skill)
            return
        if action == "hint":
            if not attempt or attempt["status"] != "evaluated":
                conflict("Try an independent answer before requesting a hint")
            level = min(max(2, question["assistance_level"] + 1), 4)
            guidance = self._guidance(db, question["skill_id"], skill, level)
            db.execute(
                """UPDATE questions SET status = 'open', assistance_level = ?, assistance_text = ?,
                   answer_exposed_at = ? WHERE id = ?""", (level, guidance, self._now(), question["id"]),
            )
            return
        if action == "skip":
            if question["status"] != "answered":
                self._skip_question(db, question["id"])
            self._advance_learning(db, session, question, skill)
            return
        if question["status"] != "answered":
            conflict("Answer or skip the current learning question")
        if (not question["assistance_level"] and session["failed_attempts_for_idea"]
                and self._next_variant(db, session, skill)):
            db.execute("UPDATE questions SET status = 'open' WHERE id = ?", (question["id"],))
            return
        self._advance_learning(db, session, question, skill)

    def _after_learning_evaluation(self, db, session, question, outcome):
        failures = session["failed_attempts_for_idea"] + 1 if outcome == "practice" else 0
        db.execute("UPDATE sessions SET failed_attempts_for_idea = ? WHERE id = ?", (failures, session["id"]))
        skill = self._skill_key(db, question["skill_id"])
        if failures >= FAILURES_BEFORE_EXPLANATION and self._next_variant(db, session, skill):
            self._explain_and_check(db, session, question, skill)

    def _advance_learning(self, db, session, question, skill, *, guidance=None):
        fresh = self._next_variant(db, session, skill)
        if fresh is None:
            conflict("You have reached the end of the pilot questions for this skill. Finish the session.")
        self._add_question(db, session, fresh, question["ordinal"] + 1, guidance=guidance)
        db.execute("UPDATE sessions SET failed_attempts_for_idea = 0 WHERE id = ?", (session["id"],))

    def _explain_and_check(self, db, session, question, skill):
        guidance = self._guidance(db, question["skill_id"], skill, 5)
        self._advance_learning(db, session, question, skill, guidance=guidance)
        db.execute("UPDATE questions SET answer_exposed_at = ? WHERE id = ?", (self._now(), question["id"]))

    @staticmethod
    def _guidance(db, skill_id, skill, level):
        row = db.execute("SELECT curriculum_id, version, criteria_json FROM skills WHERE id = ?", (skill_id,)).fetchone()
        if (row["curriculum_id"], row["version"]) == PILOT_CURRICULUM and skill in ASSISTANCE:
            return ASSISTANCE[skill][level]
        rubric = json.loads(row["criteria_json"])
        return {
            2: "Identify the constraint that most changes your decision.",
            3: "Connect the choice to a likely failure and one observation that would reveal it.",
            4: rubric["criteria"],
            5: f"Use the stated constraint to compare alternatives and explain how you would verify the result. {rubric['criteria']}",
        }[level]

    def _next_variant(self, db, session, skill, *, harder_than=None, easier_than=None):
        used = {row["scenario_key"] for row in db.execute(
            "SELECT scenario_key FROM questions WHERE session_id = ?", (session["id"],)
        )}
        skill_id = db.execute(
            "SELECT id FROM skills WHERE curriculum_id = ? AND version = ? AND external_id = ?",
            (session["curriculum_id"], session["curriculum_version"], skill),
        ).fetchone()[0]
        seen = self._seen_scenarios(db, skill_id)
        variants = bank(self._document(db, session), skill)
        difficulty = harder_than if harder_than is not None else easier_than
        return min((item for item in variants if item.scenario not in used
                    and (harder_than is None or item.target_level > harder_than)
                    and (easier_than is None or item.target_level < easier_than)),
                   key=lambda item: (abs(item.target_level - difficulty) if difficulty is not None else 0,
                                     seen.get(item.scenario, 0)), default=None)

    @staticmethod
    def _seen_scenarios(db, skill_id):
        return {row["scenario_key"]: row["last_seen"] for row in db.execute(
            """SELECT scenario_key, MAX(rowid) AS last_seen
               FROM questions WHERE skill_id = ? GROUP BY scenario_key""", (skill_id,),
        )}

    @staticmethod
    def _session(db, session_id):
        return require_row(db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone(), "Session")

    @staticmethod
    def _current_question(db, session_id):
        return db.execute(
            "SELECT * FROM questions WHERE session_id = ? ORDER BY ordinal DESC LIMIT 1", (session_id,)
        ).fetchone()

    def _active_question(self, db, question_id, *, allow_expired=False):
        question = require_row(
            db.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone(), "Question"
        )
        session = self._session(db, question["session_id"])
        self._require_active(session)
        if not allow_expired:
            self._open_course(db, session["course_id"])
        if (self._diagnostic_finished(session) and not allow_expired) or (
            self._current_question(db, session["id"])["id"] != question_id
        ):
            conflict("This is no longer the current question")
        return question, session

    def _diagnostic_finished(self, session):
        deadline = datetime.fromisoformat(session["started_at"]) + timedelta(minutes=DIAGNOSTIC_LIMIT_MINUTES)
        return session["mode"] == "diagnostic" and (
            session["diagnostic_finished"] or self.clock() >= deadline
        )

    @staticmethod
    def _require_active(session):
        if session["status"] != "active":
            conflict("Resume the session before continuing")

    @staticmethod
    def _require_idle(attempt):
        if attempt and attempt["status"] == "evaluating":
            conflict("This answer is being evaluated")

    @staticmethod
    def _attempt(db, attempt_id):
        return require_row(db.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone(), "Attempt")

    @staticmethod
    def _latest_attempt(db, question_id):
        return db.execute(
            "SELECT * FROM attempts WHERE question_id = ? ORDER BY ordinal DESC LIMIT 1", (question_id,)
        ).fetchone()

    @staticmethod
    def _attempt_view(attempt):
        view = {field: attempt[field] for field in (
            "id", "status", "edited_transcript", "idempotency_key", "assistance_level", "parent_attempt_id",
            "recording_id", "manual_note",
        )}
        view["input_type"] = "voice" if attempt["recording_id"] else "text"
        view["artifact"] = {"kind": attempt["artifact_kind"], "text": attempt["artifact_text"]} if attempt["artifact_kind"] else None
        return view

    def _attempt_result(self, db, attempt_id):
        attempt = self._attempt(db, attempt_id)
        question = db.execute("SELECT session_id FROM questions WHERE id = ?", (attempt["question_id"],)).fetchone()
        return {"attempt": self._attempt_view(attempt), "session": self._snapshot(db, question["session_id"])}

    @staticmethod
    def _skill_key(db, skill_id):
        return db.execute("SELECT external_id FROM skills WHERE id = ?", (skill_id,)).fetchone()[0]

    def _add_question(self, db, session, item: Question, ordinal: int, *, guidance=None,
                      review_kind=None, review_source=None, rubric_override=None, verified_facts=None):
        skill = db.execute(
            "SELECT id FROM skills WHERE curriculum_id = ? AND version = ? AND external_id = ?",
            (session["curriculum_id"], session["curriculum_version"], item.skill),
        ).fetchone()
        db.execute(
            """INSERT INTO questions (id, session_id, skill_id, ordinal, text, scenario_key, target_level,
               mode, assistance_text, created_at, review_kind, review_source_id, transfer_scenario,
               edge_case_scenario, rubric_override, verified_facts_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (new_id(), session["id"], skill["id"], ordinal, item.text, item.scenario,
             item.target_level, session["mode"], guidance, self._now(), review_kind, review_source,
             item.transfer, item.edge_case, rubric_override, json.dumps(verified_facts) if verified_facts else None),
        )

    @staticmethod
    def _skip_question(db, question_id):
        db.execute("UPDATE questions SET status = 'skipped' WHERE id = ?", (question_id,))

    def _placement(self, db, session):
        document = self._document(db, session)
        keys = next(branch["skill_ids"] for branch in document["branches"] if branch["id"] == session["branch_id"])
        rows = {row["key"]: dict(row) for row in db.execute(
            """SELECT s.id, s.external_id AS key, s.title,
                      MAX(CASE WHEN e.outcome IS NULL OR e.outcome != 'clarify' THEN a.proposed_level END)
                          AS provisional_level
               FROM skills s
               LEFT JOIN questions q ON q.skill_id = s.id AND q.session_id = ? AND q.mode = 'diagnostic'
               LEFT JOIN attempts t ON t.question_id = q.id
               LEFT JOIN assessments a ON a.attempt_id = t.id
               LEFT JOIN evidence e ON e.assessment_id = a.id
               WHERE s.curriculum_id = ? AND s.version = ?
               GROUP BY s.id ORDER BY s.external_id""",
            (session["id"], session["curriculum_id"], session["curriculum_version"]),
        )}
        return [rows[key] for key in keys]

    @staticmethod
    def _recommended(placement):
        return min(placement, key=lambda item: item["provisional_level"] or 0)["id"]

    def _snapshot(self, db, session_id):
        session = self._session(db, session_id)
        question = self._current_question(db, session_id)
        latest = self._latest_attempt(db, question["id"])
        pending = latest and latest["status"] in {"submitted", "evaluating"}
        finished = self._diagnostic_finished(session) and not pending
        view = {
            "id": session["id"], "mode": session["journey"] or ("recall" if question["review_kind"] else session["mode"]),
            "status": session["status"],
            "course_id": session["course_id"], "curriculum_id": session["curriculum_id"],
            "curriculum_version": session["curriculum_version"],
            "report": json.loads(session["journey_report_json"]) if session["journey_report_json"] else None,
            "feedback_policy": session["feedback_policy"],
            "diagnostic_count": session["diagnostic_count"],
            "diagnostic_total": len(self._diagnostic_bank(self._document(db, session), session)),
            "diagnostic_finished": bool(finished), "started_at": session["started_at"],
            "diagnostic_deadline": (
                datetime.fromisoformat(session["started_at"]) + timedelta(minutes=DIAGNOSTIC_LIMIT_MINUTES)
            ).isoformat(),
            "placement": None, "question": None, "attempt": None, "feedback": None,
        }
        if finished:
            placement = self._placement(db, session)
            view["placement"] = {"skills": placement, "recommended_skill_id": self._recommended(placement)}
        if session["journey"]:
            view["assessment_number"] = question["ordinal"]
            view["assessment_total"] = (
                len(INTERVIEWS[session["interview_track"]]) if session["journey"] == "interview"
                else len(self._document(db, session)["skills"]) + 1
            )
        if session["status"] == "completed":
            view["has_recordings"] = bool(db.execute(
                """SELECT 1 FROM recordings r JOIN attempts a ON a.id = r.attempt_id
                   JOIN questions q ON q.id = a.question_id WHERE q.session_id = ? LIMIT 1""",
                (session_id,),
            ).fetchone())
        if not finished and session["status"] != "completed":
            view["question"] = {field: question[field] for field in (
                "id", "text", "status", "assistance_level", "assistance_text"
            )}
            view["attempt"] = self._attempt_view(latest) if latest else None
            if latest:
                view["attempt"]["has_recordings"] = bool(db.execute(
                    "SELECT 1 FROM recordings WHERE attempt_id = ? LIMIT 1", (latest["id"],)
                ).fetchone())
            if session["mode"] == "diagnostic" and latest and question["status"] == "open":
                clarification = db.execute(
                    """SELECT 1 FROM evidence e JOIN assessments a ON a.id = e.assessment_id
                       WHERE a.attempt_id = ? AND e.outcome = 'clarify'""", (latest["id"],),
                ).fetchone()
                if clarification:
                    view["feedback"] = {"outcome": "clarify", "strength": None, "evidence": [],
                                        "gap": "Clarify the claim you meant in your answer."}
            if session["mode"] == "learning":
                evaluation = db.execute(
                    """SELECT a.feedback_json, a.evidence_json FROM assessments a
                       JOIN attempts t ON t.id = a.attempt_id
                       WHERE t.question_id = ? ORDER BY t.ordinal DESC LIMIT 1""",
                    (question["id"],),
                ).fetchone()
                if evaluation:
                    feedback = json.loads(evaluation["feedback_json"])
                    if session["journey"] and session["feedback_policy"] == "session":
                        if feedback["outcome"] == "clarify" and question["status"] == "open":
                            view["feedback"] = {"outcome": "clarify", "evidence": [], "strength": None,
                                                "gap": "Clarify the claim you meant in your answer."}
                    else:
                        view["feedback"] = {**feedback, "evidence": json.loads(evaluation["evidence_json"])}
                view["has_fresh_question"] = not (question["review_kind"] or session["journey"]) and self._next_variant(
                    db, session, self._skill_key(db, question["skill_id"])
                ) is not None
                if latest and question["status"] == "answered" and not session["journey"]:
                    branch = next(branch["skill_ids"] for branch in self._document(db, session)["branches"]
                                  if branch["id"] == session["branch_id"])
                    states = {skill["external_id"]: dict(skill) for skill in db.execute(
                        """SELECT k.id, k.external_id, k.title, st.mastery_level, k.id = ? AS focused
                           FROM skills k LEFT JOIN skill_state st ON st.skill_id = k.id
                           WHERE k.curriculum_id = ? AND k.version = ?
                           ORDER BY k.external_id""",
                        (question["skill_id"], session["curriculum_id"], session["curriculum_version"]),
                    )}
                    view["progress"] = {"skills": [states[key] for key in branch]}
        return view
