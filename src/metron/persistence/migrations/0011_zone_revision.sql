CREATE TABLE metron.metron.zone_revision (
    track VARCHAR NOT NULL CHECK (track IN ('pace','hr','marathon')),
    revision BIGINT NOT NULL CHECK (revision > 0),
    effective_day DATE NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL,
    supersedes BIGINT CHECK (supersedes > 0 AND supersedes < revision),
    source VARCHAR NOT NULL CHECK (source IN ('manual','field','lactate','race')),
    evidence VARCHAR CHECK (length(evidence) BETWEEN 1 AND 1000),
    reason VARCHAR NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
    lt1 DOUBLE CHECK (isfinite(lt1) AND lt1 > 0),
    lt2 DOUBLE CHECK (isfinite(lt2) AND lt2 > 0),
    near_lt1 DOUBLE[2] CHECK (
        near_lt1 IS NULL OR (lt1 IS NOT NULL
            AND coalesce(isfinite(near_lt1[1]) AND isfinite(near_lt1[2])
            AND near_lt1[1] > 0 AND near_lt1[1] <= lt1
            AND lt1 <= near_lt1[2] AND near_lt1[1] < near_lt1[2], false))
    ),
    near_lt2 DOUBLE[2] CHECK (
        near_lt2 IS NULL OR (lt2 IS NOT NULL
            AND coalesce(isfinite(near_lt2[1]) AND isfinite(near_lt2[2])
            AND near_lt2[1] > 0 AND near_lt2[1] <= lt2
            AND lt2 <= near_lt2[2] AND near_lt2[1] < near_lt2[2], false))
    ),
    marathon DOUBLE[2] CHECK (
        marathon IS NULL OR coalesce(isfinite(marathon[1]) AND isfinite(marathon[2])
        AND marathon[1] > 0 AND marathon[1] < marathon[2], false)
    ),
    PRIMARY KEY (track, revision),
    CHECK ((track = 'marathon' AND marathon IS NOT NULL AND lt1 IS NULL AND lt2 IS NULL)
        OR (track <> 'marathon' AND marathon IS NULL AND lt1 IS NOT NULL AND lt2 IS NOT NULL
            AND ((track = 'pace' AND lt1 > lt2) OR (track = 'hr' AND lt1 < lt2))))
);
