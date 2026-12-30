"""Offline reconciliation. Never resolve a path supplied by a manifest row."""

import hashlib
import re
from collections import Counter
from pathlib import Path

from metron.ingestion.garmin.mapping import MappingError
from metron.persistence import activities, schema
from metron.persistence.archive import ArchiveError, object_path, private_object
from metron.persistence.store import (
    DATABASE,
    StorageError,
    check_private,
    open_existing,
    own_directory,
    storage_root,
)


def _inspect(path: Path, expected: dict[str, tuple[str, int]], issues: Counter[str]) -> None:
    try:
        info = private_object(path)
    except ArchiveError:
        issues["unsafe"] += 1
        return
    entry = expected.pop(path.name, None)
    if entry is None:
        issues["unregistered"] += 1
    else:
        relative, size = entry
        if relative != object_path(path.name).as_posix():
            issues["invalid_path"] += 1
        if size != info.st_size:
            issues["size_mismatch"] += 1
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != path.name:
            issues["hash_mismatch"] += 1


def _walk(
    folder: Path, depth: int, expected: dict[str, tuple[str, int]], issues: Counter[str]
) -> None:
    check_private(folder, directory=True)
    for entry in folder.iterdir():
        try:
            if depth == 3:
                if re.fullmatch("[0-9a-f]{64}", entry.name) and entry.name.startswith(folder.name):
                    _inspect(entry, expected, issues)
                else:
                    issues["unsafe"] += 1
            elif re.fullmatch(("garmin", "sha256", "[0-9a-f]{2}")[depth], entry.name):
                _walk(entry, depth + 1, expected, issues)
            else:
                issues["unsafe"] += 1
        except OSError, StorageError:
            issues["unreadable"] += 1


def audit(root: Path, db: schema.Connection) -> Counter[str]:
    issues: Counter[str] = Counter()
    expected = {
        digest: (path, size)
        for digest, path, size in db.execute(
            "SELECT sha256,relative_path,byte_count FROM metron.metron.raw_object"
        ).fetchall()
    }
    for folder in (root / "tmp", root / "raw"):
        try:
            folder.lstat()
        except FileNotFoundError:
            continue
        if folder.name == "tmp":
            check_private(folder, directory=True)
            issues["staging"] = sum(1 for _ in folder.iterdir())
        else:
            _walk(folder, 0, expected, issues)
    issues["missing"] = len(expected)
    orphan_query = """SELECT count(*) FROM metron.metron.raw_object
        ANTI JOIN metron.metron.source_artifact USING(object_id)"""
    if db.execute("SELECT 1 FROM metron.metron.schema_migration WHERE version=17").fetchone():
        orphan_query += " ANTI JOIN metron.metron.garmin_hr_observation USING(object_id)"
        issues["invalid_hr_observation"] = db.execute("""
            SELECT count(*) FROM metron.metron.garmin_hr_observation
            JOIN metron.metron.api_attempt USING(run_id)
            JOIN metron.metron.raw_object USING(object_id)
            WHERE kind <> 'hr_zones' OR result <> 'archived' OR format <> 'json'
        """).fetchall()[0][0]
    issues["orphan_object"] = db.execute(orphan_query).fetchall()[0][0]
    issues["invalid_run"] = db.execute("""SELECT count(*) FROM (
        SELECT r.run_id,r.status FROM metron.metron.ingestion_run r
        LEFT JOIN metron.metron.source_artifact a USING(run_id)
        GROUP BY r.run_id,r.status
        HAVING r.status='running'
          OR (r.status='failed' AND count(a.artifact_id)>0)
          OR (r.status='succeeded' AND (count(a.artifact_id)<>1 OR min(a.ordinal)<>0))
    )""").fetchall()[0][0]
    issues["invalid_processing"] = db.execute("""SELECT count(*)
        FROM metron.metron.processing_run p
        LEFT JOIN metron.metron.activity_summary s USING(processing_id)
        WHERE (p.status='succeeded') <> (s.processing_id IS NOT NULL)""").fetchall()[0][0]
    issues["invalid_coverage"] = db.execute("""SELECT count(*)
        FROM metron.metron.processing_run p LEFT JOIN metron.metron.detail_coverage c
        USING(processing_id) WHERE (p.status='succeeded' AND p.mapping_version='fit-detail-v1')
        <> (c.processing_id IS NOT NULL)""").fetchall()[0][0]
    for table, field in (
        ("activity_lap", "laps"),
        ("activity_sample", "samples"),
        ("timer_event", "events"),
    ):
        issues["invalid_detail"] += db.execute(f"""SELECT count(*)
            FROM metron.metron.detail_coverage c FULL JOIN (
                SELECT processing_id,count(*) AS n,min(seq) AS lo,max(seq) AS hi
                FROM metron.metron.{table} GROUP BY processing_id
            ) d USING(processing_id)
            WHERE c.{field} IS DISTINCT FROM coalesce(n,0) OR lo<>0 OR hi<>n-1""").fetchall()[0][0]
    issues["invalid_item"] = db.execute("""SELECT count(*) FROM metron.metron.import_item i
        LEFT JOIN metron.metron.source_artifact a USING(artifact_id)
        LEFT JOIN metron.metron.detail_coverage c USING(processing_id)
        WHERE (i.artifact_id IS NOT NULL AND i.run_id IS DISTINCT FROM a.run_id)
        OR (i.state IN ('new_recording','duplicate','approved','revision_review')
            AND (c.processing_id IS NULL OR i.artifact_id IS NULL))""").fetchall()[0][0]
    issues["invalid_backfill"] = db.execute("""SELECT count(*)
        FROM metron.metron.backfill_window w
        LEFT JOIN metron.metron.backfill_job j ON j.job_id=w.job_id
        LEFT JOIN metron.metron.backfill_attempt a ON a.window_id=w.window_id
        LEFT JOIN metron.metron.api_batch b ON b.batch_id=a.batch_id
        WHERE j.job_id IS NULL OR w.first_day<j.first_day OR w.last_day>j.last_day
        OR b.first_day IS DISTINCT FROM w.first_day OR b.last_day IS DISTINCT FROM w.last_day
        OR NOT EXISTS (SELECT 1 FROM metron.metron.import_status_event e
            WHERE e.kind='window' AND e.operation_id=w.job_id AND e.subject_id=w.window_id)
        """).fetchall()[0][0]
    issues["invalid_api_artifact"] = db.execute("""SELECT count(*)
        FROM metron.metron.source_artifact a
        JOIN metron.metron.ingestion_run r USING(run_id)
        LEFT JOIN metron.metron.api_attempt t USING(run_id)
        WHERE (r.method='personal_api' AND (a.resource_kind IS DISTINCT FROM t.kind
            OR t.kind='token' OR (t.kind<>'search'
            AND t.locator IS DISTINCT FROM a.external_activity_id)))
            OR (r.method='offline_export' AND a.resource_kind<>'activity_export')
        """).fetchall()[0][0]
    issues["invalid_observation"] = db.execute("""SELECT count(*)
        FROM metron.metron.connect_observation o
        LEFT JOIN metron.metron.api_item i USING(observation_id)
        LEFT JOIN metron.metron.api_member m ON m.artifact_id=o.page_id AND m.position=o.position
        LEFT JOIN metron.metron.source_identity s ON s.activity_id=o.activity_id
            AND s.external_id=i.external_id AND s.provider='garmin'
        LEFT JOIN metron.metron.garmin_account g USING(account_id)
        JOIN metron.metron.source_artifact d ON d.artifact_id=o.detail_id
        JOIN metron.metron.source_artifact a ON a.artifact_id=o.original_id
        JOIN metron.metron.processing_run p ON p.processing_id=o.processing_id
        LEFT JOIN metron.metron.source_revision r ON r.revision_id=p.revision_id
        WHERE r.activity_id IS DISTINCT FROM o.activity_id OR g.account_id IS NULL
            OR i.external_id IS DISTINCT FROM m.external_id OR d.resource_kind<>'detail'
            OR a.resource_kind<>'original' OR d.external_activity_id IS DISTINCT FROM i.external_id
            OR a.external_activity_id IS DISTINCT FROM i.external_id""").fetchall()[0][0]
    issues["invalid_overlay"] = db.execute("""SELECT count(*)
        FROM metron.metron.connect_selection c
        JOIN metron.metron.activity_selection s USING(activity_id,selection_no)
        JOIN metron.metron.connect_observation o USING(observation_id)
        WHERE o.activity_id<>s.activity_id OR o.processing_id<>s.processing_id
        """).fetchall()[0][0]
    links = db.execute("""SELECT DISTINCT artifact_id,member_index,fit_sha256,false
        FROM metron.metron.processing_run JOIN metron.metron.source_revision USING(revision_id)
        WHERE status='succeeded'
        UNION SELECT i.artifact_id,NULL,r.fit_sha256,true FROM metron.metron.import_item i
        JOIN metron.metron.processing_run p USING(processing_id)
        JOIN metron.metron.source_revision r USING(revision_id)
        WHERE i.artifact_id<>p.artifact_id
        UNION SELECT o.original_id,NULL,r.fit_sha256,true
        FROM metron.metron.connect_observation o
        JOIN metron.metron.processing_run p USING(processing_id)
        JOIN metron.metron.source_revision r USING(revision_id)
        WHERE o.original_id<>p.artifact_id""").fetchall()
    for artifact_id, index, digest, shared in links:
        try:
            member = activities.artifact(db, artifact_id).member(root)
            if member.digest != digest or (not shared and member.index != index):
                issues["invalid_member"] += 1
        except ArchiveError, MappingError:
            issues["unverified_member"] += 1
    issues["unselected"] = db.execute("""SELECT count(*) FROM metron.metron.activity
        ANTI JOIN metron.metron.activity_selection USING(activity_id)""").fetchall()[0][0]
    issues["invalid_selection"] = db.execute("""SELECT count(*) FROM (
        SELECT *,row_number() OVER (PARTITION BY activity_id ORDER BY selection_no) AS expected
        FROM metron.metron.activity_selection) d
        LEFT JOIN metron.metron.processing_run p USING(processing_id)
        LEFT JOIN metron.metron.source_revision r USING(revision_id)
        LEFT JOIN metron.metron.activity_summary s USING(processing_id)
        WHERE r.activity_id IS DISTINCT FROM d.activity_id OR p.status<>'succeeded'
        OR s.processing_id IS NULL OR d.selection_no<>d.expected""").fetchall()[0][0]
    annotation_schema = db.execute("""SELECT 1 FROM metron.metron.schema_migration
        WHERE version=9 AND name='0009_activity_annotation.sql'""").fetchone()
    if annotation_schema:
        issues["invalid_annotation_history"] = db.execute("""SELECT count(*) FROM (
            SELECT revision,row_number() OVER (PARTITION BY activity_id ORDER BY revision) seq
            FROM metron.metron.activity_annotation
        ) WHERE revision<>seq""").fetchall()[0][0]
    result_schema = db.execute("""SELECT 1 FROM metron.metron.schema_migration
        WHERE version=10 AND name='0010_performance_result.sql'""").fetchone()
    if result_schema:
        issues["invalid_performance_history"] = db.execute("""SELECT count(*) FROM (
            SELECT result_id FROM metron.metron.performance_result
            ANTI JOIN metron.metron.performance_revision USING(result_id)
            UNION ALL SELECT result_id FROM (
                SELECT result_id,revision,
                       row_number() OVER (PARTITION BY result_id ORDER BY revision) seq
                FROM metron.metron.performance_revision
            ) WHERE revision<>seq
        )""").fetchall()[0][0]
    zone_schema = db.execute("""SELECT 1 FROM metron.metron.schema_migration
        WHERE version=11 AND name='0011_zone_revision.sql'""").fetchone()
    if zone_schema:
        issues["invalid_zone_history"] = db.execute("""SELECT count(*) FROM (
            SELECT revision,supersedes,
                   row_number() OVER (PARTITION BY track ORDER BY revision) AS seq,
                   lag(revision) OVER (PARTITION BY track,effective_day ORDER BY revision) AS prior
            FROM metron.metron.zone_revision
        ) WHERE revision<>seq OR supersedes IS DISTINCT FROM prior""").fetchall()[0][0]
    return +issues


def verify() -> Counter[str]:
    root = storage_root()
    with own_directory(root), open_existing(root / DATABASE, read_only=True) as db:
        schema.validate(db)
        return audit(root, db)
