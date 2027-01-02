"""The record of one answer: all the scan keeps of it.

A record is a function of one answer and of the probe that asked for it: it knows nothing of the other build. It holds
digests, numbers and words of closed sets, and never a value the server sent, a key of its answer included.

    outcome  how the call ended
    kinds    of every element of the content: the digest of its type, and of the mimeType of a binary body
    data     the tree of the structured content (see `_node`), or None when the answer has none
    unread   what is not compared, by part: text, prose, layout and rest
    fc, fr   the digest of what is compared and the digest of what is not

Two answers to a probe differ when, and only when, the pair (fc, fr) of their records does.
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
from pathlib import Path

from scanner.canon import EACH, canon, digest
from scanner.catalogue import Probe, wording

NOT_OFFERED = "not-offered"  # the outcome of a call the scan did not make
OUTCOMES = ("answer", "refusal", "protocol-error", "schema-violation", "malformed", NOT_OFFERED)
STARTS = ("started", "server-not-started", "tools-list-failed", "fixture-not-loaded", "fixture-not-settled")
TYPES = ((type(None), "null"), (bool, "boolean"), (int, "number"), (float, "number"), (str, "string"), (dict, "object"), (list, "array"))  # bool before int
COPY = digest(True)  # stands for a text that is an exact JSON copy of the structured content
# The text the server makes of a structure it has no words for: "OK - checks: 50 - keys: total, checks". It lists the
# keys in the order the object happens to hold them, which is not the same in every start of EDT.
SUMMARY = re.compile(r"(OK(?: - \w+: \d+)? - keys: )(\w+(?:, \w+)*)")
UNDECLARED = Probe("", "", {})


def probe(asked: Probe, outcome: str, result: object = None) -> dict:
    """The record of the answer to one probe: `outcome` and `result` as harness.observe_call() gives them, or the outcome
    "not-offered" alone. ValueError for an outcome that ends an attempt and has no record, and for any other word."""
    if outcome not in OUTCOMES or result is None and outcome not in ("malformed", NOT_OFFERED):
        raise ValueError(f"no record for the outcome {outcome!r}")
    if outcome in ("malformed", NOT_OFFERED):
        return bare(outcome)
    return _failed(asked, outcome, result.rpc_error) if outcome == "protocol-error" else _answered(asked, outcome, result.result)


def bare(outcome: str) -> dict:
    """The record of a call that left nothing to read."""
    return _sealed(outcome, [], None, _unread([]))


def _answered(asked: Probe, outcome: str, result: dict) -> dict:
    there, structured, content = "structuredContent" in result, result.get("structuredContent"), result.get("content")
    elements = [_element(item, there, structured, asked) for item in (content if isinstance(content, list) else [])]
    data = _node(_heaped(structured, asked), (), asked) if there else None
    others = {key: value for key, value in result.items() if key not in ("content", "structuredContent")}
    if "content" in result:
        others["content"] = [] if isinstance(content, list) else content  # a content that is no list is not read as one
    unread = _unread([parts for _, parts in elements], rest=digest(_heaped(others, asked)), prose=_left(data, "prose"), inside=_left(data, "rest"))
    return _sealed(outcome, [kind for kind, _ in elements], data, unread, asked.unread_ignored)


def _failed(asked: Probe, outcome: str, error: dict) -> dict:
    """The record of an error of the protocol: its code is compared, at /error/code; its message and data are text."""
    data = _node({"error": {"code": error["code"]} if "code" in error else {}}, (), UNDECLARED)
    said = {key: error[key] for key in ("message", "data") if key in error}
    others = {key: value for key, value in error.items() if key not in ("code", "message", "data")}
    unread = _unread([], text=digest(_heaped(said, asked)), rest=digest(_heaped(others, asked)))
    return _sealed(outcome, [], data, unread, asked.unread_ignored)


def _unread(parts: list, text: object = None, rest: object = None, prose: object = None, inside: object = None) -> dict:
    """What is not compared. `content` has an entry for every element of the content, in the order of `kinds`."""
    return {"text": {"content": [part[0] for part in parts], "error": text},
            "prose": {"data": None if prose is None else digest(prose)},
            "layout": {"content": [part[1] for part in parts]},
            "rest": {"content": [part[2] for part in parts], "result": rest, "data": None if inside is None else digest(inside)}}


def _sealed(outcome: str, kinds: list, data: object, unread: dict, ignored: bool = False) -> dict:
    """The record with its two digests. A probe that leaves its remainder out keeps none of it."""
    return {"outcome": outcome, "kinds": kinds, "data": data, "unread": None if ignored else unread,
            "fc": digest([outcome, kinds, _seen(data)]), "fr": None if ignored else digest(unread)}


def _element(item: object, there: bool, structured: object, asked: Probe) -> tuple:
    """(kind, [text, layout, rest]) of one element of the content: the digests of its text or of the text of its
    resource, of its binary body and of whatever else it holds."""
    if not isinstance(item, dict):
        return digest(None), [None, None, digest(_heaped(item, asked))]
    left, kind, said, body = dict(item), {}, None, None
    if "type" in left:
        kind["type"] = left.pop("type")
    inner = dict(left["resource"]) if isinstance(left.get("resource"), dict) else None
    for holder in (left, inner):
        if said is None and holder is not None and isinstance(holder.get("text"), str):
            said = holder.pop("text")
    for holder, name in ((left, "data"), (inner, "blob")):
        if body is None and holder is not None and isinstance(holder.get(name), str):
            body = holder.pop(name)
            kind.update({"mimeType": holder.pop("mimeType")} if "mimeType" in holder else {})
    if inner is not None:
        left["resource"] = inner
    text = None if said is None else COPY if there and _copies(said, structured) else digest(_heaped(_summed(said, structured), asked))
    return digest(kind), [text, None if body is None else digest(body), digest(_heaped(left, asked)) if left else None]


def _copies(text: str, structured: object) -> bool:
    """Whether a text is the structured content written as JSON, in whatever layout."""
    try:
        return canon(json.loads(text, parse_constant=_not_json)) == canon(structured)
    except (ValueError, RecursionError):
        return False


def _not_json(constant: str) -> None:
    raise ValueError(f"{constant} is not JSON")


def _summed(text: str, structured: object) -> str:
    """The text with the keys of a summary in one order, when the whole text is the summary of this structure."""
    found = SUMMARY.fullmatch(text)
    if not found or not isinstance(structured, dict) or sorted(found[2].split(", ")) != sorted(structured):
        return text
    return found[1] + ", ".join(sorted(structured))


def _heaped(value: object, asked: Probe) -> object:
    """For a probe whose lines come in no order: the value with every text of several lines as the heap of its lines."""
    if not asked.unordered_text:
        return value
    if isinstance(value, str):
        lines, ended = value.splitlines(), value.splitlines(keepends=True)  # whatever ends a line: a Windows server writes \r\n
        return "\n".join(sorted(lines + [""] * bool(ended and ended[-1] != lines[-1])))  # after the last end of a line comes an empty line
    if isinstance(value, dict):
        return {key: _heaped(item, asked) for key, item in value.items()}
    return [_heaped(item, asked) for item in value] if isinstance(value, list) else value


def _type(value: object) -> str:
    return next(word for kind, word in TYPES if isinstance(value, kind))


def _worded(place: tuple, asked: Probe) -> bool:
    """Whether a string in this place is wording: its key is a name of wording and the probe does not ask for more."""
    return bool(place) and wording(place[-1]) and place not in asked.exact


def _masked(value: object, place: tuple, asked: Probe) -> object:
    """The value as it is compared whole: a volatile value is the word of its type, an array whose order is left out
    is in the order of its canonical forms."""
    if place in asked.volatile:
        return _type(value)
    if isinstance(value, dict):
        return {key: _masked(item, (*place, key), asked) for key, item in value.items()}
    if isinstance(value, list):
        items = [_masked(item, (*place, EACH), asked) for item in value]
        return sorted(items, key=canon) if place in asked.unordered else items
    return value


def _node(value: object, place: tuple, asked: Probe) -> dict:
    """The tree of a value. Every node has the `type` of its value, and beside it:

    a value compared           value: its digest
    a volatile value           nothing
    wording                    prose: its digest
    an object                  keys: {digest of the key: node}
    an array                   mode, order, rows, whole: see `_array`
    """
    kind = _type(value)
    if place in asked.volatile:
        return {"type": kind}
    if place in asked.unjudged:
        return {"type": kind, "prose": digest(_masked(value, place, asked))}
    if isinstance(value, dict):
        return {"type": kind, "keys": {digest(key): _node(item, (*place, key), asked) for key, item in value.items()}}
    if isinstance(value, list):
        return _array(value, place, asked)
    return {"type": kind, "prose" if isinstance(value, str) and _worded(place, asked) else "value": digest(value)}


def _array(items: list, place: tuple, asked: Probe) -> dict:
    """The node of an array. `mode` says how it is compared, by the first line that fits:

    identity   the probe names the fields that tell its items apart: by the keys those fields make
    prose      strings under a name of wording, or nothing under one: as wording, whole
    scalars    no item is an object or an array: by its items, each its own key
    whole      otherwise: not item by item

    `rows` has [key, content] for every item, in the order of the answer. In the mode `identity` the content is the
    node of the item, or its digest when another item has the same key; in the other modes it is None. `whole` is the
    digest of all the items, and `order` the word the probe says about their order, or None.

    Under a name of wording the strings among the scalars are wording as well: they make no rows, and `prose` is the
    digest of them in their order.
    """
    each = (*place, EACH)
    masked = [_masked(item, each, asked) for item in items]
    marks = [digest(item) for item in masked]
    order = "ordered" if place in asked.ordered else "unordered" if place in asked.unordered else None
    node = {"type": "array", "order": order, "whole": digest(sorted(marks) if order == "unordered" else marks)}
    if place in asked.identity:
        keys = [_key(item, asked.identity[place]) for item in masked]
        shared = collections.Counter(keys)
        contents = [mark if shared[key] > 1 else _node(item, each, asked) for key, mark, item in zip(keys, marks, items)]
        return {**node, "mode": "identity", "rows": [[key, content] for key, content in zip(keys, contents)]}
    mode = "prose" if _worded(place, asked) and all(isinstance(item, str) for item in items) else \
        "whole" if any(isinstance(item, (dict, list)) for item in items) else "scalars"
    if mode == "scalars" and _worded(place, asked) and any(isinstance(item, str) for item in items):
        said = digest([item for item in masked if isinstance(item, str)])
        return {**node, "mode": mode, "rows": [[mark, None] for mark, item in zip(marks, items) if not isinstance(item, str)], "prose": said}
    return {**node, "mode": mode, "rows": [[mark, None] for mark in marks]}


def _key(item: object, fields: tuple) -> str:
    """The key of an item of an array with an identity. A field the item does not have is not a field that is null."""
    if not isinstance(item, dict):
        return digest(["item", item])
    return digest(["fields", [[item[field]] if field in item else [] for field in fields]])


def _seen(node: object) -> object:
    """What of a tree is compared: the tree without its wording and without the arrays not compared item by item."""
    if node is None:
        return None
    if "keys" in node:
        return {"type": node["type"], "keys": {key: _seen(child) for key, child in node["keys"].items()}}
    if node.get("mode") in ("identity", "scalars"):
        groups: dict = {}
        for key, content in node["rows"]:
            groups.setdefault(key, []).append(content)
        seen = {"type": node["type"], "rows": {key: [len(group), _seen(group[0]) if isinstance(group[0], dict) else None] for key, group in groups.items()}}
        return {**seen, "order": [key for key, _ in node["rows"]]} if node["order"] == "ordered" else seen
    return {name: node[name] for name in ("type", "value") if name in node}


def _left(node: object, part: str) -> object:
    """What of a tree is not compared and belongs to `part` of the remainder, "prose" or "rest", or None: wording; an
    array in the mode `prose` or `whole`; an order the probe says nothing about; the items that share a key."""
    if node is None:
        return None
    if "keys" in node:
        return {key: left for key, child in node["keys"].items() if (left := _left(child, part)) is not None} or None
    if node.get("mode") in ("prose", "whole"):
        return node["whole"] if (node["mode"] == "prose") == (part == "prose") else None
    if "rows" not in node:
        return node.get("prose") if part == "prose" else None
    found: dict = {"said": node["prose"]} if part == "prose" and "prose" in node else {}
    if part == "rest" and node["order"] is None:
        found["order"] = [key for key, _ in node["rows"]]
    for key, content in node["rows"]:
        if isinstance(content, str) and part == "rest":
            found.setdefault("shared", {}).setdefault(key, []).append(content)
        elif isinstance(content, dict) and (left := _left(content, part)) is not None:
            found.setdefault("rows", {})[key] = left
    if node["order"] == "unordered":
        found.update({"shared": {key: sorted(group) for key, group in found["shared"].items()}} if "shared" in found else {})
    return found or None


def tree(folders: list) -> str:
    """The digest of the files under `folders`: the path of each, from beside its folder, and its bytes."""
    found = []
    for folder in folders:
        for path in Path(folder).rglob("*"):
            try:
                if path.is_file():
                    found.append([path.relative_to(Path(folder).parent).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()])
            except OSError:  # the file went away between the listing and the reading
                found.append([path.relative_to(Path(folder).parent).as_posix(), None])
    return digest(sorted(found, key=canon))


def files(before: str, after: str) -> dict:
    """The record of the pseudo-probe $files: whether the attempt wrote, by the digests of the tree before its probes and after them."""
    return {"wrote": before != after, "fc": digest(["$files", before != after])}


def log(signatures: list) -> dict:
    """The record of the pseudo-probe $log: the digests of the signatures of the errors the plugin logged in the attempt."""
    kept = sorted({digest(signature) for signature in signatures})
    return {"signatures": kept, "fc": digest(["$log", kept])}


def start(word: str) -> dict:
    """The record of the pseudo-probe $start: how far the start of the attempt got."""
    if word not in STARTS:
        raise ValueError(f"no such step of a start: {word!r}")
    return {"word": word, "fc": digest(["$start", word])}
