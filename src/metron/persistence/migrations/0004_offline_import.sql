CREATE TABLE metron.metron.import_batch (
    batch_id UUID PRIMARY KEY, started_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE metron.metron.import_item (
    item_id UUID PRIMARY KEY, batch_id UUID NOT NULL REFERENCES import_batch(batch_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0), attempt INTEGER NOT NULL CHECK (attempt > 0), previous_id UUID,
    run_id UUID NOT NULL UNIQUE, artifact_id UUID REFERENCES source_artifact(artifact_id),
    processing_id UUID REFERENCES processing_run(processing_id),
    state VARCHAR NOT NULL CHECK (state IN ('queued','failed','resupply','superseded',
        'new_recording','duplicate','identity_review','revision_review','approved')),
    issue VARCHAR, updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE(batch_id, ordinal, attempt)
);
CREATE TABLE metron.metron.identity_decision (
    decision_id UUID PRIMARY KEY, item_id UUID NOT NULL, fit_sha256 VARCHAR NOT NULL,
    decision VARCHAR NOT NULL, activity_id UUID REFERENCES activity(activity_id),
    decided_at TIMESTAMPTZ NOT NULL, evidence VARCHAR NOT NULL CHECK (evidence IN ('athlete','source'))
);
CREATE TABLE metron.metron.source_identity (
    provider VARCHAR NOT NULL, account_id UUID NOT NULL, external_id VARCHAR NOT NULL
        CHECK (regexp_full_match(external_id, '[0-9]+')),
    activity_id UUID NOT NULL REFERENCES activity(activity_id),
    PRIMARY KEY(provider, account_id, external_id)
);
CREATE TABLE metron.metron.detail_coverage (
    processing_id UUID PRIMARY KEY REFERENCES processing_run(processing_id),
    laps INTEGER NOT NULL CHECK (laps >= 0),
    samples INTEGER NOT NULL CHECK (samples >= 0),
    events INTEGER NOT NULL CHECK (events >= 0),
    local_offset_s INTEGER
);
CREATE TABLE metron.metron.activity_lap (
    processing_id UUID REFERENCES processing_run(processing_id), seq INTEGER, source_index INTEGER,
    start_at TIMESTAMPTZ, end_at TIMESTAMPTZ, distance_m DOUBLE, timer_s DOUBLE,
    elapsed_s DOUBLE, avg_hr_bpm INTEGER, max_hr_bpm INTEGER, intensity VARCHAR,
    workout_step_index INTEGER, avg_cadence_steps_min DOUBLE, PRIMARY KEY(processing_id,seq)
);
CREATE TABLE metron.metron.activity_sample (
    processing_id UUID REFERENCES processing_run(processing_id), seq INTEGER,
    recorded_at TIMESTAMPTZ, distance_m DOUBLE, speed_m_s DOUBLE, altitude_m DOUBLE,
    hr_bpm INTEGER, power_w DOUBLE, cadence_steps_min DOUBLE, vertical_oscillation_mm DOUBLE,
    ground_contact_time_ms DOUBLE, step_length_mm DOUBLE, PRIMARY KEY(processing_id,seq)
);
CREATE TABLE metron.metron.timer_event (
    processing_id UUID REFERENCES processing_run(processing_id), seq INTEGER, event_index INTEGER,
    recorded_at TIMESTAMPTZ, event_type VARCHAR, status VARCHAR NOT NULL CHECK (status IN ('start','stop','unknown')),
    PRIMARY KEY(processing_id,seq)
);
CREATE TABLE metron.metron.processing_issue (
    processing_id UUID NOT NULL REFERENCES processing_run(processing_id),
    section VARCHAR, field_name VARCHAR, first_seq INTEGER, last_seq INTEGER,
    code VARCHAR, severity VARCHAR
);
