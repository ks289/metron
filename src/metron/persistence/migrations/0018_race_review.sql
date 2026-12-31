ALTER TABLE metron.metron.performance_revision ADD COLUMN effort VARCHAR;
ALTER TABLE metron.metron.performance_revision ADD COLUMN execution INTEGER;
ALTER TABLE metron.metron.performance_revision ADD COLUMN relevance VARCHAR;
ALTER TABLE metron.metron.performance_revision ADD COLUMN tags VARCHAR[];

CREATE TABLE metron.metron.race_discovery (
    activity_id UUID PRIMARY KEY REFERENCES activity(activity_id),
    dismissed BOOLEAN NOT NULL
);
