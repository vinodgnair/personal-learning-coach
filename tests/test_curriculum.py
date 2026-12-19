import json
import sqlite3

from pydantic import ValidationError
import pytest

from coach.config import ROOT
from coach.curriculum import Curriculum, CurriculumConflict, import_curriculum
from coach.db import Database, MIGRATIONS
from coach.learning import skill_detail


@pytest.fixture
def document():
    return json.loads((ROOT / "CURRICULUM.json").read_text(encoding="utf-8-sig"))


def test_bundled_curriculum(document):
    curriculum = Curriculum.model_validate(document)
    assert len(curriculum.skills) == 23
    assert len(curriculum.branches) == 6
    assert len(curriculum.days_plan) == 7


@pytest.mark.parametrize(("prerequisite", "message"), [
    ("nonexistent", "existing skills"),
    ("resume", "acyclic"),
])
def test_invalid_prerequisites(document, prerequisite, message):
    document["skills"][0]["prerequisites"] = [prerequisite]
    with pytest.raises(ValidationError, match=message):
        Curriculum.model_validate(document)


def test_duplicate_skill_id(document):
    document["skills"][1]["id"] = document["skills"][0]["id"]
    with pytest.raises(ValidationError, match="Skill IDs must be unique"):
        Curriculum.model_validate(document)


def test_import_is_versioned_and_migration_is_repeatable(document, tmp_path):
    db = Database(tmp_path / "coach.sqlite3")
    db.initialize()
    db.initialize()
    with db.connect(write=True) as connection:
        import_curriculum(connection, document)
        import_curriculum(connection, document)
        document["skills"][0]["target_level"] = 4
        with pytest.raises(CurriculumConflict):
            import_curriculum(connection, document)
        document["version"] = "2.1"
        import_curriculum(connection, document)
        rows = connection.execute(
            "SELECT id, target_level FROM skills WHERE external_id = 'narrative' ORDER BY version"
        ).fetchall()
        assert [row["target_level"] for row in rows] == [5, 4]
        assert rows[0]["id"] != rows[1]["id"]
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_milestone_one_database_upgrades_without_inventing_mastery(document, tmp_path):
    database = Database(tmp_path / "coach.sqlite3")
    at = "2026-01-01T09:00:00+00:00"
    with sqlite3.connect(database.path) as connection:
        connection.executescript((MIGRATIONS / "001_text_sessions.sql").read_text(encoding="utf-8"))
        connection.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO schema_migrations VALUES (1)")
        import_curriculum(connection, document)
        skill = connection.execute("SELECT id FROM skills WHERE external_id = 'narrative'").fetchone()[0]
        connection.execute(
            """INSERT INTO sessions (id, curriculum_id, curriculum_version, branch_id, mode,
                       course_mode, status, started_at)
               VALUES ('session', ?, ?, 'branch-1', 'diagnostic', 'timeboxed', 'completed', ?)""",
            (document["id"], document["version"], at),
        )
        connection.execute(
            """INSERT INTO questions (id, session_id, skill_id, ordinal, mode, text, scenario_key,
                       target_level, status, created_at)
               VALUES ('question', 'session', ?, 1, 'diagnostic', 'How would you explain your role?',
                       'pilot', 2, 'answered', ?)""", (skill, at),
        )
        connection.execute(
            """INSERT INTO attempts (id, question_id, ordinal, status, input_type, edited_transcript,
                       assistance_level, created_at, submitted_at)
               VALUES ('attempt', 'question', 1, 'evaluated', 'text', 'Original answer', 0, ?, ?)""", (at, at),
        )
        connection.execute(
            """INSERT INTO assessments (id, attempt_id, model_id, prompt_version, evidence_json,
                       feedback_json, proposed_level, created_at)
               VALUES ('assessment', 'attempt', 'mock', 'pilot', '["Original answer"]', '{}', 2, ?)""", (at,),
        )
    database.initialize()
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM skills").fetchone()[0] == 23
        assert connection.execute("SELECT COUNT(*) FROM skill_state").fetchone()[0] == 0
        assert [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")] == [1, 2, 3, 4, 5]
        detail = skill_detail(connection, skill)
        assert detail["mastery_level"] is None
        assert detail["legacy_assessments"][0]["quotes"] == ["Original answer"]
