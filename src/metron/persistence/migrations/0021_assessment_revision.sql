CREATE TABLE metron.metron.assessment_revision (
    assessment_id UUID NOT NULL,
    revision BIGINT NOT NULL CHECK (revision > 0),
    saved_at TIMESTAMPTZ NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (assessment_id, revision)
);
