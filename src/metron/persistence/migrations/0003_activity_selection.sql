CREATE TABLE metron.metron.activity_selection (
    activity_id UUID NOT NULL REFERENCES activity(activity_id),
    selection_no BIGINT NOT NULL CHECK (selection_no > 0),
    processing_id UUID NOT NULL REFERENCES processing_run(processing_id),
    selected_at TIMESTAMPTZ NOT NULL,
    reason VARCHAR NOT NULL CHECK (reason IN ('initial','migrated','accepted_change','reverted')),
    PRIMARY KEY (activity_id, selection_no)
);

-- Only seed an unambiguous history. Never choose by processing time.
INSERT INTO metron.metron.activity_selection
SELECT r.activity_id, 1, p.processing_id, current_timestamp, 'migrated'
FROM metron.metron.source_revision r
JOIN metron.metron.processing_run p USING (revision_id)
LEFT JOIN metron.metron.activity_summary s USING (processing_id)
WHERE p.status = 'succeeded'
QUALIFY count(*) OVER (PARTITION BY r.activity_id) = 1 AND s.processing_id IS NOT NULL;
