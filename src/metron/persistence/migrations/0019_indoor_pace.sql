CREATE TABLE metron.metron.indoor_pace_revision (
    activity_id UUID NOT NULL REFERENCES activity(activity_id),
    revision BIGINT NOT NULL CHECK (revision > 0),
    selection_no BIGINT NOT NULL,
    processing_id UUID NOT NULL,
    laps INTEGER[] NOT NULL,
    seconds_per_km DOUBLE[] NOT NULL,
    saved_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (activity_id, revision),
    CHECK (len(laps) = len(seconds_per_km))
);
