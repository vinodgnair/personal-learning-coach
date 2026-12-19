CREATE TABLE courses (
    id TEXT PRIMARY KEY,
    curriculum_id TEXT NOT NULL,
    curriculum_version TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('timeboxed', 'mastery')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reopened', 'completed')),
    started_at TEXT NOT NULL,
    ended_at TEXT,
    report_json TEXT,
    FOREIGN KEY (curriculum_id, curriculum_version) REFERENCES curricula (id, version)
);

ALTER TABLE sessions ADD COLUMN course_id TEXT REFERENCES courses (id);
ALTER TABLE sessions ADD COLUMN journey TEXT CHECK (journey IN ('interview', 'final'));
ALTER TABLE sessions ADD COLUMN interview_track TEXT;
ALTER TABLE sessions ADD COLUMN feedback_policy TEXT NOT NULL DEFAULT 'question'
    CHECK (feedback_policy IN ('question', 'session'));
ALTER TABLE sessions ADD COLUMN journey_report_json TEXT;
ALTER TABLE questions ADD COLUMN rubric_override TEXT;
ALTER TABLE questions ADD COLUMN verified_facts_json TEXT;
ALTER TABLE attempts ADD COLUMN artifact_kind TEXT CHECK (artifact_kind IN ('text', 'code', 'diagram'));
ALTER TABLE attempts ADD COLUMN artifact_text TEXT;

CREATE INDEX sessions_course ON sessions (course_id, journey, status);

CREATE TABLE reopened_skills (
    course_id TEXT NOT NULL REFERENCES courses (id),
    skill_id TEXT NOT NULL REFERENCES skills (id),
    reopened_at TEXT NOT NULL,
    final_session_id TEXT NOT NULL REFERENCES sessions (id),
    PRIMARY KEY (course_id, skill_id)
);

CREATE TABLE resume_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    body TEXT NOT NULL,
    verified_claims_json TEXT NOT NULL
);
