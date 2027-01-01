"""Validate migration history and the live DuckDB catalogue before use."""

import hashlib
import json
from dataclasses import dataclass
from importlib.resources import files

import duckdb

from metron.persistence.errors import Reason, StorageError

type Connection = duckdb.DuckDBPyConnection
# One reviewed digest per version of the structured catalogue, independent of row data.
CATALOGUES = (
    "0d8487ce4e325005fa2a7149db4dce7c25a223e26b023031c5e139f1c71a1143",
    "e34a3781a5123d484cf3e9f3eebf98f41cf0f32bb93e1d8f17a0b221f0a70db6",
    "e00d11ff97c60732cd8f3021258e2916bbcf9ea0ee7a32b561cf849c144eea4c",
    "9d4c9184ebbd013e906392ed5346a75e3c51be10c276ece8476a21c555b320e3",
    "088dfca4cb7a7210e14f92a57313469d2e8a4333500ba1e138a02d9163a7d4e3",
    "18a49d426964151501fa100a0e84cafd1e3878275d0b7f3fb57bb10550c4a1d0",
    "d5cfc5a8abd1ea40e12ebccc6181cf76209a54afe5973930533d0fad1faffa91",
    "fff765de75c3209d6ae2458abdf26aac52582a70381b7bc5030f10d9c5730ac8",
    "2688831b3a5ed8747f76ae0ac9757c81f4512d72d1131b5c7ff4df2e5948d049",
    "2542e5e4d525806e06fbd677c650a1fb696139c3684db5d161aad878f3507e12",
    "22b42860b782b16397524396b5ac3874ee62b85ffc0c31e39c3fb7d40014d10d",
    "f4481b138bf50dd404b658b1abadc329220e9ca6210b8e1ac33532d0896e8e25",
    "649a11d61d895b202e570214252665ae79d07c4b7533ab7728d8cc784e517519",
    "f4b13960225715eccdca064fd0accf6c8cf4be9f4e8ea058fb1d0aff41fe6582",
    "5a380f3ce971e5161dd11e051ce8bef65d5842be446e36652e735f2ca4ba54c1",
    "211d904fc75d41d5aca1247ab9533d0cdcf6e46bb6a0eae04072fc6fcafbcd4b",
    "ab0627b4c327c6553a614904df6d4f183deaf35bff09acbd43670b45de1047a7",
    "6322b0d4e67a9fe6666660ed828277865b76470e2111ec44ea2018e19281c10f",
    "00e4b83f5e68c4136abe9ca637d62ef47c36c905dbc74c7c10ee23268c4e1f95",
    "4e6dbeb65656a977d8d625a43850e2a347eb30898dc179cbe1d7ebf4d815a7e4",
    "ee1fe2d96e3df1ce2a3ce88d31df00a9ec8f05e45f8028c2f110b7eabc69973d",
)


@dataclass(frozen=True)
class Migration:
    name: str
    sql: bytes

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql).hexdigest()


def scripts() -> list[Migration]:
    directory = files("metron.persistence").joinpath("migrations")
    paths = sorted(
        (p for p in directory.iterdir() if p.name.endswith(".sql")), key=lambda p: p.name
    )
    if len(paths) != len(CATALOGUES) or any(
        not path.name.startswith(f"{i:04}_") for i, path in enumerate(paths, 1)
    ):
        raise StorageError(Reason.INVALID)
    return [Migration(p.name, p.read_bytes()) for p in paths]


def catalogue(db: Connection) -> list[str]:
    # Exclude engine object IDs, estimates, and constraint ordering, which change on reopen.
    queries = (
        "SELECT schema_name FROM duckdb_schemas() WHERE NOT internal",
        "SELECT schema_name, table_name FROM duckdb_tables() WHERE NOT internal",
        "SELECT schema_name, view_name FROM duckdb_views() WHERE NOT internal",
        "SELECT schema_name, type_name FROM duckdb_types() WHERE NOT internal",
        "SELECT schema_name, function_name FROM duckdb_functions() WHERE NOT internal",
        "SELECT schema_name, index_name FROM duckdb_indexes() WHERE true",
        "SELECT schema_name, sequence_name FROM duckdb_sequences() WHERE true",
        """SELECT schema_name, table_name, column_index, column_name, data_type,
                  is_nullable, column_default, is_generated, generation_expression
           FROM duckdb_columns() WHERE NOT internal""",
        """SELECT schema_name, table_name, constraint_type, expression,
                  constraint_column_names, referenced_table, referenced_column_names
           FROM duckdb_constraints() WHERE true""",
    )
    rows = []
    for kind, query in enumerate(queries):
        for row in db.execute(query + " AND database_name=current_database()").fetchall():
            rows.append(json.dumps((kind, *row)))
    return sorted(rows)


def fingerprint(rows: list[str]) -> str:
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def version(db: Connection, plan: list[Migration]) -> int:
    rows = catalogue(db)
    if not rows:
        return 0
    if json.dumps((1, "metron", "schema_migration")) not in rows:
        raise StorageError(Reason.INVALID)
    try:
        history = db.execute("""SELECT version,application,name,sql_sha256
            FROM metron.metron.schema_migration ORDER BY version""").fetchall()
    except duckdb.Error:
        raise StorageError(Reason.INVALID) from None
    if not history:
        raise StorageError(Reason.INVALID)
    for i, (number, app, name, digest) in enumerate(history, 1):
        if number != i or app != "metron":
            raise StorageError(Reason.INVALID)
        if i <= len(plan) and (name, digest) != (plan[i - 1].name, plan[i - 1].checksum):
            raise StorageError(Reason.INVALID)
    if len(history) > len(plan):
        raise StorageError(Reason.NEWER)
    if fingerprint(rows) != CATALOGUES[len(history) - 1]:
        raise StorageError(Reason.INVALID)
    return len(history)


def validate(db: Connection) -> None:
    plan = scripts()
    current = version(db, plan)
    if current != len(plan):
        raise StorageError(Reason.MIGRATE if current else Reason.UNIDENTIFIED)


def upgrade(db: Connection, *, adopt: bool = False) -> None:
    plan = scripts()
    current = version(db, plan)
    if not current and not adopt:
        raise StorageError(Reason.UNIDENTIFIED)
    if current and adopt:
        raise StorageError(Reason.INVALID)
    if current == len(plan):
        return
    db.begin()
    try:
        for i, step in enumerate(plan[current:], current + 1):
            db.execute(step.sql.decode("utf-8"))
            db.execute(
                """INSERT INTO metron.metron.schema_migration
                VALUES (?, 'metron', ?, ?, current_timestamp)""",
                [i, step.name, step.checksum],
            )
        validate(db)
    except BaseException:
        db.rollback()
        raise
    db.commit()
