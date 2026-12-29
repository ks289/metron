CREATE TABLE metron.metron.workout_classification (
    activity_id UUID PRIMARY KEY REFERENCES activity(activity_id),
    selection_no BIGINT NOT NULL CHECK (selection_no > 0),
    method VARCHAR NOT NULL,
    input_key VARCHAR NOT NULL,
    local_day DATE,
    scope_id UUID NOT NULL,
    local_rpe INTEGER,
    calculated_at TIMESTAMPTZ NOT NULL,
    payload JSON NOT NULL
);
