CREATE TABLE curricula (
    id TEXT NOT NULL,
    version TEXT NOT NULL,
    document TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY (id, version)
);

CREATE TABLE skills (
    id TEXT PRIMARY KEY,
    curriculum_id TEXT NOT NULL,
    version TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    target_level INTEGER NOT NULL CHECK (target_level BETWEEN 0 AND 5),
    prerequisites_json TEXT NOT NULL,
    criteria_json TEXT NOT NULL,
    UNIQUE (curriculum_id, version, external_id),
    FOREIGN KEY (curriculum_id, version) REFERENCES curricula (id, version)
);

CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    curriculum_id TEXT NOT NULL,
    curriculum_version TEXT NOT NULL,
    branch_id TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('diagnostic', 'learning')),
    course_mode TEXT NOT NULL CHECK (course_mode IN ('timeboxed', 'mastery')),
    status TEXT NOT NULL CHECK (status IN ('active', 'paused', 'completed')),
    diagnostic_count INTEGER NOT NULL DEFAULT 0,
    diagnostic_finished INTEGER NOT NULL DEFAULT 0,
    failed_attempts_for_idea INTEGER NOT NULL DEFAULT 0,
    placement_override TEXT REFERENCES skills (id),
    started_at TEXT NOT NULL,
    ended_at TEXT,
    FOREIGN KEY (curriculum_id, curriculum_version) REFERENCES curricula (id, version)
);

CREATE TABLE questions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions (id),
    skill_id TEXT NOT NULL REFERENCES skills (id),
    ordinal INTEGER NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('diagnostic', 'learning')),
    text TEXT NOT NULL,
    scenario_key TEXT NOT NULL,
    target_level INTEGER NOT NULL CHECK (target_level BETWEEN 0 AND 5),
    assistance_level INTEGER NOT NULL DEFAULT 0 CHECK (assistance_level BETWEEN 0 AND 5),
    assistance_text TEXT,
    answer_exposed_at TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'skipped')),
    created_at TEXT NOT NULL,
    UNIQUE (session_id, ordinal)
);

CREATE TABLE attempts (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions (id),
    parent_attempt_id TEXT REFERENCES attempts (id),
    ordinal INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'submitted', 'evaluating', 'evaluated')),
    input_type TEXT NOT NULL CHECK (input_type = 'text'),
    edited_transcript TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT UNIQUE,
    assistance_level INTEGER NOT NULL CHECK (assistance_level BETWEEN 0 AND 5),
    created_at TEXT NOT NULL,
    submitted_at TEXT,
    UNIQUE (question_id, ordinal)
);

CREATE TABLE assessments (
    id TEXT PRIMARY KEY,
    attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts (id),
    model_id TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    feedback_json TEXT NOT NULL,
    proposed_level INTEGER NOT NULL CHECK (proposed_level BETWEEN 0 AND 5),
    created_at TEXT NOT NULL
);
