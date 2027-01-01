CREATE TABLE metron.metron.baseline_snapshot (
    snapshot_id UUID PRIMARY KEY,
    saved_at TIMESTAMPTZ NOT NULL,
    saved_day DATE NOT NULL,
    timezone VARCHAR NOT NULL,
    event_day DATE NOT NULL CHECK (event_day > saved_day),
    distance_mm BIGINT NOT NULL CHECK (distance_mm > 0),
    goal_ms BIGINT CHECK (goal_ms BETWEEN 1 AND 604800000),
    method VARCHAR NOT NULL,
    baselines JSON NOT NULL
);
CREATE TABLE metron.metron.baseline_comparison (
    snapshot_id UUID NOT NULL REFERENCES baseline_snapshot(snapshot_id),
    revision BIGINT NOT NULL CHECK (revision > 0),
    compared_at TIMESTAMPTZ NOT NULL,
    result_id UUID NOT NULL,
    result_revision BIGINT NOT NULL,
    FOREIGN KEY (result_id, result_revision) REFERENCES performance_revision(result_id, revision),
    PRIMARY KEY (snapshot_id, revision)
);
