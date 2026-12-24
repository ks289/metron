"""Independent FIT checks. Workers receive verified bytes, never database handles."""

from dataclasses import dataclass
from io import BytesIO

FIELDS = ("total_distance", "total_timer_time", "total_elapsed_time")


@dataclass(frozen=True)
class Evidence:
    values: tuple[float | None, ...]
    counts: tuple[int, int, int]
    heart_rates: tuple[int | None, ...]
    invalid: tuple[int, ...]


def decode(data: bytes) -> Evidence:
    import fitdecode

    try:
        return _read(data, fitdecode)
    except fitdecode.FitError:
        raise ValueError("invalid_fit") from None


def _read(data, fitdecode):
    sessions = []
    laps = events = 0
    rates = []
    invalid = []
    with fitdecode.FitReader(BytesIO(data), check_crc=fitdecode.CrcCheck.RAISE) as reader:
        for msg in reader:
            if not isinstance(msg, fitdecode.FitDataMessage):
                continue
            if msg.name == "session":
                sessions.append(tuple(msg.get_value(field, fallback=None) for field in FIELDS))
            elif msg.name == "lap":
                laps += 1
            elif msg.name == "event" and msg.get_value("event", fallback=None) == "timer":
                events += 1
            elif msg.name == "record":
                value = msg.get_value("heart_rate", fallback=None)
                if value == 0:
                    invalid.append(len(rates))
                    value = None
                rates.append(value)
    if len(sessions) != 1:
        raise ValueError("session_count")
    return Evidence(sessions[0], (laps, len(rates), events), tuple(rates), tuple(invalid))
