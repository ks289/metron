CREATE SCHEMA metron;

CREATE TABLE metron.metron.schema_migration (
    version INTEGER PRIMARY KEY CHECK (version > 0),
    application VARCHAR NOT NULL CHECK (application = 'metron'),
    name VARCHAR NOT NULL UNIQUE,
    sql_sha256 VARCHAR NOT NULL CHECK (regexp_full_match(sql_sha256, '[0-9a-f]{64}')),
    applied_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE metron.metron.raw_object (
    object_id UUID PRIMARY KEY,
    provider VARCHAR NOT NULL CHECK (provider = 'garmin'),
    sha256 VARCHAR NOT NULL CHECK (regexp_full_match(sha256, '[0-9a-f]{64}')),
    relative_path VARCHAR NOT NULL UNIQUE,
    byte_count BIGINT NOT NULL CHECK (byte_count > 0),
    format VARCHAR NOT NULL CHECK (format IN ('zip', 'fit', 'json')),
    archived_at TIMESTAMPTZ NOT NULL,
    UNIQUE (provider, sha256)
);

CREATE TABLE metron.metron.ingestion_run (
    run_id UUID PRIMARY KEY,
    provider VARCHAR NOT NULL CHECK (provider = 'garmin'),
    method VARCHAR NOT NULL CHECK (method = 'offline_export'),
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status VARCHAR NOT NULL,
    error_code VARCHAR,
    CHECK ((status = 'running' AND finished_at IS NULL AND error_code IS NULL)
        OR (status = 'succeeded' AND finished_at IS NOT NULL AND error_code IS NULL)
        OR (status = 'failed' AND finished_at IS NOT NULL AND error_code IS NOT NULL))
);

CREATE TABLE metron.metron.source_artifact (
    artifact_id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES ingestion_run(run_id),
    object_id UUID NOT NULL REFERENCES raw_object(object_id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    resource_kind VARCHAR NOT NULL CHECK (resource_kind = 'activity_export'),
    observed_at TIMESTAMPTZ NOT NULL,
    external_activity_id VARCHAR CHECK (regexp_full_match(external_activity_id, '[0-9]+')),
    outcome VARCHAR NOT NULL CHECK (outcome IN ('installed', 'reused')),
    UNIQUE (run_id, ordinal)
);
