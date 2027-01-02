"""The one form two values are compared in: canonical JSON, its digest, and the path to a place in a value.

Values are never compared as parsed objects: Python takes True for 1 and 1 for 1.0, JSON does not.
"""

from __future__ import annotations

import hashlib
import json
import re

EACH = None  # the path segment that stands for every item of an array
UNESCAPED = re.compile(r"~(?![01])")


def canon(value: object) -> str:
    """The canonical form: two values are the same when, and only when, these characters are.

    ASCII only, keys sorted, no spaces; a text stays as its JSON string, lone surrogates included. Nothing is
    normalized: not Unicode, not case, not spaces, not line ends. ValueError for NaN and Infinity, which are not JSON."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def digest(value: object) -> str:
    return hashlib.sha256(canon(value).encode("ascii")).hexdigest()[:16]


def pointer(segments: tuple) -> str:
    """The path as a JSON Pointer (RFC 6901): a text is a key, a number an index, EACH is written `*`."""
    return "".join("/*" if s is EACH else "/" + str(s).replace("~", "~0").replace("/", "~1") for s in segments)


def path(text: object) -> tuple:
    """The path a JSON Pointer names. A segment `*` is EACH and every other one is a key, so an item of an array is
    reached by `*` alone and a key named `*` cannot be named. ValueError when the text is not a pointer."""
    if not isinstance(text, str) or text and not text.startswith("/") or UNESCAPED.search(text):
        raise ValueError(f"not a JSON Pointer: {text!r}")
    return tuple(EACH if segment == "*" else segment.replace("~1", "/").replace("~0", "~") for segment in text.split("/")[1:])
