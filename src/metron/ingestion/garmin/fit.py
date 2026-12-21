"""Decode one archived FIT session. No paths or raw decoder messages escape."""

import hashlib
import stat
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PureWindowsPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from metron.domain.summary import Summary
from metron.ingestion.garmin.mapping import MappingError, map_session

MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class Member:
    data: bytes = field(repr=False)
    index: int | None

    digest: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "digest", hashlib.sha256(self.data).hexdigest())


def member(payload: bytes, format_name: str) -> Member:
    if format_name == "fit":
        return Member(payload, None)
    if format_name != "zip":
        raise MappingError("unsupported_format")
    try:
        with ZipFile(BytesIO(payload)) as archive:
            entries = archive.infolist()
            if len(entries) > 32:
                raise MappingError("too_many_entries")
            candidates = []
            for index, entry in enumerate(entries):
                name = PureWindowsPath(entry.orig_filename)
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if (
                    name.anchor
                    or ".." in name.parts
                    or "\x00" in entry.orig_filename
                    or entry.flag_bits & 1
                    or entry.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                    or kind not in (0, stat.S_IFREG, stat.S_IFDIR)
                    or entry.file_size > MAX_BYTES
                ):
                    raise MappingError("unsafe_entry")
                if not entry.is_dir():
                    if name.suffix.lower() != ".fit" or kind == stat.S_IFDIR:
                        raise MappingError("unsupported_entry")
                    candidates.append((index, entry))
            if len(candidates) != 1:
                raise MappingError("ambiguous_fit")
            index, entry = candidates[0]
            with archive.open(entry) as stream:
                data = stream.read(MAX_BYTES + 1)
            if len(data) != entry.file_size or len(data) > MAX_BYTES:
                raise MappingError("invalid_size")
            return Member(data, index)
    except MappingError:
        raise
    except Exception:
        raise MappingError("invalid_zip") from None


def messages_from(data: bytes) -> dict:
    from garmin_fit_sdk import Decoder, Stream

    # The integrity check consumes the stream. Reject trailing chained FIT files too.
    if len(data) < 14 or data[0] + int.from_bytes(data[4:8], "little") + 2 != len(data):
        raise MappingError("invalid_fit")
    try:
        payload = bytearray(data)
        if not Decoder(Stream.from_byte_array(payload)).check_integrity():
            raise MappingError("fit_integrity")
        messages, errors = Decoder(Stream.from_byte_array(payload)).read(enable_crc_check=True)
    except MappingError:
        raise
    except Exception:
        raise MappingError("decode_failed") from None
    if errors:
        raise MappingError("decode_failed")
    sessions = messages.get("session_mesgs", [])
    if len(sessions) != 1:
        raise MappingError("session_count")
    return dict(messages)


def decode(data: bytes) -> Summary:
    return map_session(messages_from(data)["session_mesgs"][0])
