CREATE TABLE metron.metron.logical_session_revision (
    session_id UUID NOT NULL REFERENCES activity(activity_id),
    revision BIGINT NOT NULL CHECK (revision > 0),
    members JSON NOT NULL,
    saved_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (session_id, revision)
);
