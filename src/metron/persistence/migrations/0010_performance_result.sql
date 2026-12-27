CREATE TABLE metron.metron.performance_result (
    result_id UUID PRIMARY KEY
);
CREATE TABLE metron.metron.performance_revision (
    result_id UUID NOT NULL REFERENCES performance_result(result_id),
    revision BIGINT NOT NULL CHECK (revision>0),
    saved_at TIMESTAMPTZ NOT NULL,
    event_day DATE NOT NULL,
    event_name VARCHAR NOT NULL CHECK (length(event_name) BETWEEN 1 AND 160),
    kind VARCHAR NOT NULL CHECK (kind IN ('race','trial')),
    distance_mm BIGINT NOT NULL CHECK (distance_mm BETWEEN 1 AND 1000000000),
    finish_ms BIGINT NOT NULL CHECK (finish_ms BETWEEN 1 AND 604800000),
    timing VARCHAR NOT NULL CHECK (timing IN ('chip','gun','self_timed','unknown')),
    other_official_ms BIGINT CHECK (
        other_official_ms IS NULL OR (
            timing IN ('chip','gun') AND other_official_ms BETWEEN 1 AND 604800000
        )
    ),
    activity_id UUID REFERENCES activity(activity_id),
    reference VARCHAR CHECK (length(reference) BETWEEN 1 AND 500),
    conditions VARCHAR CHECK (length(conditions) BETWEEN 1 AND 2000),
    notes VARCHAR CHECK (length(notes) BETWEEN 1 AND 4000),
    PRIMARY KEY (result_id,revision)
);
