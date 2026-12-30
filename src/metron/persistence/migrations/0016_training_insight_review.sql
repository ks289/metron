CREATE TABLE metron.metron.training_insight_review (
    review_key VARCHAR NOT NULL,
    revision BIGINT NOT NULL CHECK (revision > 0),
    choice VARCHAR NOT NULL,
    note VARCHAR,
    saved_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (review_key, revision)
);
