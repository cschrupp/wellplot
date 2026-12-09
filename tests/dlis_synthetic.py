"""Deterministic RP66 v1 writer for synthetic DLIS test fixtures.

One logical file with several frames whose channels may repeat a mnemonic under
distinct copy numbers. The committed multifile fixture was produced by
dliswriter, which is not a dependency. This builder emits only what the locked
dlisio reader needs (file header, origin, CHANNEL and FRAME sets, one frame row
per IFLR) and gives identical bytes for identical inputs.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence

_FSINGL, _UVARI, _IDENT, _OBNAME, _ASCII, _USHORT = 2, 18, 19, 23, 20, 15
Column = tuple[
    str, int, int, Sequence[object]
]  # channel, copy number, dimension, one value (or row) per frame row
Frame = tuple[
    str, int, Sequence[Column]
]  # frame name, copy number, columns (the first one is the depth index)


def _uvari(value: int) -> bytes:
    """Encode an unsigned variable-length integer (one or two octets here)."""
    return bytes([value]) if value < 128 else struct.pack(">H", value | 0x8000)


def _ident(text: str) -> bytes:
    """Encode an IDENT (and, with the same layout, an ASCII value)."""
    data = text.encode("ascii")
    return _uvari(len(data)) + data


def _obname(origin: int, copy: int, name: str) -> bytes:
    """Encode an object name: origin, copy number, identifier."""
    return _uvari(origin) + bytes([copy]) + _ident(name)


def _segment(body: bytes, *, explicit: bool, kind: int) -> bytes:
    """Wrap a record body into one logical record segment (even length, padded when needed)."""
    padded = len(body) % 2 == 1
    if padded:
        body += b"\x01"
    attributes = (0x80 if explicit else 0) | (0x01 if padded else 0)
    length = 4 + len(body)
    if length < 16 or length % 2:
        raise ValueError("A logical record segment needs an even length of at least 16 octets.")
    return struct.pack(">HBB", length, attributes, kind) + body


def _set(
    kind: int,
    set_type: str,
    template: Sequence[tuple[str, int]],
    objects: Sequence[tuple[bytes, Sequence[bytes | tuple[int, bytes] | None]]],
) -> bytes:
    """Encode one explicitly formatted record: a set, its attribute template and its objects."""
    body = bytes([0xF0]) + _ident(set_type)
    for label, code in template:
        body += bytes([0x34]) + _ident(label) + bytes([code])
    for name, values in objects:
        body += bytes([0x70]) + name
        for value in values:
            if value is None:
                body += bytes([0x00])
            elif isinstance(value, tuple):  # a multi-valued attribute carries its count
                body += bytes([0x29]) + _uvari(value[0]) + value[1]
            else:
                body += bytes([0x21]) + value
    return _segment(body, explicit=True, kind=kind)


def build(frames: Sequence[Frame], depth_unit: str = "m") -> bytes:
    """Return the bytes of a one-logical-file DLIS holding ``frames``."""
    records = [
        _set(
            0,
            "FILE-HEADER",
            [("SEQUENCE-NUMBER", _ASCII), ("ID", _ASCII)],
            [(_obname(0, 0, "0"), [_ident("1"), _ident("SYNTH")])],
        ),
        _set(
            1,
            "ORIGIN",
            [
                ("FILE-ID", _ASCII),
                ("FILE-SET-NAME", _IDENT),
                ("FILE-SET-NUMBER", _UVARI),
                ("FILE-NUMBER", _UVARI),
                ("FILE-TYPE", _IDENT),
            ],
            [
                (
                    _obname(1, 0, "ORIG"),
                    [_ident("SYNTH"), _ident("SET"), _uvari(1), _uvari(1), _ident("LOG")],
                )
            ],
        ),
    ]
    channels: dict[tuple[str, int], int] = {}
    for _, _, columns in frames:
        for name, copy, dimension, _ in columns:
            channels.setdefault((name, copy), dimension)
    objects = [
        (
            _obname(1, copy, name),
            [
                _ident(name),
                None,
                bytes([_FSINGL]),
                _ident(depth_unit if name == "DEPTH" else "gAPI"),
                _uvari(dimension),
            ],
        )
        for (name, copy), dimension in channels.items()
    ]
    records.append(
        _set(
            3,
            "CHANNEL",
            [
                ("LONG-NAME", _ASCII),
                ("PROPERTIES", _IDENT),
                ("REPRESENTATION-CODE", _USHORT),
                ("UNITS", _IDENT),
                ("DIMENSION", _UVARI),
            ],
            objects,
        )
    )
    frame_objects = [
        (
            _obname(1, copy, name),
            [
                _ident("synthetic frame"),
                (len(columns), b"".join(_obname(1, c, n) for n, c, _, _ in columns)),
                _ident("BOREHOLE-DEPTH"),
                _ident("INCREASING"),
                None,
                None,
                None,
                None,
            ],
        )
        for name, copy, columns in frames
    ]
    records.append(
        _set(
            4,
            "FRAME",
            [
                ("DESCRIPTION", _ASCII),
                ("CHANNELS", _OBNAME),
                ("INDEX-TYPE", _IDENT),
                ("DIRECTION", _IDENT),
                ("SPACING", _FSINGL),
                ("ENCRYPTED", _USHORT),
                ("INDEX-MIN", _FSINGL),
                ("INDEX-MAX", _FSINGL),
            ],
            frame_objects,
        )
    )
    for name, copy, columns in frames:
        for row in range(len(columns[0][3])):
            body = _obname(1, copy, name) + _uvari(row + 1)
            for _, _, dimension, values in columns:
                cell = values[row] if dimension > 1 else [values[row]]
                body += b"".join(struct.pack(">f", number) for number in cell)  # type: ignore[union-attr]
            records.append(_segment(body, explicit=False, kind=0))
    label = b"   1V1.00RECORD08192" + b"Default Storage Set".ljust(60)
    return label + b"".join(
        struct.pack(">HBB", len(record) + 4, 0xFF, 0x01) + record for record in records
    )
