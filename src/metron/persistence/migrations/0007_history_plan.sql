CREATE TABLE metron.metron.history_plan (
    plan_id UUID PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES garmin_account(account_id),
    first_day DATE NOT NULL, last_day DATE NOT NULL, expected_rows INTEGER NOT NULL,
    policy VARCHAR NOT NULL, request_limit INTEGER NOT NULL, created_at TIMESTAMPTZ NOT NULL,
    CHECK (first_day<=last_day AND expected_rows>0 AND request_limit BETWEEN 1 AND 2750)
);
CREATE TABLE metron.metron.history_job (
    plan_id UUID NOT NULL REFERENCES history_plan(plan_id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=1),
    job_id UUID NOT NULL UNIQUE REFERENCES backfill_job(job_id),
    PRIMARY KEY(plan_id,ordinal)
);
CREATE TABLE metron.metron.history_reservation (
    plan_id UUID NOT NULL REFERENCES history_plan(plan_id),
    run_id UUID PRIMARY KEY, slot INTEGER NOT NULL,
    UNIQUE(plan_id,slot)
);
