ALTER TABLE questions ADD COLUMN review_kind TEXT CHECK (review_kind IN ('practice', 'spaced'));
ALTER TABLE questions ADD COLUMN review_source_id TEXT REFERENCES assessments (id);
ALTER TABLE questions ADD COLUMN transfer_scenario INTEGER NOT NULL DEFAULT 0;
ALTER TABLE questions ADD COLUMN edge_case_scenario INTEGER NOT NULL DEFAULT 0;

CREATE TABLE evidence (
    assessment_id TEXT PRIMARY KEY REFERENCES assessments (id),
    skill_id TEXT NOT NULL REFERENCES skills (id),
    outcome TEXT NOT NULL CHECK (outcome IN ('demonstrated', 'practice', 'clarify')),
    demonstrated_level INTEGER NOT NULL CHECK (demonstrated_level BETWEEN 0 AND 5),
    independent INTEGER NOT NULL CHECK (independent IN (0, 1)),
    fresh_scenario INTEGER NOT NULL CHECK (fresh_scenario IN (0, 1)),
    last_exposure_at TEXT,
    transfer INTEGER NOT NULL CHECK (transfer IN (0, 1)),
    edge_case INTEGER NOT NULL CHECK (edge_case IN (0, 1)),
    teach_back INTEGER NOT NULL CHECK (teach_back IN (0, 1)),
    observations_json TEXT NOT NULL,
    misconception TEXT
);

CREATE INDEX evidence_skill ON evidence (skill_id);
CREATE INDEX question_scenario ON questions (skill_id, scenario_key);

CREATE TABLE assessment_overrides (
    revision INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id TEXT NOT NULL REFERENCES evidence (assessment_id),
    outcome TEXT NOT NULL CHECK (outcome IN ('demonstrated', 'practice', 'clarify')),
    level INTEGER NOT NULL CHECK (level BETWEEN 0 AND 5),
    quote TEXT,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX overrides_assessment ON assessment_overrides (assessment_id, revision);

CREATE TABLE skill_state (
    skill_id TEXT PRIMARY KEY REFERENCES skills (id),
    mastery_level INTEGER CHECK (mastery_level BETWEEN 0 AND 5),
    provisional_level INTEGER CHECK (provisional_level BETWEEN 0 AND 5),
    last_independent_at TEXT,
    next_review_at TEXT,
    review_kind TEXT CHECK (review_kind IN ('practice', 'spaced')),
    review_source_id TEXT REFERENCES assessments (id),
    misconception TEXT
);

CREATE INDEX skill_state_due ON skill_state (next_review_at);
