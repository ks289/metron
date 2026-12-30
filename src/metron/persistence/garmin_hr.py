"""Optional fixed-reference reanalysis after successful Garmin activity sync."""

from io import BytesIO
from typing import cast

from metron.domain.load import COEFFICIENTS, Coefficients, ProfileFields
from metron.ingestion.garmin import connect, hr_profile
from metron.ingestion.garmin.personal import PilotError
from metron.persistence import explorer, garmin, history, load, manifest, sync
from metron.persistence.database import Database
from metron.persistence.full_history import Inclusive
from metron.persistence.requests import Resources


def refresh(owner: Database, initial_choice: str | None) -> str | None:
    with owner.read() as db:
        versions = load.history(db)
        previous = versions[-1] if versions else None
        if previous:
            # A manual revision takes control even if the athlete copied the source text.
            if not previous.garmin_reference:
                return "Manual HR profile retained."
            choice = previous.coefficients
        elif initial_choice is None:
            return None
        elif initial_choice in COEFFICIENTS:
            choice = cast(Coefficients, initial_choice)
        else:
            raise PilotError("invalid_coefficient_choice")

        account = sync.baseline(db)[3]
        account_id = db.execute(
            "SELECT account_id FROM metron.metron.garmin_account WHERE owner_id=?", [account]
        ).fetchall()[0][0]
        recordings = list(explorer.read_recordings(db, owner))
        dates = [r.local_date for r in recordings if r.local_date]
        latest = max(
            (
                r.local_date
                for r in recordings
                if r.local_date and r.date_source == "selected_listing"
            ),
            default=None,
        )
        if latest is None:
            raise PilotError("no_account_probe_date")

    # Zones have no owner ID. Verify the same bearer using a known activity day.
    window = Inclusive(str(latest), str(latest))
    batch = garmin.start(owner, window)
    source = Resources(owner, batch, window, offline=False)
    _, data = source.fetch("search", "1:0")
    entries = connect.decode(data, list)
    if not entries or any(
        not isinstance(row, dict) or connect.identifier(row.get("ownerId")) != account
        for row in entries
    ):
        raise PilotError("owner_conflict")
    run, payload = source.fetch_hr_settings()
    try:
        resting, maximum = hr_profile.configured_pair(payload)
        fields = ProfileFields(
            effective_day=previous.effective_day if previous else min(dates),
            resting_bpm=resting.bpm,
            maximum_bpm=maximum.bpm,
            resting_source=resting.source,
            maximum_source=maximum.source,
            coefficients=choice,
        )
        receipt = owner.archive(BytesIO(payload))
        with owner.write() as db:
            saved = load.save(db, fields, previous.revision if previous else 0)
            object_id = manifest.register_object(db, receipt, "json")
            db.execute(
                "UPDATE metron.metron.api_attempt SET result='archived' WHERE run_id=?", [run]
            )
            history.event(db, batch, "request", "archived", run)
            db.execute(
                "INSERT INTO metron.metron.garmin_hr_observation VALUES (?,?,?,?,now())",
                [run, account_id, object_id, saved.revision],
            )
    except PilotError as error:
        source.reject_hr_settings(run, str(error))
        raise
    return f"Garmin fixed HR reference v{saved.revision} confirmed."
