CREATE TABLE metron.metron.load_hr_profile (
    revision BIGINT PRIMARY KEY CHECK (revision > 0),
    effective_day DATE NOT NULL,
    resting_bpm INTEGER NOT NULL CHECK (resting_bpm > 0),
    maximum_bpm INTEGER NOT NULL CHECK (maximum_bpm BETWEEN 1 AND 300),
    coefficients VARCHAR NOT NULL CHECK (coefficients IN ('banister_men','banister_women')),
    resting_source VARCHAR NOT NULL CHECK (length(resting_source) BETWEEN 1 AND 200),
    maximum_source VARCHAR NOT NULL CHECK (length(maximum_source) BETWEEN 1 AND 200),
    saved_at TIMESTAMPTZ NOT NULL,
    CHECK (resting_bpm < maximum_bpm)
);
