CREATE TABLE recordings (
    id TEXT PRIMARY KEY,
    attempt_id TEXT REFERENCES attempts (id),
    exercise TEXT,
    prompt TEXT,
    mime TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('recorded', 'transcribing', 'transcript_ready', 'failed', 'cancelled')),
    raw_transcript TEXT,
    edited_transcript TEXT,
    audio_metrics TEXT,
    transcript_source TEXT,
    error TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    comfort_before INTEGER CHECK (comfort_before BETWEEN 1 AND 5),
    comfort_after INTEGER CHECK (comfort_after BETWEEN 1 AND 5),
    created_at TEXT NOT NULL,
    CHECK ((attempt_id IS NULL) = (exercise IS NOT NULL))
);

CREATE INDEX recordings_attempt ON recordings (attempt_id, created_at);

ALTER TABLE attempts ADD COLUMN recording_id TEXT REFERENCES recordings (id) ON DELETE SET NULL;
