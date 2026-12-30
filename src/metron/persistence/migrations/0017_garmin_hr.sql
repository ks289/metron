CREATE TABLE metron.metron.garmin_hr_observation (
    run_id UUID PRIMARY KEY REFERENCES api_attempt(run_id),
    account_id UUID NOT NULL REFERENCES garmin_account(account_id),
    object_id UUID NOT NULL REFERENCES raw_object(object_id),
    revision BIGINT NOT NULL REFERENCES load_hr_profile(revision),
    observed_at TIMESTAMPTZ NOT NULL
);
