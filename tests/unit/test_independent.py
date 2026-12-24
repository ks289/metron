import pytest
from garmin_fit_sdk import Encoder

from metron.ingestion.garmin import independent


@pytest.mark.parametrize("fault", ["none", "crc", "multiple"])
def test_independent_fit_contract(fault):
    pytest.importorskip("fitdecode")
    encoder = Encoder()
    for _ in range(2 if fault == "multiple" else 1):
        encoder.write_mesg(dict(mesg_num=18, total_distance=123.45, total_timer_time=1.001))
    encoder.write_mesg(dict(mesg_num=19, total_distance=123.45))
    encoder.write_mesg(dict(mesg_num=21, event="timer", event_type="start"))
    for hr in (0, 125):
        encoder.write_mesg(dict(mesg_num=20, heart_rate=hr))
    payload = bytearray(encoder.close())
    if fault == "crc":
        payload[-1] ^= 1
    if fault != "none":
        with pytest.raises(ValueError, match="invalid_fit" if fault == "crc" else "session_count"):
            independent.decode(bytes(payload))
    else:
        assert independent.decode(bytes(payload)) == independent.Evidence(
            (123.45, 1.001, None), (1, 2, 1), (None, 125), (0,)
        )
