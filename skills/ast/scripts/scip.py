"""Decode a SCIP index (https://github.com/sourcegraph/scip, scip.proto) with the standard library only.

decode(data) returns the index's documents, each {"path", "occurrences", "symbols"}: an occurrence is
{"symbol", "definition", "line", "start", "end"} with `line` from 0 and `start`/`end` as offsets in the
line (`end` is None when it runs past the line), and `symbols` maps each symbol the document declares to
{"kind", "name"}. Raises ValueError for bytes that are not a SCIP index.
"""
VARINT, FIXED64, BYTES, FIXED32 = 0, 1, 2, 5
DEFINITION = 1


def varint(data, at):
    value = shift = 0
    while True:
        if at >= len(data):
            raise ValueError("the SCIP index ends inside a number")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def fields(data):
    """Each (field number, value) of one protobuf message, in order."""
    at = 0
    while at < len(data):
        key, at = varint(data, at)
        number, wire = key >> 3, key & 7
        if wire == VARINT:
            value, at = varint(data, at)
        elif wire in (BYTES, FIXED64, FIXED32):
            size = {FIXED64: 8, FIXED32: 4}.get(wire)
            if size is None:
                size, at = varint(data, at)
            value, at = data[at:at + size], at + size
            if at > len(data):
                raise ValueError("the SCIP index ends inside a field")
        else:
            raise ValueError(f"not a SCIP index: wire type {wire}")
        yield number, value


def message(data):
    """One message's fields by number; a repeated field keeps every value."""
    found = {}
    for number, value in fields(data):
        found.setdefault(number, []).append(value)
    return found


def numbers(data):
    at, found = 0, []
    while at < len(data):
        value, at = varint(data, at)
        found.append(value)
    return found


def text(found, number):
    return found.get(number, [b""])[-1].decode("utf-8")


def occurrence(data):
    found = message(data)
    place = numbers(b"".join(found.get(1, [])))
    if len(place) not in (3, 4):
        raise ValueError("not a SCIP index: an occurrence has no range")
    one_line = len(place) == 3 or place[2] == place[0]
    return {"symbol": text(found, 2), "definition": bool(found.get(3, [0])[-1] & DEFINITION),
            "line": place[0], "start": place[1], "end": place[-1] if one_line else None}


def document(data):
    found = message(data)
    symbols = [message(s) for s in found.get(3, [])]
    return {"path": text(found, 1), "occurrences": [occurrence(o) for o in found.get(2, [])],
            "symbols": {text(s, 1): {"kind": s.get(5, [0])[-1], "name": text(s, 6)} for s in symbols}}


def decode(data):
    try:
        return [document(d) for d in message(data).get(2, [])]
    except (AttributeError, TypeError, UnicodeDecodeError) as error:
        raise ValueError("not a SCIP index") from error
