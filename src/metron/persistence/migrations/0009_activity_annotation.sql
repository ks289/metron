CREATE TABLE metron.metron.activity_annotation (
    activity_id UUID NOT NULL REFERENCES activity(activity_id),
    revision BIGINT NOT NULL CHECK (revision > 0),
    note VARCHAR CHECK (length(note) BETWEEN 1 AND 4000),
    purpose VARCHAR CHECK (length(purpose) BETWEEN 1 AND 120),
    rpe INTEGER CHECK (rpe BETWEEN 1 AND 10),
    saved_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (activity_id, revision)
);
