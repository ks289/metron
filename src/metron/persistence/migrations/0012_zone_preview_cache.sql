CREATE TABLE metron.metron.zone_preview_cache (
    cache_key VARCHAR PRIMARY KEY CHECK (length(cache_key) = 64),
    calculated_at TIMESTAMPTZ NOT NULL,
    payload JSON NOT NULL
);
