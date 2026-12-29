"""Fingerprint the source revisions used by the historical trend report."""

import hashlib
from datetime import date

from metron.persistence.schema import Connection


def key(db: Connection, today: date, methods: tuple[str, ...]) -> str:
    # Selections, annotations, session edits and profiles are append-only.
    # Import events also track state edits and coverage publication.
    revisions = db.execute("""
        SELECT
            (SELECT count(*) FROM metron.metron.activity_selection),
            (SELECT count(*) FROM metron.metron.connect_selection),
            (SELECT count(*) FROM metron.metron.source_identity),
            (SELECT count(*) FROM metron.metron.activity_annotation),
            (SELECT count(*) FROM metron.metron.logical_session_revision),
            (SELECT count(*) FROM metron.metron.load_hr_profile),
            (SELECT max(event_no) FROM metron.metron.import_status_event)
    """).fetchone()
    return hashlib.sha256(repr((today, methods, revisions)).encode()).hexdigest()
