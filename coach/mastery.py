from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import json
import sqlite3

from .tutor import Evaluation


@dataclass(frozen=True)
class ReviewPolicy:
    recall_hours: int = 24
    assisted_days: int = 1
    independent_days: int = 2
    transfer_days: int = 3
    repeated_days: int = 7
    max_days: int = 14

    @classmethod
    def read(cls, document: str):
        curriculum = json.loads(document)
        review = curriculum.get("review_policy", {})
        learning = curriculum.get("learning_policy", {})

        def interval(value, default):
            return value if type(value) is int and value > 0 else default

        return cls(
            recall_hours=interval(learning.get("delayed_recall_min_hours"), 24),
            assisted_days=interval(review.get("assisted_days"), 1),
            independent_days=interval(review.get("independent_days"), 2),
            transfer_days=interval(review.get("transfer_days"), 3),
            repeated_days=interval(review.get("repeated_mastery_days"), 7),
            max_days=interval(review.get("max_days"), 14),
        )


@dataclass(frozen=True)
class Check:
    id: str
    session: str
    scenario: str
    submitted: datetime
    issued: datetime
    session_started: datetime
    exposed: datetime | None
    mode: str
    review_kind: str | None
    review_source: str | None
    target: int
    level: int
    outcome: str
    independent: bool
    fresh: bool
    quoted: bool
    transfer: bool
    edge_case: bool
    teach_back: bool
    misconception: str | None = None

    @property
    def depth(self) -> int:
        return min(self.level, self.target, 5 if self.transfer and self.fresh else 3)


@dataclass
class Progress:
    level: int | None = None
    provisional: int | None = None
    last_independent: datetime | None = None
    due: datetime | None = None
    review_kind: str | None = None
    review_source: str | None = None
    misconception: str | None = None
    repeated_successes: int = 0
    decisions: dict[str, dict] = field(default_factory=dict)


def calculate(checks: list[Check], policy: ReviewPolicy) -> Progress:
    progress = Progress()
    candidates: list[Check] = []
    answered = set()
    delay = timedelta(hours=policy.recall_hours)
    for check in checks:
        before = progress.level
        decision = {
            "before": before, "after": before, "delayed": False, "spaced": False,
            "eligible_independent_check": False, "review_changed": False,
            "demonstrated_depth": check.depth if check.outcome == "demonstrated" and check.quoted else None,
        }
        progress.decisions[check.id] = decision
        if check.outcome == "clarify" or not check.quoted:
            continue
        identity = (check.session, check.scenario)
        if identity in answered:
            check = replace(check, independent=False)
        answered.add(identity)
        decision["independent_after_audit"] = check.independent
        if check.mode == "diagnostic" or not check.independent:
            cap = 5 if check.mode == "diagnostic" else 3
            progress.provisional = max(progress.provisional or 0, min(check.level, check.target, cap))
        if check.misconception:
            progress.misconception = check.misconception
        elif check.mode != "diagnostic" and check.outcome == "demonstrated" and check.independent:
            progress.misconception = None
        if check.mode == "diagnostic":
            continue

        source = check.review_source == progress.review_source and progress.due is not None
        clean = check.exposed is None or check.issued >= check.exposed + delay
        spaced = bool(
            check.review_kind == "spaced" and source and progress.review_kind == "spaced"
            and check.independent and clean and check.issued >= progress.due
        )
        decision["spaced"] = spaced
        if check.independent:
            progress.last_independent = check.submitted

        passed = check.outcome == "demonstrated"
        if not passed:
            if spaced and before is not None and before > 0 and check.target >= before and check.level < before:
                progress.level = before - 1
                candidates.clear()
            elif check.independent and check.level == 0 and before is None:
                progress.level = 0
        elif check.independent and check.fresh and check.depth > 0:
            decision["eligible_independent_check"] = True
            eligible = [
                prior for prior in candidates
                if spaced and prior.session != check.session and prior.scenario != check.scenario
                and check.session_started >= prior.submitted and check.issued >= prior.submitted + delay
            ]
            decision["delayed"] = bool(eligible)
            for prior in eligible:
                candidate = min(check.depth, prior.depth)
                fifth_level = (check.edge_case or prior.edge_case) and (check.teach_back or prior.teach_back)
                if candidate == 5 and not fifth_level:
                    candidate = 4
                if candidate > (progress.level or 0):
                    progress.level = candidate
            candidates.append(check)

        if not check.review_kind or source:
            _schedule(progress, check, policy, spaced, before, passed)
            decision["review_changed"] = True
        decision["after"] = progress.level
    return progress


def _schedule(progress, check, policy, spaced, before, passed):
    kind = "spaced"
    if not passed:
        progress.repeated_successes = 0
        kind, days = "practice", 0
    elif not check.independent:
        progress.repeated_successes = 0
        days = policy.assisted_days
    elif spaced and before and check.depth >= before:
        progress.repeated_successes += 1
        days = policy.repeated_days if progress.repeated_successes == 1 else policy.max_days
    else:
        if spaced:
            progress.repeated_successes = 0
        days = policy.transfer_days if check.depth >= 4 else policy.independent_days
    progress.due = check.submitted + timedelta(days=days)
    progress.review_kind = kind
    progress.review_source = check.id


def record_evidence(db: sqlite3.Connection, assessment: str, attempt, question, evaluation: Evaluation) -> Progress:
    previous = db.execute(
        """SELECT 1 FROM attempts t JOIN assessments a ON a.attempt_id = t.id
           LEFT JOIN evidence e ON e.assessment_id = a.id
           WHERE t.question_id = ? AND t.ordinal < ?
             AND (e.outcome IS NULL OR e.outcome != 'clarify') LIMIT 1""",
        (question["id"], attempt["ordinal"]),
    ).fetchone()
    earlier_scenario = db.execute(
        """SELECT 1 FROM questions
           WHERE skill_id = ? AND scenario_key = ?
             AND rowid < (SELECT rowid FROM questions WHERE id = ?) LIMIT 1""",
        (question["skill_id"], question["scenario_key"], question["id"]),
    ).fetchone()
    exposure = db.execute(
        """SELECT MAX(answer_exposed_at) FROM questions
           WHERE skill_id = ? AND answer_exposed_at <= ?""",
        (question["skill_id"], attempt["submitted_at"]),
    ).fetchone()[0]
    independent = attempt["assistance_level"] < 2 and previous is None
    db.execute(
        """INSERT INTO evidence (assessment_id, skill_id, outcome, demonstrated_level, independent,
           fresh_scenario, last_exposure_at, transfer, edge_case, teach_back, observations_json, misconception)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            assessment, question["skill_id"], evaluation.outcome, min(evaluation.proposed_level, question["target_level"]),
            independent, earlier_scenario is None, exposure,
            bool(question["transfer_scenario"] and evaluation.transfer_quote),
            bool(question["edge_case_scenario"] and evaluation.edge_case_quote),
            bool(evaluation.teach_back_quote),
            json.dumps(evaluation.model_dump(include={"transfer_quote", "edge_case_quote", "teach_back_quote"})),
            evaluation.misconception,
        ),
    )
    return recompute(db, question["skill_id"])


def evidence_rows(db: sqlite3.Connection, skill_id: str, *, through: datetime | None = None):
    cutoff = through.isoformat() if through else None
    return db.execute(
        """SELECT e.*, t.submitted_at, t.assistance_level, a.evidence_json, a.model_id, a.prompt_version,
                  q.session_id, q.scenario_key, q.created_at AS issued_at, q.mode, q.target_level,
                  q.review_kind, q.review_source_id, s.started_at,
                  o.outcome AS override_outcome, o.level AS override_level, o.quote AS override_quote
           FROM evidence e JOIN assessments a ON a.id = e.assessment_id
           JOIN attempts t ON t.id = a.attempt_id
           JOIN questions q ON q.id = t.question_id JOIN sessions s ON s.id = q.session_id
           LEFT JOIN assessment_overrides o ON o.revision = (
               SELECT MAX(revision) FROM assessment_overrides WHERE assessment_id = e.assessment_id
                 AND (? IS NULL OR created_at <= ?)
           )
           WHERE e.skill_id = ? AND (? IS NULL OR t.submitted_at <= ?) ORDER BY t.submitted_at, e.rowid""",
        (cutoff, cutoff, skill_id, cutoff, cutoff),
    ).fetchall()


def progress_from_rows(db: sqlite3.Connection, skill_id: str, rows) -> Progress:
    document = db.execute(
        """SELECT c.document FROM curricula c JOIN skills s ON s.curriculum_id = c.id
           AND s.version = c.version WHERE s.id = ?""", (skill_id,),
    ).fetchone()[0]
    checks = [
        Check(
            row["assessment_id"], row["session_id"], row["scenario_key"],
            datetime.fromisoformat(row["submitted_at"]), datetime.fromisoformat(row["issued_at"]),
            datetime.fromisoformat(row["started_at"]),
            datetime.fromisoformat(row["last_exposure_at"]) if row["last_exposure_at"] else None,
            row["mode"], row["review_kind"], row["review_source_id"], row["target_level"],
            row["demonstrated_level"] if row["override_level"] is None else row["override_level"],
            row["override_outcome"] or row["outcome"], bool(row["independent"]), bool(row["fresh_scenario"]),
            bool(row["override_quote"] or json.loads(row["evidence_json"])),
            bool(row["transfer"]), bool(row["edge_case"]), bool(row["teach_back"]),
            row["misconception"] if row["override_outcome"] is None else None,
        )
        for row in rows
    ]
    return calculate(checks, ReviewPolicy.read(document))


def recompute(db: sqlite3.Connection, skill_id: str) -> Progress:
    progress = progress_from_rows(db, skill_id, evidence_rows(db, skill_id))
    db.execute(
        """INSERT INTO skill_state (skill_id, mastery_level, provisional_level, last_independent_at,
           next_review_at, review_kind, review_source_id, misconception) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (skill_id) DO UPDATE SET mastery_level = excluded.mastery_level,
           provisional_level = excluded.provisional_level, last_independent_at = excluded.last_independent_at,
           next_review_at = excluded.next_review_at, review_kind = excluded.review_kind,
           review_source_id = excluded.review_source_id, misconception = excluded.misconception""",
        (
            skill_id, progress.level, progress.provisional,
            progress.last_independent.isoformat() if progress.last_independent else None,
            progress.due.isoformat() if progress.due else None, progress.review_kind,
            progress.review_source, progress.misconception,
        ),
    )
    return progress
