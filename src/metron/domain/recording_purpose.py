"""Versioned recording-purpose suggestions from explicit source evidence."""

import re
from dataclasses import dataclass
from datetime import date, datetime

VERSION = "recording-purpose-v2"
REPEATS = re.compile(r"\b(?:[2-9]|[1-9]\d)\s*[x×]\s*\d+(?:[.,]\d+)?\s*(?:km|mi|min|m|k|s)\b", re.I)
CHOICES = (
    "Easy",
    "Steady",
    "Recovery",
    "Long run",
    "Easy long run",
    "Intervals",
    "Tempo",
    "Progression",
    "Race",
    "Time trial",
    "Warm-up",
    "Cool-down",
    "Other",
)
TITLE_CUES = {
    "Easy": r"easy(?: run)?|aerobic run",
    "Recovery": r"recovery run|recovery jog",
    "Long run": r"long run",
    "Intervals": r"intervals?|reps|fartlek|hill repeats",
    "Tempo": r"tempo|threshold run",
    "Progression": r"progression(?: run)?",
    "Race": r"race(?: day)?",
    "Time trial": r"time trial",
    "Warm-up": r"warm[ -]?up",
    "Cool-down": r"cool[ -]?down",
}


@dataclass(frozen=True)
class Purpose:
    suggested: str | None
    override: str | None
    effective: str | None
    reason: str
    method: str = VERSION


def propose(title: str | None, work_steps: int, rest_steps: int, override: str | None):
    matches = {
        purpose
        for purpose, cue in TITLE_CUES.items()
        if title and re.search(rf"\b(?:{cue})\b", title, flags=re.IGNORECASE)
    }
    if len(matches) == 1:
        suggested, reason = next(iter(matches)), "garmin_title"
    elif matches:
        suggested, reason = None, "ambiguous_title"
    elif title and REPEATS.search(title):
        suggested, reason = "Intervals", "title_repeat_notation"
    elif work_steps >= 2 and rest_steps >= 2:
        suggested, reason = "Intervals", "fit_work_and_recovery"
    else:
        suggested, reason = None, "insufficient_evidence"
    return Purpose(suggested, override, override or suggested, reason)


def name(
    distance_m: float | None, purpose: Purpose, local_day: date | None, start: datetime
) -> str:
    if distance_m is None:
        distance = "Distance unavailable"
    else:
        kilometres = f"{distance_m / 1000:.2f}".rstrip("0").rstrip(".")
        distance = f"{kilometres}km"
    day = local_day or start.date()
    date_label = day.strftime("%d/%m/%Y") + (" UTC" if local_day is None else "")
    return f"{distance} - {purpose.effective or 'Unspecified'} - {date_label}"
