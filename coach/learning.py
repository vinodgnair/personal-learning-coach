from datetime import datetime
import json
import sqlite3

from .mastery import evidence_rows, progress_from_rows, recompute


def due_reviews(db: sqlite3.Connection, at: datetime) -> list[dict]:
    return [dict(row) for row in db.execute(
        """SELECT k.id AS skill_id, k.title, k.external_id, k.curriculum_id, k.version,
                  st.next_review_at, st.review_kind, st.review_source_id, st.mastery_level,
                  e.demonstrated_level
           FROM skill_state st JOIN skills k ON k.id = st.skill_id
           JOIN evidence e ON e.assessment_id = st.review_source_id
           JOIN assessments a ON a.id = st.review_source_id JOIN attempts t ON t.id = a.attempt_id
           JOIN questions q ON q.id = t.question_id JOIN sessions s ON s.id = q.session_id
           WHERE st.next_review_at <= ? AND (
               st.review_kind = 'spaced' OR s.status != 'active' OR (
                   SELECT COUNT(*) FROM questions later
                   WHERE later.session_id = q.session_id AND later.ordinal > q.ordinal
                     AND later.status IN ('answered', 'skipped')
               ) >= 2
           )
           ORDER BY st.next_review_at, k.external_id""", (at.isoformat(),),
    )]


def dashboard(db: sqlite3.Connection, at: datetime, curriculum_id: str, version: str) -> dict:
    stored = db.execute(
        "SELECT document FROM curricula WHERE id = ? AND version = ?", (curriculum_id, version)
    ).fetchone()
    if stored is None:
        raise LookupError("Curriculum version not found")
    curriculum = json.loads(stored["document"])
    due = [item for item in due_reviews(db, at)
           if (item["curriculum_id"], item["version"]) == (curriculum_id, version)]
    due_ids = {entry["skill_id"] for entry in due}
    rows = db.execute(
        """SELECT k.id, k.external_id AS key, k.title, k.target_level, st.mastery_level, st.next_review_at,
                  st.review_kind, st.misconception, st.last_independent_at,
                  COALESCE(st.provisional_level, (
                      SELECT MAX(a.proposed_level) FROM questions q JOIN attempts t ON t.question_id = q.id
                      JOIN assessments a ON a.attempt_id = t.id
                      LEFT JOIN evidence e ON e.assessment_id = a.id
                      WHERE q.skill_id = k.id AND q.mode = 'diagnostic' AND e.assessment_id IS NULL
                  )) AS provisional_level,
                  (SELECT COUNT(*) FROM evidence e WHERE e.skill_id = k.id) AS evidence_count
           FROM skills k LEFT JOIN skill_state st ON st.skill_id = k.id
           WHERE k.curriculum_id = ? AND k.version = ?""", (curriculum_id, version),
    ).fetchall()
    skills = {row["key"]: dict(row) for row in rows}
    for entry in curriculum["skills"]:
        skill = skills[entry["id"]]
        skill["priority"] = entry.get("priority", 0)
        skill["due"] = skill["id"] in due_ids
        skill["available"] = True
        skill["unmet_prerequisites"] = [
            skills[key]["title"] for key in entry["prerequisites"]
            if skills[key]["mastery_level"] is None
            or skills[key]["mastery_level"] < min(3, skills[key]["target_level"])
        ]
    levels = [skill["mastery_level"] for skill in skills.values() if skill["mastery_level"] is not None]
    gaps = [
        skill for skill in skills.values() if skill["available"]
        and (skill["mastery_level"] or 0) < skill["target_level"] and not skill["unmet_prerequisites"]
    ]
    recommended = next((item for item in due if skills[item["external_id"]]["available"]), None)
    if recommended:
        action = {"kind": "review", "skill_id": recommended["skill_id"], "title": recommended["title"]}
    elif gaps:
        gap = max(gaps, key=lambda skill: (skill["priority"], skill["target_level"] - (skill["mastery_level"] or 0)))
        branch_id = next(branch["id"] for branch in curriculum["branches"] if gap["key"] in branch["skill_ids"])
        diagnostic_complete = db.execute(
            """SELECT 1 FROM sessions s WHERE curriculum_id = ? AND curriculum_version = ?
               AND branch_id = ? AND diagnostic_finished = 1 AND EXISTS (
                   SELECT 1 FROM questions q WHERE q.session_id = s.id AND q.mode = 'diagnostic'
               ) LIMIT 1""", (curriculum_id, version, branch_id),
        ).fetchone() is not None
        action = {"kind": "learn", "skill_id": gap["id"], "title": gap["title"],
                  "diagnostic_complete": diagnostic_complete, "branch_id": branch_id}
    else:
        action = None
    return {
        "title": curriculum["title"], "assessed": len(levels), "total": len(skills),
        "mastery_percent": round(100 * sum(levels) / (5 * len(levels))) if levels else None,
        "due_count": len(due), "recommendation": action,
        "branches": [
            {"id": branch["id"], "title": branch["title"], "skills": [skills[key] for key in branch["skill_ids"]]}
            for branch in curriculum["branches"]
        ],
    }


def skill_detail(db: sqlite3.Connection, skill_id: str) -> dict:
    skill = db.execute(
        """SELECT k.id, k.title, k.target_level, st.mastery_level, st.provisional_level, st.next_review_at,
                  st.misconception, st.review_kind
           FROM skills k LEFT JOIN skill_state st ON st.skill_id = k.id WHERE k.id = ?""", (skill_id,),
    ).fetchone()
    if skill is None:
        raise LookupError("Skill not found")
    rows = evidence_rows(db, skill_id)
    decisions = progress_from_rows(db, skill_id, rows).decisions
    revisions = {}
    for revision in db.execute(
        """SELECT o.* FROM assessment_overrides o JOIN evidence e ON e.assessment_id = o.assessment_id
           WHERE e.skill_id = ? ORDER BY o.revision""", (skill_id,),
    ):
        revisions.setdefault(revision["assessment_id"], []).append(dict(revision))
    legacy = [
        {**dict(row), "quotes": json.loads(row["evidence_json"])}
        for row in db.execute(
            """SELECT a.id, a.proposed_level, a.evidence_json, a.model_id, q.mode, t.submitted_at
               FROM assessments a JOIN attempts t ON t.id = a.attempt_id JOIN questions q ON q.id = t.question_id
               JOIN sessions s ON s.id = q.session_id
               LEFT JOIN evidence e ON e.assessment_id = a.id
               WHERE q.skill_id = ? AND e.assessment_id IS NULL AND s.journey IS NULL ORDER BY t.submitted_at DESC""",
            (skill_id,),
        )
    ]
    return {
        **dict(skill),
        "legacy_assessments": legacy,
        "evidence": [
            {
                "id": row["assessment_id"], "at": row["submitted_at"], "scenario": row["scenario_key"],
                "target": row["target_level"],
                "mode": "recall" if row["review_kind"] else row["mode"], "assistance": row["assistance_level"],
                "independent": bool(row["independent"]), "fresh": bool(row["fresh_scenario"]),
                "edge_case": bool(row["edge_case"]), "teach_back": bool(row["teach_back"]),
                "transfer": bool(row["transfer"]),
                "outcome": row["outcome"], "level": row["demonstrated_level"],
                "effective_outcome": row["override_outcome"] or row["outcome"],
                "effective_level": row["demonstrated_level"] if row["override_level"] is None else row["override_level"],
                "quotes": json.loads(row["evidence_json"]), "reviews": revisions.get(row["assessment_id"], []),
                "observations": json.loads(row["observations_json"]),
                "model": row["model_id"], "policy": row["prompt_version"], **decisions[row["assessment_id"]],
            }
            for row in reversed(rows)
        ],
    }


def override(db, assessment_id, outcome, level, quote, note, at):
    original = db.execute(
        """SELECT e.skill_id, a.evidence_json, q.target_level, t.edited_transcript, t.artifact_text
           FROM evidence e JOIN assessments a ON a.id = e.assessment_id JOIN attempts t ON t.id = a.attempt_id
           JOIN questions q ON q.id = t.question_id WHERE e.assessment_id = ?""", (assessment_id,),
    ).fetchone()
    if original is None:
        raise LookupError("Assessment evidence not found")
    if level > original["target_level"] or (outcome == "demonstrated" and not level):
        raise ValueError("Choose a demonstrated level within the original question's target")
    if quote and not any(quote in source for source in (original["edited_transcript"], original["artifact_text"] or "")):
        raise ValueError("The supporting quote must appear in the submitted answer")
    if outcome != "clarify" and not (quote or json.loads(original["evidence_json"])):
        raise ValueError("A confirmed result needs a quote from the submitted answer")
    db.execute(
        """INSERT INTO assessment_overrides (assessment_id, outcome, level, quote, note, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""", (assessment_id, outcome, level, quote, note, at.isoformat()),
    )
    recompute(db, original["skill_id"])
    return skill_detail(db, original["skill_id"])
