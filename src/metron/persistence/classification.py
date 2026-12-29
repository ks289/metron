"""Read and publish the rebuildable workout projection."""

from datetime import date, datetime
from uuid import UUID

from metron.domain.classification import VERSION, Evidence
from metron.persistence.schema import Connection

TABLE = "metron.metron.workout_classification"

# Source selection, local effort and evidence changes invalidate published suggestions.
# Earlier workouts are unaffected by races that occurred later.
CURRENT_PROJECTION = f"""
    SELECT p.activity_id,p.selection_no,p.local_rpe,p.payload FROM {TABLE} p
    WHERE p.method=? AND NOT EXISTS (
        SELECT 1 FROM metron.metron.performance_revision r
        WHERE r.saved_at > p.calculated_at AND (
            r.activity_id=p.scope_id OR r.activity_id=p.activity_id
            OR EXISTS (
                SELECT 1 FROM metron.metron.performance_revision prior
                WHERE prior.result_id=r.result_id AND (prior.event_day < p.local_day
                    OR prior.activity_id=p.scope_id OR prior.activity_id=p.activity_id)
            )
        )
    ) AND NOT EXISTS (
        SELECT 1 FROM metron.metron.zone_revision z
        WHERE z.approved_at > p.calculated_at AND z.track='hr' AND z.effective_day<=p.local_day
    ) AND NOT EXISTS (
        SELECT 1 FROM metron.metron.logical_session_revision g
        WHERE g.saved_at > p.calculated_at AND (
            g.session_id=p.scope_id OR EXISTS (
                SELECT 1 FROM json_each(g.members) m
                WHERE json_extract_string(m.value,'$.activity_id')=CAST(p.activity_id AS VARCHAR)
            )
        )
    )
"""


def save(
    db: Connection,
    identifier: UUID,
    selection: int,
    input_key: str,
    local_day: date | None,
    scope: UUID,
    local_rpe: int | None,
    captured: datetime,
    evidence: Evidence,
) -> None:
    db.execute(
        f"""INSERT INTO {TABLE} VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(activity_id) DO UPDATE SET
            selection_no=excluded.selection_no,method=excluded.method,input_key=excluded.input_key,
            local_day=excluded.local_day,scope_id=excluded.scope_id,local_rpe=excluded.local_rpe,
            calculated_at=excluded.calculated_at,payload=excluded.payload
        WHERE workout_classification.calculated_at <= excluded.calculated_at""",
        [
            identifier,
            selection,
            VERSION,
            input_key,
            local_day,
            scope,
            local_rpe,
            captured,
            evidence.model_dump_json(),
        ],
    )
