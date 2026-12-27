"""Bounded, rebuildable reports. Activity and approval history remain authoritative."""

import hashlib
import json
from datetime import date

from metron.persistence.explorer import CURRENT
from metron.persistence.schema import Connection

TABLE = "metron.metron.zone_preview_cache"
ENTRY_LIMIT = 32
FORMAT = "zone-preview-bundle-v1"


def key(
    db: Connection,
    methods: tuple[str, ...],
    as_of: date,
    races,
    approvals,
) -> str:
    selected = db.execute(
        CURRENT
        + """SELECT s.activity_id,s.selection_no,s.processing_id,c.observation_id,a.purpose
            FROM selected s
            LEFT JOIN metron.metron.connect_selection c USING(activity_id,selection_no)
            LEFT JOIN (
                SELECT activity_id,purpose FROM metron.metron.activity_annotation
                QUALIFY row_number() OVER (PARTITION BY activity_id ORDER BY revision DESC)=1
            ) a USING(activity_id)
            ORDER BY s.activity_id"""
    ).fetchall()
    inputs = (
        FORMAT,
        methods,
        as_of,
        selected,
        [(race.result_id, race.revision) for race in races],
        [(zone.track, zone.revision) for zone in approvals if zone is not None],
    )
    return hashlib.sha256(json.dumps(inputs, default=str).encode()).hexdigest()


def load(db: Connection, cache_key: str) -> str | None:
    row = db.execute(f"SELECT payload FROM {TABLE} WHERE cache_key=?", [cache_key]).fetchone()
    return row[0] if row else None


def save(db: Connection, cache_key: str, payload: str) -> None:
    db.execute(
        f"""INSERT INTO {TABLE} VALUES (?,now(),?)
            ON CONFLICT(cache_key) DO UPDATE SET
                calculated_at=excluded.calculated_at,payload=excluded.payload""",
        [cache_key, payload],
    )
    db.execute(
        f"""DELETE FROM {TABLE} WHERE cache_key NOT IN (
            SELECT cache_key FROM {TABLE} ORDER BY calculated_at DESC,cache_key LIMIT ?
        )""",
        [ENTRY_LIMIT],
    )
