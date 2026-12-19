CREATE TABLE metron.metron.activity (
    activity_id UUID PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE metron.metron.source_revision (
    revision_id UUID PRIMARY KEY,
    activity_id UUID NOT NULL REFERENCES activity(activity_id),
    fit_sha256 VARCHAR NOT NULL UNIQUE CHECK (regexp_full_match(fit_sha256, '[0-9a-f]{64}')),
    first_observed_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE metron.metron.processing_run (
    processing_id UUID PRIMARY KEY,
    artifact_id UUID NOT NULL REFERENCES source_artifact(artifact_id),
    revision_id UUID REFERENCES source_revision(revision_id),
    member_index INTEGER CHECK (member_index >= 0),
    decoder_name VARCHAR NOT NULL,
    decoder_version VARCHAR NOT NULL,
    mapping_version VARCHAR NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL,
    status VARCHAR NOT NULL,
    error_code VARCHAR,
    CHECK ((status = 'succeeded' AND revision_id IS NOT NULL AND error_code IS NULL)
        OR (status = 'failed' AND error_code IS NOT NULL))
);

CREATE TABLE metron.metron.activity_summary (
    processing_id UUID PRIMARY KEY REFERENCES processing_run(processing_id),
    sport VARCHAR NOT NULL CHECK (sport = 'running'),
    start_at_utc TIMESTAMPTZ NOT NULL,
    subtype VARCHAR,
    indoor BOOLEAN,
    distance_m DOUBLE CHECK (distance_m >= 0 AND isfinite(distance_m)),
    timer_duration_s DOUBLE CHECK (timer_duration_s >= 0 AND isfinite(timer_duration_s)),
    elapsed_duration_s DOUBLE CHECK (elapsed_duration_s >= 0 AND isfinite(elapsed_duration_s)),
    moving_duration_s DOUBLE CHECK (moving_duration_s >= 0 AND isfinite(moving_duration_s)),
    avg_hr_bpm INTEGER CHECK (avg_hr_bpm > 0),
    max_hr_bpm INTEGER CHECK (max_hr_bpm > 0),
    avg_speed_m_s DOUBLE CHECK (avg_speed_m_s >= 0 AND isfinite(avg_speed_m_s)),
    max_speed_m_s DOUBLE CHECK (max_speed_m_s >= 0 AND isfinite(max_speed_m_s)),
    elevation_gain_m DOUBLE CHECK (elevation_gain_m >= 0 AND isfinite(elevation_gain_m)),
    elevation_loss_m DOUBLE CHECK (elevation_loss_m >= 0 AND isfinite(elevation_loss_m)),
    avg_cadence_steps_min DOUBLE CHECK (avg_cadence_steps_min >= 0 AND isfinite(avg_cadence_steps_min)),
    max_cadence_steps_min DOUBLE CHECK (max_cadence_steps_min >= 0 AND isfinite(max_cadence_steps_min)),
    workout_rpe_raw DOUBLE CHECK (workout_rpe_raw >= 0 AND isfinite(workout_rpe_raw)),
    workout_feel_raw DOUBLE CHECK (workout_feel_raw >= 0 AND isfinite(workout_feel_raw)),
    field_notes STRUCT(field VARCHAR, code VARCHAR, source_field VARCHAR)[] NOT NULL
);
