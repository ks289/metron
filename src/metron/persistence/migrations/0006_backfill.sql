CREATE TABLE metron.metron.backfill_job (
    job_id UUID PRIMARY KEY, first_day DATE NOT NULL, last_day DATE NOT NULL,
    created_at TIMESTAMPTZ NOT NULL, policy VARCHAR NOT NULL, account_id UUID,
    CHECK (last_day - first_day BETWEEN 0 AND 27)
);
CREATE TABLE metron.metron.backfill_window (
    window_id UUID PRIMARY KEY, job_id UUID NOT NULL, parent_id UUID,
    first_day DATE NOT NULL, last_day DATE NOT NULL,
    CHECK (last_day - first_day BETWEEN 0 AND 6),
    UNIQUE (job_id,first_day,last_day)
);
CREATE TABLE metron.metron.backfill_attempt (
    window_id UUID NOT NULL REFERENCES backfill_window(window_id),
    batch_id UUID PRIMARY KEY REFERENCES api_batch(batch_id),
    generation INTEGER NOT NULL, purpose VARCHAR NOT NULL,
    UNIQUE (window_id,generation)
);
CREATE SEQUENCE metron.metron.event_sequence;
CREATE TABLE metron.metron.import_status_event (
    event_no BIGINT PRIMARY KEY DEFAULT nextval('metron.metron.event_sequence'),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    operation_id UUID NOT NULL, subject_id UUID NOT NULL, kind VARCHAR NOT NULL,
    state VARCHAR NOT NULL, reason VARCHAR
);
-- A migration snapshot is evidence of current state only.
INSERT INTO metron.metron.import_status_event(operation_id,subject_id,kind,state,reason)
SELECT batch_id,item_id,'offline_item',state,'migration_baseline' FROM metron.metron.import_item
UNION ALL SELECT batch_id,item_id,'api_item',state,'migration_baseline' FROM metron.metron.api_item
UNION ALL SELECT batch_id,run_id,'request',result,'migration_baseline' FROM metron.metron.api_attempt;
