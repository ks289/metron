from contextlib import closing
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest

from metron.ingestion.garmin import fit, mapping
from metron.persistence import activities, schema
from metron.persistence.database import Database
from metron.persistence.manifest import Export
from metron.persistence.selection import SelectionError
from metron.persistence.store import initialise, migrate
from metron.persistence.verify import verify

sdk = pytest.importorskip("garmin_fit_sdk")


def sample(db: Database, distance: int = 5000, name: str = "a.fit", external: str | None = "007"):
    encoder = sdk.Encoder()
    encoder.write_mesg(
        dict(mesg_num=18, sport="running", start_time=1000000000, total_distance=distance)
    )
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(name, encoder.close())
    stream.seek(0)
    return db.ingest(Export(uuid4(), "zip", external), stream).artifact_id


def test_revision_approval_and_reversal(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as db:
        source = sample(db)
        x = db.process_summary(source)
        aid = x.activity_id
        with db.write() as sql:
            sql.execute(
                "CREATE TABLE correction(id UUID DEFAULT uuid(),activity_id UUID,note VARCHAR)"
            )
            sql.execute("INSERT INTO correction(activity_id,note) VALUES (?,'owned')", [aid])
            original = sql.execute("SELECT * FROM correction").fetchall()
        assert db.process_summary(source) == x
        db.process_summary(sample(db, name="b.fit"))
        assert not db.review_summary(aid).pending
        changed = sample(db, 5040)
        y = db.process_summary(changed)
        assert y.activity_id == aid and y.revision_id != x.revision_id
        state = db.review_summary(aid)
        assert state.current == x and state.pending == (y.processing_id,)
        assert db.compare_summaries(aid, x.processing_id, y.processing_id) == {
            "distance_m": (5000, 5040)
        }
        approved = db.approve_summary(aid, y.processing_id, expected=1)
        assert approved.current == y and approved.number == 2
        assert db.approve_summary(aid, y.processing_id, expected=1) == approved
        with pytest.raises(SelectionError, match="stale"):
            db.approve_summary(aid, x.processing_id, expected=1)
        with pytest.raises(SelectionError, match="invalid_candidate"):
            db.approve_summary(aid, uuid4(), expected=2)
        with pytest.raises(SelectionError):
            db.compare_summaries(aid, x.processing_id, uuid4())
        assert db.process_summary(source) == x and db.review_summary(aid) == approved
        monkeypatch.setattr(mapping, "VERSION", "fixture-v2")
        newer = db.process_summary(changed)
        assert newer.revision_id == y.revision_id and db.review_summary(aid).pending == (
            newer.processing_id,
        )
        assert db.approve_summary(aid, x.processing_id, expected=2).current == x
        assert len(db.summaries(aid)) == 4
        with db.write() as sql:
            assert sql.execute("SELECT * FROM correction").fetchall() == original
            sql.execute("DROP TABLE correction")
            assert sql.execute(
                "SELECT reason FROM metron.metron.activity_selection ORDER BY selection_no"
            ).fetchall() == [("initial",), ("accepted_change",), ("reverted",)]
    with closing(Database.start()) as db:
        assert db.review_summary(aid).current == x
    assert not verify()


def test_replay_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    initialise()
    with closing(Database.start()) as db:
        artifact = sample(db, external=None)
        x = db.process_summary(artifact)
        db.process_summary(sample(db))
        with pytest.raises(mapping.MappingError, match="identity_review"):
            db.process_summary(sample(db, 5040, external="7"))
        summary = x.summary

        def changed(_):
            return summary.model_copy(update={"distance_m": None})

        monkeypatch.setattr(fit, "decode", changed)
        with pytest.raises(mapping.MappingError, match="replay_drift"):
            db.process_summary(artifact)
        assert db.review_summary(x.activity_id).current == x
        assert not activities.differences(
            summary, summary.model_copy(update={"field_notes": summary.field_notes[::-1]})
        )


@pytest.mark.parametrize("count", [0, 1, 2], ids=["empty", "unique", "ambiguous"])
def test_upgrade(monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    plan = schema.scripts()
    with monkeypatch.context() as patch:
        patch.setattr(schema, "scripts", lambda: plan[:2])
        patch.setattr(activities, "_select_initial", lambda *_: None)
        initialise()
        with closing(Database.start()) as db:
            items = [db.process_summary(sample(db, name=f"{i}.fit")) for i in range(count)]
    migrate()
    if count:
        with closing(Database.start()) as db:
            item = items[0]
            state = db.review_summary(item.activity_id)
            assert state.current == (item if count == 1 else None)
            if count == 2:
                db.approve_summary(item.activity_id, item.processing_id, expected=0)
            with db.write() as sql:
                sql.execute("UPDATE metron.metron.activity_selection SET selection_no=3")
            with pytest.raises(SelectionError, match="invalid_selection"):
                db.review_summary(item.activity_id)
        assert verify() == {"invalid_selection": 1}
    else:
        assert not verify()


@pytest.mark.parametrize("case", ["competing_ids", "competing_activities", "id_vs_digest"])
def test_ambiguous_identity(case: str) -> None:
    a, b = uuid4(), uuid4()
    links = [(a, "7"), (a, "8") if case == "competing_ids" else (b, "7")]
    if case == "id_vs_digest":
        links = [(b, "7")]
    with pytest.raises(mapping.MappingError, match="identity_conflict"):
        activities.resolve_identity(a, "7", links)


@pytest.mark.parametrize("committed", [True, False], ids=["lost_ack", "rollback"])
def test_approval_retry(committed: bool) -> None:
    from metron.persistence import selection

    initialise()
    with closing(Database.start()) as db:
        x = db.process_summary(sample(db))
        y = db.process_summary(sample(db, 5040))
        with pytest.raises(InterruptedError):
            with db.write() as sql:
                selection.approve(sql, x.activity_id, y.processing_id, 1)
                if not committed:
                    raise InterruptedError
            raise InterruptedError
    with closing(Database.start()) as db:
        assert db.review_summary(x.activity_id).current == (y if committed else x)
        assert db.approve_summary(x.activity_id, y.processing_id, expected=1).number == 2
