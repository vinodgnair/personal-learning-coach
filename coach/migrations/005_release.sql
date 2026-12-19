ALTER TABLE attempts ADD COLUMN evaluation_token TEXT;
ALTER TABLE attempts ADD COLUMN manual_note TEXT NOT NULL DEFAULT '';
