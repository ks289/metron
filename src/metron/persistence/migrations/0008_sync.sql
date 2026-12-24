CREATE TABLE metron.metron.sync_run (
    sync_id UUID PRIMARY KEY, plan_id UUID NOT NULL REFERENCES history_plan(plan_id),
    mode VARCHAR NOT NULL CHECK(mode IN ('routine','refresh','retry')),
    first_day DATE NOT NULL, last_day DATE NOT NULL, baseline DATE NOT NULL,
    planned_day DATE NOT NULL, planning_zone VARCHAR NOT NULL,
    request_limit INTEGER NOT NULL CHECK(request_limit>0), created_at TIMESTAMPTZ NOT NULL,
    CHECK(first_day<=last_day AND last_day<=planned_day)
);
CREATE TABLE metron.metron.sync_job (
    sync_id UUID REFERENCES sync_run(sync_id), ordinal INTEGER,
    job_id UUID NOT NULL UNIQUE REFERENCES backfill_job(job_id),
    PRIMARY KEY(sync_id,ordinal)
);
CREATE TABLE metron.metron.sync_coverage (
    batch_id UUID PRIMARY KEY REFERENCES api_batch(batch_id), checked_at TIMESTAMPTZ NOT NULL,
    listed INTEGER NOT NULL CHECK(listed BETWEEN 0 AND 10)
);
CREATE TABLE metron.metron.sync_member (
    sync_id UUID REFERENCES sync_run(sync_id), external_id VARCHAR,
    batch_id UUID NOT NULL REFERENCES sync_coverage(batch_id),
    local_day DATE NOT NULL, listed BOOLEAN NOT NULL, candidate_id UUID,
    PRIMARY KEY(sync_id,external_id)
);
