from io import BytesIO

import duckdb
import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from metron.config import data_dir


class Sample(BaseModel):
    distance_m: float | None


def test_asgi_stack() -> None:
    app = FastAPI()

    @app.post("/echo")
    def echo(sample: Sample) -> Sample:
        return sample

    with TestClient(app) as client:
        assert client.post("/echo", json={"distance_m": None}).json() == {"distance_m": None}
        assert client.post("/echo", json={"distance_m": "invalid"}).status_code == 422


def test_database_round_trip() -> None:
    directory = data_dir()
    directory.mkdir()
    path = directory / "test.duckdb"
    samples = pl.DataFrame({"km": [1.25, None]}).select((pl.col("km") * 1000).alias("m"))
    with duckdb.connect(str(path)) as db:
        db.execute("CREATE TABLE samples (distance_m DOUBLE)")
        db.executemany("INSERT INTO samples VALUES (?)", samples.rows())
    with duckdb.connect(str(path), read_only=True) as db:
        assert db.execute("SELECT * FROM samples ORDER BY 1 NULLS LAST").fetchall() == [
            (1250.0,),
            (None,),
        ]


def test_fit_candidates() -> None:
    sdk = pytest.importorskip("garmin_fit_sdk")
    fitdecode = pytest.importorskip("fitdecode")
    encoder = sdk.Encoder()
    encoder.write_mesg({"mesg_num": 20, "heart_rate": 143})
    payload = bytearray(encoder.close())
    messages, errors = sdk.Decoder(sdk.Stream.from_byte_array(payload)).read()
    assert not errors
    assert messages["record_mesgs"][0]["heart_rate"] == 143
    with fitdecode.FitReader(BytesIO(payload)) as reader:
        assert [
            frame.get_value("heart_rate")
            for frame in reader
            if isinstance(frame, fitdecode.FitDataMessage)
        ] == [143]
