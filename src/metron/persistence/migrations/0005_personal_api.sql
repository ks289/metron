-- Rebuild constrained manifest tables and dependent keys inside the migration transaction.
CREATE TEMP TABLE saved_processing_issue AS SELECT * FROM metron.metron.processing_issue;
DROP TABLE metron.metron.processing_issue;
CREATE TEMP TABLE saved_timer_event AS SELECT * FROM metron.metron.timer_event;
DROP TABLE metron.metron.timer_event;
CREATE TEMP TABLE saved_activity_sample AS SELECT * FROM metron.metron.activity_sample;
DROP TABLE metron.metron.activity_sample;
CREATE TEMP TABLE saved_activity_lap AS SELECT * FROM metron.metron.activity_lap;
DROP TABLE metron.metron.activity_lap;
CREATE TEMP TABLE saved_detail_coverage AS SELECT * FROM metron.metron.detail_coverage;
DROP TABLE metron.metron.detail_coverage;
CREATE TEMP TABLE saved_import_item AS SELECT * FROM metron.metron.import_item;
DROP TABLE metron.metron.import_item;
CREATE TEMP TABLE saved_activity_selection AS SELECT * FROM metron.metron.activity_selection;
DROP TABLE metron.metron.activity_selection;
CREATE TEMP TABLE saved_activity_summary AS SELECT * FROM metron.metron.activity_summary;
DROP TABLE metron.metron.activity_summary;
CREATE TEMP TABLE saved_processing_run AS SELECT * FROM metron.metron.processing_run;
DROP TABLE metron.metron.processing_run;
CREATE TEMP TABLE saved_source_artifact AS SELECT * FROM metron.metron.source_artifact;
DROP TABLE metron.metron.source_artifact;
CREATE TEMP TABLE saved_ingestion_run AS SELECT * FROM metron.metron.ingestion_run;
DROP TABLE metron.metron.ingestion_run;

CREATE TABLE metron.metron.ingestion_run (
    run_id UUID PRIMARY KEY,
    provider VARCHAR NOT NULL CHECK (provider = 'garmin'),
    method VARCHAR NOT NULL CHECK (method IN ('offline_export','personal_api')),
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status VARCHAR NOT NULL,
    error_code VARCHAR,
    CHECK ((status = 'running' AND finished_at IS NULL AND error_code IS NULL)
        OR (status = 'succeeded' AND finished_at IS NOT NULL AND error_code IS NULL)
        OR (status = 'failed' AND finished_at IS NOT NULL AND error_code IS NOT NULL))
);
INSERT INTO metron.metron.ingestion_run SELECT * FROM saved_ingestion_run;
DROP TABLE saved_ingestion_run;

CREATE TABLE metron.metron.source_artifact (
    artifact_id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_run(run_id),
    object_id UUID NOT NULL REFERENCES raw_object(object_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    resource_kind VARCHAR NOT NULL CHECK (resource_kind IN ('activity_export','search','detail','original','workouts')),
    observed_at TIMESTAMPTZ NOT NULL,
    external_activity_id VARCHAR CHECK (regexp_full_match(external_activity_id, '[0-9]+')),
    outcome VARCHAR NOT NULL CHECK (outcome IN ('installed', 'reused')),
    UNIQUE (run_id, ordinal)
);
INSERT INTO metron.metron.source_artifact SELECT * FROM saved_source_artifact;
DROP TABLE saved_source_artifact;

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
INSERT INTO metron.metron.processing_run SELECT * FROM saved_processing_run;
DROP TABLE saved_processing_run;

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
INSERT INTO metron.metron.activity_summary SELECT * FROM saved_activity_summary;
DROP TABLE saved_activity_summary;

CREATE TABLE metron.metron.activity_selection (
    activity_id UUID NOT NULL REFERENCES activity(activity_id),
    selection_no BIGINT NOT NULL CHECK (selection_no > 0),
    processing_id UUID NOT NULL REFERENCES processing_run(processing_id),
    selected_at TIMESTAMPTZ NOT NULL,
    reason VARCHAR NOT NULL CHECK (reason IN ('initial','migrated','accepted_change','reverted','connect')),
    PRIMARY KEY (activity_id, selection_no)
);
INSERT INTO metron.metron.activity_selection SELECT * FROM saved_activity_selection;
DROP TABLE saved_activity_selection;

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
INSERT INTO metron.metron.import_item SELECT * FROM saved_import_item;
DROP TABLE saved_import_item;

CREATE TABLE metron.metron.detail_coverage (
    processing_id UUID PRIMARY KEY REFERENCES processing_run(processing_id),
    laps INTEGER NOT NULL CHECK (laps >= 0),
    samples INTEGER NOT NULL CHECK (samples >= 0),
    events INTEGER NOT NULL CHECK (events >= 0),
    local_offset_s INTEGER
);
INSERT INTO metron.metron.detail_coverage SELECT * FROM saved_detail_coverage;
DROP TABLE saved_detail_coverage;

CREATE TABLE metron.metron.activity_lap (
    processing_id UUID REFERENCES processing_run(processing_id), seq INTEGER, source_index INTEGER,
    start_at TIMESTAMPTZ, end_at TIMESTAMPTZ, distance_m DOUBLE, timer_s DOUBLE,
    elapsed_s DOUBLE, avg_hr_bpm INTEGER, max_hr_bpm INTEGER, intensity VARCHAR,
    workout_step_index INTEGER, avg_cadence_steps_min DOUBLE, PRIMARY KEY(processing_id,seq)
);
INSERT INTO metron.metron.activity_lap SELECT * FROM saved_activity_lap;
DROP TABLE saved_activity_lap;

CREATE TABLE metron.metron.activity_sample (
    processing_id UUID REFERENCES processing_run(processing_id), seq INTEGER,
    recorded_at TIMESTAMPTZ, distance_m DOUBLE, speed_m_s DOUBLE, altitude_m DOUBLE,
    hr_bpm INTEGER, power_w DOUBLE, cadence_steps_min DOUBLE, vertical_oscillation_mm DOUBLE,
    ground_contact_time_ms DOUBLE, step_length_mm DOUBLE, PRIMARY KEY(processing_id,seq)
);
INSERT INTO metron.metron.activity_sample SELECT * FROM saved_activity_sample;
DROP TABLE saved_activity_sample;

CREATE TABLE metron.metron.timer_event (
    processing_id UUID REFERENCES processing_run(processing_id), seq INTEGER, event_index INTEGER,
    recorded_at TIMESTAMPTZ, event_type VARCHAR, status VARCHAR NOT NULL CHECK (status IN ('start','stop','unknown')),
    PRIMARY KEY(processing_id,seq)
);
INSERT INTO metron.metron.timer_event SELECT * FROM saved_timer_event;
DROP TABLE saved_timer_event;

CREATE TABLE metron.metron.processing_issue (
    processing_id UUID NOT NULL REFERENCES processing_run(processing_id),
    section VARCHAR, field_name VARCHAR, first_seq INTEGER, last_seq INTEGER,
    code VARCHAR, severity VARCHAR
);
INSERT INTO metron.metron.processing_issue SELECT * FROM saved_processing_issue;
DROP TABLE saved_processing_issue;

CREATE TABLE metron.metron.garmin_account (
    account_id UUID PRIMARY KEY, owner_id VARCHAR NOT NULL UNIQUE,
    confirmed_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE metron.metron.api_batch (
    batch_id UUID PRIMARY KEY, first_day DATE NOT NULL, last_day DATE NOT NULL,
    workout INTEGER NOT NULL, created_at TIMESTAMPTZ NOT NULL,
    CHECK (last_day - first_day BETWEEN 0 AND 6)
);
CREATE TABLE metron.metron.api_attempt (
    run_id UUID PRIMARY KEY, batch_id UUID NOT NULL REFERENCES api_batch(batch_id),
    ordinal INTEGER NOT NULL CHECK (ordinal BETWEEN 1 AND 50),
    kind VARCHAR NOT NULL, locator VARCHAR NOT NULL, previous_id UUID,
    result VARCHAR NOT NULL, started_at TIMESTAMPTZ NOT NULL, retry_at TIMESTAMPTZ,
    UNIQUE(batch_id,ordinal)
);
CREATE TABLE metron.metron.api_member (
    artifact_id UUID REFERENCES source_artifact(artifact_id), position INTEGER,
    external_id VARCHAR NOT NULL, PRIMARY KEY(artifact_id,position)
);
CREATE TABLE metron.metron.api_item (
    item_id UUID PRIMARY KEY, batch_id UUID REFERENCES api_batch(batch_id),
    external_id VARCHAR NOT NULL, state VARCHAR NOT NULL, issue VARCHAR,
    observation_id UUID, UNIQUE(batch_id,external_id)
);
CREATE TABLE metron.metron.connect_observation (
    observation_id UUID PRIMARY KEY, activity_id UUID NOT NULL REFERENCES activity(activity_id),
    processing_id UUID NOT NULL REFERENCES processing_run(processing_id),
    page_id UUID NOT NULL REFERENCES source_artifact(artifact_id), position INTEGER NOT NULL,
    detail_id UUID NOT NULL REFERENCES source_artifact(artifact_id),
    original_id UUID NOT NULL REFERENCES source_artifact(artifact_id),
    workout_id UUID REFERENCES source_artifact(artifact_id),
    uploaded_at VARCHAR, updated_at VARCHAR, mapping_version VARCHAR NOT NULL, evidence VARCHAR NOT NULL, observed_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE metron.metron.connect_selection (
    activity_id UUID, selection_no BIGINT,
    observation_id UUID NOT NULL REFERENCES connect_observation(observation_id),
    PRIMARY KEY(activity_id,selection_no),
    FOREIGN KEY(activity_id,selection_no) REFERENCES activity_selection(activity_id,selection_no)
);
