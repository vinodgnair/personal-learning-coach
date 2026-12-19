from datetime import datetime, timedelta
import json

from .db import new_id
from .learning import dashboard
from .mastery import evidence_rows, progress_from_rows

WEIGHTS = {"accuracy": 25, "systems": 25, "application": 20, "tradeoffs": 15, "communication": 15}


def document_for(db, curriculum_id, version):
    row = db.execute(
        "SELECT document FROM curricula WHERE id = ? AND version = ?", (curriculum_id, version),
    ).fetchone()
    if row is None:
        raise LookupError("Curriculum version not found")
    return json.loads(row["document"])


def read_resume(db):
    row = db.execute("SELECT body, verified_claims_json FROM resume_profile WHERE id = 1").fetchone()
    return {"text": row["body"], "verified_claims": json.loads(row["verified_claims_json"])} if row else {
        "text": "", "verified_claims": [],
    }


def save_resume(db, text, claims):
    if any(claim not in text for claim in claims):
        raise ValueError("Each verified claim must be an exact excerpt from the resume")
    db.execute(
        """INSERT INTO resume_profile (id, body, verified_claims_json) VALUES (1, ?, ?)
           ON CONFLICT (id) DO UPDATE SET body = excluded.body, verified_claims_json = excluded.verified_claims_json""",
        (text, json.dumps(list(dict.fromkeys(claims)))),
    )
    return read_resume(db)


def assessment_feedback(evaluation, artifact):
    result = evaluation.model_dump(include={"outcome", "strength", "gap", "rubric", "unverified_claims"})
    rubric = result["rubric"] or {}
    result["content_score"] = weighted_score({key: value for key, value in rubric.items() if key != "communication"})
    result["communication_score"] = rubric.get("communication")
    result["interview_score"] = weighted_score(rubric)
    if artifact:
        result["strength"] = None
        result["gap"] = ("Include relevant assumptions and the checks you would use to verify the design."
                         if evaluation.outcome == "practice" else None)
        observations = {
            "structure": "The review considers the structure shown in the artifact.",
            "assumptions": "The review considers the stated assumptions.",
            "validation": "The review considers the proposed validation steps.",
        }
        result["artifact"] = {
            "observation": observations.get(evaluation.artifact_observation),
            "limitations": "Review is limited to the submitted text. Execution, rendering, and runtime behavior were not verified.",
            "execution_verified": False,
        }
    if evaluation.outcome == "clarify":
        result.update(strength=None, gap="Clarify the claim you meant in your answer.", rubric=None,
                      content_score=None, communication_score=None, interview_score=None, unverified_claims=[])
    return result


def weighted_score(rubric):
    applicable = {key: value for key, value in rubric.items() if value is not None}
    if not applicable:
        return None
    return round(
        100 * sum(WEIGHTS[key] * value for key, value in applicable.items())
        / (4 * sum(WEIGHTS[key] for key in applicable))
    )


def create_course(db, curriculum_id, version, mode, at):
    document_for(db, curriculum_id, version)
    cursor = db.execute(
        """INSERT INTO courses (id, curriculum_id, curriculum_version, mode, started_at)
           VALUES (?, ?, ?, ?, ?) RETURNING *""", (new_id(), curriculum_id, version, mode, at.isoformat()),
    )
    return cursor.fetchone()


def course_row(db, course_id):
    course = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        raise LookupError("Course not found")
    return course


def deadline(course, document):
    return datetime.fromisoformat(course["started_at"]) + timedelta(days=document["days"])


def course_view(db, course, at):
    document = document_for(db, course["curriculum_id"], course["curriculum_version"])
    start = datetime.fromisoformat(course["started_at"])
    day = max(1, min(document["days"], (at - start).days + 1))
    plan = next(item for item in document["days_plan"] if item["day"] == day)
    pending = db.execute(
        """SELECT id, status FROM sessions WHERE course_id = ? AND journey = 'final' AND status != 'completed'
           ORDER BY started_at DESC LIMIT 1""", (course["id"],),
    ).fetchone()
    blockers = mastery_blockers(db, course) if course["mode"] == "mastery" and course["status"] != "completed" else []
    expired = course["mode"] == "timeboxed" and at >= deadline(course, document)
    report = json.loads(course["report_json"]) if course["report_json"] else None
    if expired and report is None:
        report = readiness(db, course, at)
    return {
        "id": course["id"], "mode": course["mode"], "status": course["status"], "title": document["title"],
        "curriculum_id": course["curriculum_id"], "version": course["curriculum_version"],
        "day": day, "days": document["days"], "plan": plan, "expired": expired,
        "report": report, "blockers": blockers, "final_session": dict(pending) if pending else None,
        "branches": [{"id": branch["id"], "title": branch["title"]} for branch in document["branches"]],
    }


def mastery_blockers(db, course):
    rows = db.execute(
        """SELECT k.id, k.title, k.target_level, st.mastery_level, r.reopened_at
           FROM skills k LEFT JOIN skill_state st ON st.skill_id = k.id
           LEFT JOIN reopened_skills r ON r.skill_id = k.id AND r.course_id = ?
           WHERE k.curriculum_id = ? AND k.version = ? ORDER BY k.title""",
        (course["id"], course["curriculum_id"], course["curriculum_version"]),
    ).fetchall()
    blockers = []
    for row in rows:
        if row["mastery_level"] is None or row["mastery_level"] < row["target_level"]:
            blockers.append({"skill_id": row["id"], "title": row["title"], "reason": "target"})
        elif row["reopened_at"] and not refreshed(db, row):
            blockers.append({"skill_id": row["id"], "title": row["title"], "reason": "fresh check"})
    return blockers


def refreshed(db, skill):
    rows = evidence_rows(db, skill["id"])
    decisions = progress_from_rows(db, skill["id"], rows).decisions
    return any(
        row["submitted_at"] > skill["reopened_at"] and decision["eligible_independent_check"]
        and decision["demonstrated_depth"] >= skill["target_level"]
        and (skill["target_level"] < 5 or (row["edge_case"] and row["teach_back"]))
        for row in rows for decision in [decisions[row["assessment_id"]]]
    )


def readiness(db, course, at):
    document = document_for(db, course["curriculum_id"], course["curriculum_version"])
    cutoff = min(at, deadline(course, document))
    progress = dashboard(db, cutoff, course["curriculum_id"], course["curriculum_version"])
    skills = [skill for branch in progress["branches"] for skill in branch["skills"]]
    gaps = []
    delayed = []
    levels = []
    for skill in sorted(skills, key=lambda item: -item["priority"]):
        rows = evidence_rows(db, skill["id"], through=cutoff)
        state = progress_from_rows(db, skill["id"], rows)
        if state.level is not None:
            levels.append(state.level)
        if state.level is None or state.level < skill["target_level"]:
            gaps.append({
                "title": skill["title"], "target_level": skill["target_level"], "mastery_level": state.level,
                "provisional_level": state.provisional, "misconception": state.misconception,
                "next_review_at": state.due.isoformat() if state.due else None,
            })
        valid = [row for row in rows if state.decisions[row["assessment_id"]]["delayed"]]
        if valid:
            delayed.append({"title": skill["title"], "last": valid[-1]["submitted_at"]})
    interviews = [
        {"track": row["interview_track"], **json.loads(row["journey_report_json"])}
        for row in db.execute(
            """SELECT interview_track, journey_report_json FROM sessions
               WHERE course_id = ? AND journey = 'interview' AND journey_report_json IS NOT NULL AND ended_at <= ?
               ORDER BY ended_at DESC""", (course["id"], cutoff.isoformat()),
        )
    ]
    return {
        "kind": "readiness", "generated_at": at.isoformat(), "through": cutoff.isoformat(), "assessed": len(levels),
        "total": len(skills), "mastery_percent": round(100 * sum(levels) / (5 * len(levels))) if levels else None,
        "gaps": gaps, "delayed_recall": delayed, "interviews": interviews,
    }


def journey_rows(db, session_id):
    return db.execute(
        """SELECT q.id, q.ordinal, q.text, q.target_level, q.transfer_scenario, q.edge_case_scenario,
                  q.status, q.skill_id, k.title, a.proposed_level, a.evidence_json, a.feedback_json
           FROM questions q JOIN skills k ON k.id = q.skill_id
           LEFT JOIN assessments a ON a.id = (
               SELECT previous.id FROM assessments previous JOIN attempts t ON t.id = previous.attempt_id
               WHERE t.question_id = q.id ORDER BY t.ordinal DESC LIMIT 1
           )
           WHERE q.session_id = ? ORDER BY q.ordinal""", (session_id,),
    ).fetchall()


def interview_report(db, session_id):
    items = []
    for row in journey_rows(db, session_id):
        if row["status"] != "answered" or row["feedback_json"] is None:
            continue
        data = json.loads(row["feedback_json"])
        items.append({"question": row["text"], "evidence": json.loads(row["evidence_json"]), **data})

    def mean(field):
        ratings = [item[field] for item in items if item.get(field) is not None]
        return round(sum(ratings) / len(ratings), 1) if ratings else None

    return {"kind": "interview", "questions": items, "content_score": mean("content_score"),
            "communication_score": mean("communication_score"), "interview_score": mean("interview_score")}


def final_report(db, session, course, at):
    doc = document_for(db, course["curriculum_id"], course["curriculum_version"])
    rows = journey_rows(db, session["id"])
    results = []
    failed = []
    for row in rows:
        integrative = row["ordinal"] == len(doc["skills"]) + 1
        feedback = json.loads(row["feedback_json"]) if row["feedback_json"] else {}
        assessment = row["status"] == "answered"
        acceptable = feedback.get("outcome") == "demonstrated" or (
            row["target_level"] == 0 and feedback.get("outcome") == "practice"
        )
        passed = bool(assessment and acceptable
                      and row["proposed_level"] >= row["target_level"]
                      and json.loads(row["evidence_json"])
                      and (not row["transfer_scenario"] or feedback.get("transfer_observed"))
                      and (not row["edge_case_scenario"] or (
                          feedback.get("edge_case_observed") and feedback.get("teach_back_observed")
                      )))
        results.append({
            "title": "Integrative problem" if integrative else row["title"], "passed": passed,
            "answered": assessment, "integrative": integrative,
            "evidence": json.loads(row["evidence_json"]) if assessment and row["evidence_json"] else [],
            "next_step": feedback.get("gap") if assessment and not passed else None,
        })
        if not integrative and not passed and (assessment or row["status"] == "skipped"):
            failed.append(row["skill_id"])
    expected = len(doc["skills"]) + 1
    for position in range(len(rows) + 1, expected + 1):
        integrative = position == expected
        results.append({
            "title": "Integrative problem" if integrative else doc["skills"][position - 1]["title"],
            "passed": False, "answered": False, "integrative": integrative,
            "evidence": [], "next_step": None,
        })
    blocked = mastery_blockers(db, course)
    passed = len(rows) == expected and all(item["passed"] for item in results) and not blocked
    if passed:
        db.execute("DELETE FROM reopened_skills WHERE course_id = ?", (course["id"],))
    else:
        db.executemany(
            """INSERT INTO reopened_skills (course_id, skill_id, reopened_at, final_session_id)
               VALUES (?, ?, ?, ?) ON CONFLICT (course_id, skill_id) DO UPDATE
               SET reopened_at = excluded.reopened_at, final_session_id = excluded.final_session_id""",
            [(course["id"], key, at.isoformat(), session["id"]) for key in failed],
        )
    report = {
        "kind": "mastery", "passed": passed, "required_skills": len(doc["skills"]),
        "covered_skills": sum(item["answered"] and not item["integrative"] for item in results),
        "integrative_passed": any(item["integrative"] and item["passed"] for item in results),
        "items": results, "open_skills": len(mastery_blockers(db, course)),
    }
    db.execute(
        "UPDATE courses SET status = ?, ended_at = ?, report_json = ? WHERE id = ?",
        ("completed" if passed else "reopened", at.isoformat() if passed else None, json.dumps(report), course["id"]),
    )
    return report
