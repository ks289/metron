"""Persist one offline recording. Keep source and method revisions separate."""

from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from uuid import UUID, uuid4

from metron.domain.summary import Summary
from metron.ingestion.garmin import fit, mapping
from metron.persistence.archive import ArchiveError, read_verified
from metron.persistence.manifest import Write
from metron.persistence.schema import Connection

DECODER = "garmin-fit-sdk"


@dataclass(frozen=True, slots=True)
class Artifact:
    artifact_id: UUID
    observed_at: datetime
    external_id: str | None
    format: str
    path: str
    digest: str
    size: int

    def member(self, root: Path) -> fit.Member:
        data = read_verified(root, self.path, self.digest, self.size, limit=fit.MAX_BYTES)
        return fit.member(data, self.format)


@dataclass(frozen=True, slots=True)
class Interpretation:
    activity_id: UUID
    revision_id: UUID
    processing_id: UUID
    summary: Summary


def differences(before: Summary, after: Summary) -> dict[str, tuple[object, object]]:
    """Compare unrounded values, treating note ordering as incidental."""
    left, right = before.model_dump(), after.model_dump()
    for values in (left, right):
        values["field_notes"] = sorted(
            values["field_notes"], key=lambda n: (n["field"], n["code"], n["source_field"])
        )
    return {key: (value, right[key]) for key, value in left.items() if value != right[key]}


def artifact(db: Connection, artifact_id: UUID) -> Artifact:
    row = db.execute(
        """SELECT a.artifact_id,a.observed_at,a.external_activity_id,
        o.format,o.relative_path,o.sha256,o.byte_count
        FROM metron.metron.source_artifact a
        JOIN metron.metron.ingestion_run r USING(run_id)
        JOIN metron.metron.raw_object o USING(object_id)
        WHERE a.artifact_id=? AND r.status='succeeded'""",
        [artifact_id],
    ).fetchone()
    if row is None:
        raise mapping.MappingError("unknown_artifact")
    return Artifact(*row)


def summaries(db: Connection, activity_id: UUID) -> list[Interpretation]:
    # Expose all successful interpretations. No implicit "latest" or summing rows.
    cursor = db.execute(
        """SELECT r.revision_id,s.* FROM metron.metron.source_revision r
        JOIN metron.metron.processing_run p USING(revision_id)
        JOIN metron.metron.activity_summary s USING(processing_id)
        WHERE r.activity_id=? AND p.status='succeeded'
        ORDER BY p.processed_at,p.processing_id""",
        [activity_id],
    )
    fields = [col[0] for col in cursor.description[2:]]
    return [
        Interpretation(
            activity_id,
            revision,
            processing,
            Summary.model_validate(dict(zip(fields, values, strict=True))),
        )
        for revision, processing, *values in cursor.fetchall()
    ]


def _record(
    db: Connection,
    source: Artifact,
    decoder_version: str,
    index: int | None,
    *,
    revision: UUID | None = None,
    error: str | None = None,
    method: str | None = None,
) -> UUID:
    processing = uuid4()
    db.execute(
        """INSERT INTO metron.metron.processing_run
        VALUES (?,?,?,?,?,?,?,current_timestamp,?,?)""",
        [
            processing,
            source.artifact_id,
            revision,
            index,
            DECODER,
            decoder_version,
            method or mapping.VERSION,
            "failed" if error else "succeeded",
            error,
        ],
    )
    return processing


def _save(
    db: Connection,
    source: Artifact,
    member: fit.Member,
    decoder_version: str,
    summary: Summary,
    *,
    method: str | None = None,
    new: bool = False,
    target: UUID | None = None,
) -> Interpretation:
    # Serialised lookup and insert handles concurrent attempts after decoding.
    digest = member.digest
    row = db.execute(
        """SELECT activity_id,revision_id FROM metron.metron.source_revision
                      WHERE fit_sha256=?""",
        [digest],
    ).fetchone()
    # Only successful links in this one-account proof establish identity.
    links = db.execute("""SELECT DISTINCT r.activity_id,a.external_activity_id
        FROM metron.metron.processing_run p
        JOIN metron.metron.source_artifact a USING(artifact_id)
        JOIN metron.metron.source_revision r USING(revision_id)
        WHERE p.status='succeeded' AND a.external_activity_id IS NOT NULL""").fetchall()
    if method is not None:
        links.extend(
            db.execute("""SELECT activity_id,external_id FROM metron.metron.source_identity
            WHERE provider='garmin'""").fetchall()
        )
    activity = resolve_identity(row[0] if row else None, source.external_id, links)
    if new and activity is not None:
        raise mapping.MappingError("stale_decision")
    if target is not None:
        if (
            activity is not None
            or source.external_id is not None
            or not db.execute(
                "SELECT 1 FROM metron.metron.activity WHERE activity_id=?", [target]
            ).fetchone()
        ):
            raise mapping.MappingError("identity_conflict")
        activity = target
    initial = activity is None
    if activity is None:
        activity = uuid4()
    if row:
        revision = row[1]
        prior = db.execute(
            """SELECT processing_id FROM metron.metron.processing_run
            WHERE (? OR artifact_id=?) AND revision_id=? AND decoder_name=? AND decoder_version=?
            AND mapping_version=? AND status='succeeded'""",
            [
                method is not None,
                source.artifact_id,
                revision,
                DECODER,
                decoder_version,
                method or mapping.VERSION,
            ],
        ).fetchone()
        if prior:
            for saved in summaries(db, activity):
                if saved.processing_id == prior[0]:
                    if differences(saved.summary, summary):
                        raise mapping.MappingError("replay_drift")
                    return saved
            raise mapping.MappingError("missing_summary")
    else:
        if initial:
            if not new and db.execute("SELECT 1 FROM metron.metron.activity LIMIT 1").fetchone():
                raise mapping.MappingError("identity_review")
            db.execute(
                "INSERT INTO metron.metron.activity VALUES (?,current_timestamp)", [activity]
            )
        revision = uuid4()
        db.execute(
            "INSERT INTO metron.metron.source_revision VALUES (?,?,?,?)",
            [revision, activity, digest, source.observed_at],
        )
    processing = _record(
        db, source, decoder_version, member.index, revision=revision, method=method
    )
    values = summary.model_dump()
    # Only model-declared names enter SQL. Bind every value, including nested notes.
    columns = ", ".join(Summary.model_fields)
    parameters = ", ".join("?" for _ in Summary.model_fields)
    db.execute(
        f"INSERT INTO metron.metron.activity_summary (processing_id,{columns}) "
        f"VALUES (?,{parameters})",
        [processing, *values.values()],
    )
    if initial:
        _select_initial(db, activity, processing)
    return Interpretation(activity, revision, processing, summary)


def process(root: Path, source: Artifact, write: Write) -> Interpretation:
    decoder_version = version(DECODER)
    index = None
    try:
        member = source.member(root)
        index = member.index
        summary = fit.decode(member.data)
        with write() as db:
            return _save(db, source, member, decoder_version, summary)
    except (ArchiveError, mapping.MappingError) as error:
        with write() as db:
            _record(db, source, decoder_version, index, error=str(error))
        raise


def _select_initial(db: Connection, activity: UUID, processing: UUID) -> None:
    db.execute(
        """INSERT INTO metron.metron.activity_selection
        VALUES (?,1,?,current_timestamp,'initial')""",
        [activity, processing],
    )


def resolve_identity(
    by_digest: UUID | None, external_id: str | None, links: list[tuple[UUID, str]]
) -> UUID | None:
    """Reject competing authoritative links even if the FIT digest matches."""
    matches = {aid for aid, external in links if external == external_id}
    if len(matches) > 1 or (by_digest and matches and by_digest not in matches):
        raise mapping.MappingError("identity_conflict")
    activity = by_digest or next(iter(matches), None)
    known = {external for aid, external in links if aid == activity}
    if len(known) > 1 or (by_digest and known and external_id and external_id not in known):
        raise mapping.MappingError("identity_conflict")
    return activity
