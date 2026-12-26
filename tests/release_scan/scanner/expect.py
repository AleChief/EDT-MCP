"""What an answer must be: readers of answers, comparisons, and the answers the fixture (model.py) gives.

The rows of effects.py are written with these helpers, one helper per idea. Exact values come from the fixture, from the
answer without the parameter or from the whole answer. Where none of them fixes a value, the structure is checked:
every record has its fields, of the right types, filled, and the counters agree with what they count.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from typing import Any, Callable

from . import bsltext, model as m
from .client import Answer
from .names import file as path_of, of_dump

DEMO, EXT = "Demo", "DemoExt"
PRICES, CALLS, ORDERS, COMMON, TRICKY = ("CommonModule." + x for x in ("Цены", "Запуск", "РаботаСЗаказами", "ОбщегоНазначения", "Сложный"))
ORDER, FORM, LIST, SCHEMA = "Document.ЗаказПокупателя", "Document.ЗаказПокупателя.Form.ФормаДокумента", "Document.ЗаказПокупателя.Form.ФормаСписка", "Report.АнализПродаж.Template.ОсновнаяСхема"
GOOD_QUERY = "ВЫБРАТЬ К.ИНН ИЗ Справочник.Контрагенты КАК К"
BAD_QUERY, DCS_QUERY = "ВЫБРАТЬ К.НетТакого ИЗ Справочник.Контрагенты КАК К", GOOD_QUERY + " {ГДЕ К.ИНН КАК ИНН}"
LOG, TJ, TL = "scan/ev/1Cv8Log", "scan/tj", "{http://v8.1c.ru/v8/tech-log}"
PRINT, PACKAGE, QUESTION = "CommonTemplate.МакетПечати", "XDTOPackage.ФорматОбмена", "CommonForm.ФормаВопроса"
Row = dict  # a table row: column → cell


# --- reading an answer ---

def cells(line: str) -> list[str]:
    """Cells of a Markdown table line, without code quotes."""
    return [c.strip().replace("\\|", "|").strip("`") for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def rows(text: str, head: str = "") -> list[Row]:
    """Rows of Markdown tables; head is the column that selects the table."""
    out: list[Row] = []
    names: list[str] | None = None
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            names = None
        elif names is None:
            names = cells(line)
        elif not all(re.fullmatch(r":?-+:?", c or "-") for c in cells(line)) and (not head or head in names):
            out.append(dict(zip(names, cells(line))))
    return out


def col(a: Answer, name: str) -> list[str]:
    """One column of the tables that have it."""
    return [r[name] for r in rows(a.t, name)]


def tables(a: Answer) -> list[tuple[str, list[Row]]]:
    """Every Markdown table of the answer with the nearest heading above it: (heading, rows with all columns)."""
    out: list[tuple[str, list[Row]]] = []
    heading, names, block = "", None, False
    for line in a.t.splitlines():
        if line.startswith("```"):
            block = not block
        if block:
            continue
        if re.match(r"#{1,6} ", line):
            heading = line.lstrip("#").strip()
        if not line.lstrip().startswith("|"):
            names = None
        elif names is None:
            names = cells(line)
            out.append((heading, []))
        elif not all(re.fullmatch(r":?-+:?", c or "-") for c in cells(line)):
            out[-1][1].append(dict(zip(names, cells(line))))
    return out


def one(a: Answer, at: int | None = None, none: bool = False) -> list[Row]:
    """Rows of the only table of the answer, or of table number `at`; no table at all is no rows only where `none` allows it."""
    ts = tables(a)
    if at is None and len(ts) != 1 and not (none and not ts):
        raise ValueError(f"{len(ts)} tables instead of one")
    return ts[at or 0][1] if ts else []


def columns(a: Answer) -> list[list[str]]:
    """Header cells of every table, in order: what is left of a table that has no rows."""
    ls = a.t.splitlines()
    return [cells(x) for x, y in zip(ls, ls[1:]) if x.startswith("|") and re.fullmatch(r"\|[\s:|-]*-[\s:|-]*", y.strip())]


def blocks(a: Answer, raw: bool = False) -> list[list[str]]:
    """Every fenced code block as its list of lines; raw: of the text as sent, module paths not brought to addresses."""
    return [blk.split("\n")[:-1] for blk in re.findall(r"```[^\n]*\n(.*?)```", a.text if raw else a.t, re.S)]


def heads(text: str) -> list[tuple[int, str, str, int]]:
    """Headings outside code blocks with the anchor the server gives each: (level, title, anchor, line number)."""
    out, seen, fence = [], set(), False
    for i, line in enumerate(text.split("\n")):
        if line.lstrip().startswith("```"):
            fence = not fence
        hit = None if fence else re.match(r"(#{1,6}) +(.*?)\s*$", line)
        if hit:
            base = re.sub(r"\s", "-", re.sub(r"[^\w\-\s]", "", hit[2].lower())) or "section"
            anchor = next(x for x in [base] + [f"{base}-{k}" for k in range(1, len(seen) + 2)] if x not in seen)
            seen.add(anchor)
            out.append((len(hit[1]), hit[2], anchor, i))
    return out


def outline(a: Answer) -> list[str]:
    """Headings of the answer outside code blocks, in order."""
    return [x[1] for x in heads(a.t)]


def prose(a: Answer) -> list[str]:
    """Lines outside tables and code."""
    return [x for x in re.sub(r"```.*?```", "", a.text, flags=re.S).splitlines() if not x.lstrip().startswith("|")]


def content(a: Answer) -> list[str]:
    """Non-empty lines outside headings, tables and code: counters, labelled values, warnings and notes."""
    return [x for x in prose(a) if x.strip() and not x.lstrip().startswith("#")]


def quotes(a: Answer) -> list[str]:
    """Quoted notes of the answer (lines that start with '>')."""
    return [x.strip() for x in content(a) if x.lstrip().startswith(">")]


def lines(text: str) -> list[str]:
    """Non-blank lines of a text without trailing spaces."""
    return [x.rstrip() for x in text.splitlines() if x.strip()]


def ints(text: str) -> list[int]:
    """Whole numbers of a text, in order; a decimal fraction is not a number here."""
    return [int(x) for x in re.findall(r"(?<![\w.])\d+(?!\.?\w)", text or "")]


def inline(texts: list[str]) -> list[str]:
    """Inline code spans of these lines."""
    return [x for line in texts for x in re.findall(r"`([^`]+)`", line)]


def stated(a: Answer, labelled: bool = False) -> list[int]:
    """Numbers the answer states outside headings, tables and code, in order; labelled: only in the values of **Label:** lines, notes skipped."""
    if not labelled:
        return [k for x in content(a) for k in ints(x)]
    return [k for x in content(a) if not x.lstrip().startswith(">") for v in re.split(r"\*\*[^*]+:\*\*", x)[1:] for k in ints(v)]


def n(a: Answer) -> int:
    """The count an answer reports: its first number outside headings, tables, quotes and code, whatever the words around it."""
    block = False
    for line in a.text.splitlines():
        if line.startswith("```"):
            block = not block
        elif not block and not line.lstrip().startswith(("#", "|", ">")):
            hit = re.search(r"(?<!\w)\d+(?!\w)", line)
            if hit:
                return int(hit[0])
    raise ValueError("the answer reports no number")


def fields(a: Answer) -> dict[str, str]:
    """Labelled values outside code: **Label:** value (several on a line, split by ·) and a plain Label: value line."""
    out: dict[str, str] = {}
    for line in prose(a):
        for k, v in re.findall(r"\*\*([^*]+?):?\*\*:? *([^·*]*)", line):
            out.setdefault(k.strip().rstrip(":"), v.strip())
        hit = re.match(r"([A-Z][\w ]{0,40}): (.+)$", line.strip())
        if hit and not line.startswith("**"):
            out.setdefault(hit[1], hit[2].strip())
    return out


def front(a: Answer) -> dict[str, str]:
    """The front matter of an answer that opens with '---': key → value as written; a key given twice is an error."""
    pairs = [x.split(": ", 1) for x in re.match(r"---\n(.*?)\n---(\n|$)", a.text, re.S)[1].splitlines()]  # type: ignore[index]
    if len(dict(pairs)) != len(pairs):
        raise ValueError("a key of the front matter is given twice")
    return dict(pairs)


def after(a: Answer) -> list[str]:
    """Non-empty lines below the front matter, outside code blocks."""
    return [x for x in re.sub(r"```.*?```", "", re.sub(r"\A---\n.*?\n---(\n|$)", "", a.text, flags=re.S), flags=re.S).splitlines() if x.strip()]


def plain(md: str) -> str:
    """Markdown as plain text: a link becomes its text, escapes are removed."""
    return re.sub(r"\\(.)", r"\1", re.sub(r"(?<!\\)\[((?:\\.|[^\]\\])*)\]\([^)]*\)", r"\1", md))


def chapter(text: str, title: str) -> list[str]:
    """Non-blank lines of the section with this title: from its heading to the next heading of the same or a higher level."""
    found = heads(text)
    at = next(i for i, x in enumerate(found) if x[1] == title)
    end = next((x[3] for x in found[at + 1:] if x[0] <= found[at][0]), None)
    return lines("\n".join(text.split("\n")[found[at][3]:end]))


def card(text_lines: list[str]) -> tuple[str, dict[str, Any]]:
    """A reference entry as data: (heading, {label: text or list of items}); an error for a line that is neither or for an empty value."""
    rest = lines("\n".join(text_lines))
    if not rest or not rest[0].startswith("## "):
        raise ValueError("no entry heading")
    out: dict[str, Any] = {}
    label = None
    for line in rest[1:]:
        hit = re.match(r"\*\*([^*]+):\*\*(?: (\S.*))?$", line)
        if hit and hit[1] not in out:
            label = hit[1]
            out[label] = hit[2] or []
        elif line.startswith("- ") and line[2:].strip() and isinstance(out.get(label), list):
            out[label].append(line[2:])
        else:
            raise ValueError("a line outside the labelled values")
    if not all(out.values()):
        raise ValueError("an empty value")
    return rest[0][3:].strip(), out


# --- comparing ---

def exactly(got: list[Any], want: list[Any], ordered: bool = True) -> bool:
    """Whole items compared: the same items, in the same order when ordered; repeats count either way."""
    key = lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True)  # noqa: E731
    return [key(x) for x in got] == [key(x) for x in want] if ordered else Counter(map(key, got)) == Counter(map(key, want))


def where(got: list[Any], whole: list[Any], keep: Callable[[Any], bool], ordered: bool = True, some: bool = True) -> bool:
    """A filter: exactly the items of the whole answer it keeps; at least one is dropped, and one is kept unless `some` is off."""
    want = [x for x in whole if keep(x)]
    return (not some or bool(want)) and len(want) < len(whole) and exactly(got, want, ordered)


def sliced(got: list[Any], whole: list[Any], offset: int, limit: int | None) -> bool:
    """A page: exactly whole[offset:offset + limit], and the whole answer has more than the page."""
    want = whole[offset:None if limit is None else offset + limit]
    return bool(want) and len(want) < len(whole) and exactly(got, want)


def part(a: list[Any], b: list[Any]) -> bool:
    """Items of a are items of b, repeats counted."""
    key = lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True)  # noqa: E731
    return not Counter(map(key, a)) - Counter(map(key, b))


def holds(got: Any, want: Any) -> bool:
    """The expected record is in the answer whole: every expected key with its value, lists item by item; a key the answer adds is no difference."""
    if isinstance(want, dict):
        return isinstance(got, dict) and all(k in got and holds(got[k], v) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(holds(x, y) for x, y in zip(got, want))
    return type(got) is type(want) and got == want


def same(a: Answer, b: Answer) -> bool:
    """Two answers say the same: the error flag, every non-blank line of the text, the structure and the image."""
    return a.error == b.error and [x.strip() for x in lines(a.t)] == [x.strip() for x in lines(b.t)] and a.data == b.data and a.image == b.image


def same_but(a: Answer, b: Answer, *keys: str, added: tuple = ()) -> bool:
    """Structured answers equal in every top-level key but the named ones, which both have, and the added ones, which only a has."""
    rest = lambda d: {k: v for k, v in d.items() if k not in keys and k not in added}  # noqa: E731
    return bool(a.d) and rest(a.d) == rest(b.d) and all(k in a.d and k in b.d for k in keys) and all(k in a.d and k not in b.d for k in added)


def brief(a: Answer) -> bool:
    """The text beside structured data counts as the data does: every 'name: number' it states is the length of that list."""
    return all((len(a.d[k]) if isinstance(a.d[k], list) else a.d[k]) == int(v) for k, v in re.findall(r"(\w+): (\d+)", a.text))


def notice(total: int, offset: int, shown: int) -> list[int]:
    """Numbers of a count with the server's page notice: the total, then first-last of total and the next offset if any."""
    if offset <= 0 and shown >= total:
        return [total]
    return [total, offset + 1, offset + shown, total] + ([offset + shown] if offset + shown < total else [])


def counters(a: Answer) -> list[str]:
    """What each number the answer states is: the **Label:** of every value outside headings, tables, quotes and code that holds a number, its own numbers masked."""
    parts = [re.split(r"\*\*([^*]+):\*\*", x) for x in content(a) if not x.lstrip().startswith(">")]
    return [re.sub(r"\d+", "#", k) for p in parts for k, v in zip(p[1::2], p[2::2]) if ints(k + " " + v)]


def shape(a: Answer) -> list[str]:
    """The lines outside headings, tables and code with every number masked: the labels around the numbers, for answers of one layout."""
    return [re.sub(r"\d+", "#", x) for x in content(a)]


def frame(a: Answer, whole: Answer, numbers: list[int]) -> bool:
    """A list answer around its rows: the headings and the counter labels of the whole answer and exactly these numbers stated."""
    return outline(a) == outline(whole) and stated(a) == numbers and counters(a) == counters(whole)


def refusal(b: Answer, *kinds: str) -> bool:
    """A refusal that lists exactly these module kinds to choose from."""
    return bool(b.error) and b.d.get("success") is False and sorted(re.findall(r"\b[A-Z]\w*Module\b", b.d.get("error", ""))) == sorted(kinds)


# --- pictures ---

def chunks(data: bytes) -> list[tuple[bytes, bytes]] | None:
    """Chunks of a PNG as (tag, body); None unless the signature is right, every CRC matches, IHDR is first and IEND is last."""
    at, out = 8, []
    while data[:8] == m.PNG[:8] and at + 12 <= len(data):
        size, tag = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        if len(body) != size or data[at + 8 + size:at + 12 + size] != struct.pack(">I", zlib.crc32(tag + body)):
            return None
        out.append((tag, body))
        at += 12 + size
    return out if out and at == len(data) and out[0][0] == b"IHDR" and out[-1][0] == b"IEND" else None


def png_ok(data: bytes) -> bool:
    """A whole PNG: sound chunks and image data that inflates to the scanlines its header asks for."""
    parts = chunks(data)
    if not parts:
        return False
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if not (width and height and channels and interlace in (0, 1)):
        return False
    # Adam7 passes: start and step of columns and rows; one pass covers the whole image when not interlaced
    passes = [(0, 1, 0, 1)] if interlace == 0 else [(0, 8, 0, 8), (4, 8, 0, 8), (0, 4, 4, 8), (2, 4, 0, 4), (0, 2, 2, 4), (1, 2, 0, 2), (0, 1, 1, 2)]
    want = 0
    for x0, dx, y0, dy in passes:
        w, h = (width - x0 + dx - 1) // dx if width > x0 else 0, (height - y0 + dy - 1) // dy if height > y0 else 0
        want += h * (1 + (w * channels * depth + 7) // 8) if w else 0
    try:
        return len(zlib.decompress(b"".join(body for tag, body in parts if tag == b"IDAT"))) == want
    except zlib.error:
        return False


def png(a: Answer) -> bytes:
    """The picture itself: an image part, or the base64 of the selected variant (the server may encode it anew)."""
    try:
        return base64.b64decode(a.image or (a.d.get("selected") or {}).get("pngBase64") or "", validate=True)
    except (ValueError, TypeError):
        return b""


def pixels(data: bytes) -> list[list[tuple]] | None:
    """A sound 8-bit PNG decoded as a decoder does (filters undone, the palette looked up): rows of (r, g, b), with alpha where not opaque; else None."""
    if not png_ok(data):
        return None
    width, height, depth, colour, packing, filtering, interlace = struct.unpack(">IIBBBBB", data[16:29])
    if depth != 8 or packing or filtering or interlace:
        return None
    parts = chunks(data) or []
    size = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    raw, stride = zlib.decompress(b"".join(body for tag, body in parts if tag == b"IDAT")), width * size
    palette = next((body for tag, body in parts if tag == b"PLTE"), b"")
    out, above = [], bytearray(stride)
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if kind > 4:
            return None
        for i in range(stride):
            left, up, corner = line[i - size] if i >= size else 0, above[i], above[i - size] if i >= size else 0
            paeth = min((left, up, corner), key=lambda v: abs(left + up - corner - v))
            line[i] = (line[i] + (0, left, up, (left + up) // 2, paeth)[kind]) & 255
        row = []
        for x in range(width):
            px = tuple(line[x * size:(x + 1) * size])
            if colour == 3:
                if 3 * px[0] + 3 > len(palette):
                    return None
                px = tuple(palette[3 * px[0]:3 * px[0] + 3])
            if colour in (0, 4):
                px = px[:1] * 3 + px[1:]
            row.append(px[:3] if px[3:] == (255,) else px)
        out.append(row)
        above = line
    return out


def drawn(data: bytes, cols: int, rows_: int) -> bool:
    """A sound PNG that shows something: larger than a pixel per cell of the template and not of one colour."""
    px = pixels(data)
    return bool(px) and len(px[0]) > cols and len(px) > rows_ and len({p for row in px for p in row}) > 1


# --- the fixture: modules ---

OBJECT_MODULE = m.BY_NAME["Document", "ЗаказПокупателя"].modules["Ext/ObjectModule.bsl"]
QUESTION_FORM = m.BY_NAME["CommonForm", "ФормаВопроса"].modules["Ext/Form/Module.bsl"]
_BSL = {of_dump(p): str(t) for p, t in m.dump_files().items() if p.endswith(".bsl")}
CODE = {k: _BSL[k] for k in sorted(_BSL, key=lambda x: path_of(*x.rsplit(" ", 1)))}  # 'Catalog.X ObjectModule' → text, in the order of the project paths, which is the order of the answers
MODULE_ROWS = [dict(zip(("fqn", "moduleType"), x.rsplit(" ", 1))) for x in CODE]
TEXTS = {"CommonTemplate.ТекстПисьма": str(m.BY_NAME["CommonTemplate", "ТекстПисьма"].extra["Ext/Template.txt"])}
DCS = {f"Report.{k}.Template.ОсновнаяСхема": v for k, v in m.SCHEMAS.items()}  # address → schema text, in the order of the project paths
KIND = {"function": "Function", "procedure": "Procedure"}


def lineof(text: str, piece: str) -> int:
    """The 1-based line of a module text where the piece starts."""
    return text[: text.index(piece)].count("\n") + 1


def lines_of(text: str) -> list[str]:
    """Lines of a file: the newline at its end closes the last line and opens no other."""
    return (text[:-1] if text.endswith("\n") else text).split("\n")


def sha(text: str) -> str:
    """contentHash of a module: the first 16 hex digits of the SHA-256 of its text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def method_of(text: str, name: str = "", line: int = 0) -> dict:
    """The method of a module text by its name in any letter case or by a 1-based line inside it, as bsltext reads it; {} for none."""
    return next((x for x in bsltext.methods(text) if x["name"].lower() == name.lower() or x["line"] < line <= x["last"] + 1), {})


def declared(text: str) -> list[str]:
    """Parameters of every method as declared, commas spaced and Знач written Val; '-' for none."""
    s = bsltext.strip(text)
    inner = [text[d.end():s.index(")", d.end())] for d in bsltext.DECL.finditer(s)]
    return [", ".join(re.sub(r"(?i)^(Знач|Val)\s+", "Val ", p.strip()) for p in x.split(",")) or "-" for x in inner]


def above(text_lines: list[str], index: int, mark: str) -> int:
    """Where the run of lines that start with the mark right above a line (0-based) begins."""
    while index and text_lines[index - 1].lstrip().startswith(mark):
        index -= 1
    return index


def regions(text_lines: list[str]) -> list[tuple]:
    """Regions of a module: (name, first line, last line), by the first line."""
    stack, out = [], []
    for i, line in enumerate(text_lines, 1):
        hit = re.match(r"\s*#(?:Область|Region)\s+(\w+)", line, re.I)
        if hit:
            stack.append((hit[1], i))
        elif re.match(r"\s*#(?:КонецОбласти|EndRegion)", line, re.I) and stack:
            out.append((*stack.pop(), i))
    return sorted(out, key=lambda x: x[1])


def region_at(text_lines: list[str], index: int) -> str:
    """The innermost region a line (0-based) is in; empty outside regions."""
    return next((name for name, first, last in regions(text_lines)[::-1] if first <= index < last), "")


def method_parts(text: str, name: str) -> tuple[dict[str, str], list[str]]:
    """A method by its name in any letter case: its front-matter keys and its lines with the comment above it."""
    ls, x = lines_of(text), method_of(text, name)
    first = above(ls, x["line"], "//")
    keys = {"method": x["name"], "type": KIND[x["kind"]], "export": str(x["export"]).lower(), "startLine": str(first + 1), "endLine": str(x["last"] + 1), "declarationLine": str(x["line"] + 1)}
    region = region_at(ls, x["line"])
    return {**keys, **({"region": region} if region else {})}, ls[first:x["last"] + 1]


def module(a: Answer, fqn: str, kind: str, text: str, first: int = 1, last: int = 0) -> bool:
    """A module read: the front matter of exactly this range and one code block with exactly its lines."""
    ls = lines_of(text)
    last = last or len(ls)
    want = {"projectName": DEMO, "fqn": fqn, "moduleType": kind, "contentHash": sha(text), "startLine": str(first), "endLine": str(last), "totalLines": str(len(ls))}
    return front(a) == want and blocks(a, True) == [ls[first - 1:last]] and not after(a)


def method(a: Answer, fqn: str, kind: str, text: str, name: str) -> bool:
    """A method read: the front matter of the module and of this method, and one code block with exactly its lines."""
    keys, body = method_parts(text, name)
    return front(a) == {"projectName": DEMO, "fqn": fqn, "moduleType": kind, "contentHash": sha(text), "totalLines": str(len(lines_of(text))), **keys} and blocks(a, True) == [body] and not after(a)


def methods_of(a: Answer, fqn: str, kind: str, text: str, found: list[str], missing: list[str]) -> bool:
    """Several methods read: the found ones each under its heading with its facts and its lines, the others listed as not found."""
    parts = [method_parts(text, x) for x in found]
    f = front(a)
    want = {"projectName": DEMO, "fqn": fqn, "moduleType": kind, "contentHash": sha(text), "totalLines": str(len(lines_of(text))), "methodsFound": str(len(found))}
    facts = [x.split(" · ") for x in after(a) if not x.startswith("#")]
    return ({k: v for k, v in f.items() if k != "methodsNotFound"} == want and json.loads(f["methodsNotFound"]) == missing
            and outline(a) == [k["method"] for k, _ in parts] and blocks(a, True) == [body for _, body in parts] and len(facts) == len(parts)
            and all(x[0] == k["type"] and ("export" in x[1:]) == (k["export"] == "true") and [ints(y) for y in x if ints(y)] == [[int(k["startLine"]), int(k["endLine"])], [int(k["declarationLine"])]]
                    and (x[-1].split()[-1] == k["region"] if "region" in k else True) for x, (k, _) in zip(facts, parts)))


def structure(a: Answer, fqn: str, kind: str, text: str, detailed: bool = False, comments: bool = False, variables: list[Row] | None = None) -> bool:
    """A module outline against the fixture's text."""
    ls, want, found = lines_of(text), [], bsltext.methods(text)
    for i, x in enumerate(found):
        first = above(ls, x["line"], "&")
        row = {"#": str(i + 1), "Type": KIND[x["kind"]], "Name": x["name"], "Export": "Yes" if x["export"] else "-", "Context": ls[first].strip() if first < x["line"] else "-",
               "Lines": f"{first + 1}-{x['last'] + 1}", "Region": region_at(ls, x["line"]) or "-"}
        if detailed:
            row["Parameters"] = declared(text)[i]
        if comments:
            row["Description"] = " ".join(" ".join(c.lstrip()[2:] for c in ls[above(ls, first, "//"):first]).split()) or "-"
        want.append(row)
    got = [(h, [{k: " ".join(v.split()) if k == "Description" else v for k, v in r.items()} for r in rs]) for h, rs in tables(a)]
    spans = regions(ls)
    numbers = [sum(x["kind"] == "procedure" for x in found), sum(x["kind"] == "function" for x in found), len(ls)] + [k for r in spans for k in r[1:]]
    listed = [(x.strip()[2:].split(" ")[0], *ints(x)) for x in content(a) if x.strip().startswith("- ")]
    return (exactly(got, ([("Variables", variables)] if variables else []) + [("Methods", want)]) and stated(a) == numbers and listed == spans
            and outline(a)[1:] == (["Regions"] if spans else []) + (["Variables"] if variables else []) + ["Methods"] and outline(a)[0].endswith(f"{fqn} {kind}"))


# --- the fixture: search ---

def grep(query: str, files: dict[str, str], regex: bool = False, case: bool = False) -> list[tuple]:
    """Lines of the fixture that hold the query: (file, line number, line), files in the given order."""
    rx = re.compile(query if regex else re.escape(query), 0 if case else re.I)
    return [(f, i, line) for f, t in files.items() for i, line in enumerate(lines_of(t), 1) if rx.search(line)]


def within(text: str, line: int) -> str:
    """'Procedure Name' of the method a line of the text is in; empty outside methods and outside code."""
    x = method_of(text, line=line) if text in CODE.values() else {}
    return f"{KIND[x['kind']]} {x['name']}" if x else ""


def hit_lines(hits: list[tuple], files: dict[str, str]) -> list[str]:
    """Rows of the 'lines' output: file:line [method]: text."""
    return [f"{f}:{i}{' [' + within(files[f], i) + ']' if within(files[f], i) else ''}: {line}" for f, i, line in hits]


def hit_files(hits: list[tuple], files: dict[str, str]) -> list[Row]:
    """Rows of the 'files' output: a file, the number of its matching lines and, for a module, its kind and the methods they are in, once each."""
    out: list[Row] = []
    for f in dict.fromkeys(h[0] for h in hits):
        mine = [i for g, i, _ in hits if g == f]
        if files[f] not in CODE.values():
            out.append({"fqn": f, "Matching lines": str(len(mine))})
            continue
        found = dict.fromkeys(within(files[f], i).split(" ", 1)[-1] for i in mine)
        out.append({"fqn": f.rsplit(" ", 1)[0], "moduleType": f.rsplit(" ", 1)[1], "Matching lines": str(len(mine)), "Methods": ", ".join(found)})
    return out


def context(hits: list[tuple], files: dict[str, str], around: int) -> list[list[str]]:
    """Code blocks of the full output: every match with this many numbered lines on each side."""
    out = []
    for f, i, _ in hits:
        text = lines_of(files[f])
        out.append([f"{k}: {text[k - 1]}" for k in range(max(1, i - around), min(len(text), i + around) + 1)])
    return out


def totals(hits: list[tuple]) -> list[int]:
    """Matching lines and the files they are in."""
    return [len(hits), len({h[0] for h in hits})]


def count(a: Answer, hits: list[tuple], note: list[int] | None = None) -> bool:
    """A count answer: one line with the matching lines and their files; no table, no code; one more line, a note that states these numbers, only when given."""
    return stated(a) == totals(hits) + (note or []) and len(content(a)) == 1 + (note is not None) and len(outline(a)) == 1 and not tables(a) and not blocks(a)


def marks(a: Answer) -> list[tuple]:
    """Labels of the matches in the full output: (line number, method in brackets)."""
    return [(int(x[0]), x[1]) for x in re.findall(r"^\*\*\D*(\d+)(?: \[([^\]]*)\])?:\*\*$", "\n".join(content(a)), re.M)]


# --- the fixture: objects ---

TOP = [(o.name, o.syn, o.kind) for o in m.OBJECTS] + [(s[0], s[1], "Subsystem") for s in m.SUBSYSTEMS]
XDTO_PROPERTIES = re.findall(r'<property name="(\w+)" type="xs:(\w+)"', m.XDTO)  # of the type Заказ: (name, type)
TAG = {"name": "Важное", "color": "#FF0000", "description": "Проверить первым", "objects": ["Catalog.Контрагенты", "Document.ЗаказПокупателя"]}  # model.TAGS
PIXELS = [[(200, 30, 30)] * 2] * 2  # model.PNG: a 2x2 picture of one colour
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
YES = {"true": "Yes", "false": "No"}
NUMBER = "Number(15, 2, Signed)"  # model.NUM as MetadataTypeLabels writes it: 15 digits, 2 of them fractional, any sign
# the one file of the fixture's picture: no variant attributes, which the server writes as '-' and zero glyph sizes
VARIANT = {"name": "Picture.png", "dpi": "-", "theme": "-", "interfaceVariant": "-", "pictureDirection": "-", "template": False, "glyphWidth": 0, "glyphHeight": 0, "contentType": "image/png", "sizeBytes": len(m.PNG)}


def projects(a: Answer, b: Answer) -> bool:
    """Structured projects: records of typed fields with a lifecycle of a phase and flags, no name twice, each a project of the table of b; Demo and DemoExt as there."""
    ps, flat = a.d["projects"], {r["Name"]: r for r in one(b)}
    shape = {"name": str, "state": str, "open": bool, "edtProject": bool, "natures": str, "lifecycle": dict}
    row = lambda p: [p["name"], p["state"], YES[str(p["open"]).lower()], YES[str(p["edtProject"]).lower()], sorted(p["natures"].split(", ")), p.get("reason", "")]  # noqa: E731
    return (a.d.get("success") is True and isinstance(a.d.get("workspace"), str) and bool(a.d["workspace"]) and brief(a) and {DEMO, EXT} <= {p["name"] for p in ps} and len({p["name"] for p in ps}) == len(ps)
            and all(all(type(p.get(k)) is t for k, t in shape.items()) and p["name"] and p["state"] and isinstance(p["lifecycle"].get("phase"), str) and p["lifecycle"]["phase"]
                    and all(type(v) is bool or v and isinstance(v, str) for v in p["lifecycle"].values()) for p in ps)
            and all(p["name"] in flat for p in ps) and [row(p) for p in ps if p["name"] in (DEMO, EXT)] == [[sorted(v.split(", ")) if k == "Natures" else v for k, v in flat[x].items()] for x in (DEMO, EXT)]
            and all(len(p["lifecycle"]) > 1 for p in ps if p["name"] in (DEMO, EXT)))


def known(rs: list[Row], en: str = "") -> bool:
    """Rows of the object list are exactly the fixture's objects: name, synonym (the one of the second language with `en`) and kind, repeats counted."""
    return exactly([(r["Name"], r["Synonym"], r["Type"]) for r in rs], [(name, syn + en, kind) for name, syn, kind in TOP], ordered=False)


def subsystems(tree: list[tuple] = m.SUBSYSTEMS, prefix: str = "", en: str = "") -> list[Row]:
    """Every subsystem of the fixture as a row of list_subsystems, in tree order."""
    out: list[Row] = []
    for name, syn, inside, kids in tree:
        fqn = f"{prefix}Subsystem.{name}"
        out.append({"FQN": fqn, "Synonym": syn + en, "Comment": "", "InCommandInterface": "Yes", "Content": str(len(inside)), "Children": str(len(kids))})
        out += subsystems(kids, fqn + ".", en)
    return out


def subsystem(a: Answer, path: list[str], recursive: bool = False, fqn: str = "", en: str = "") -> bool:
    """The card of a subsystem by the names on its path, whole; with `en`, every synonym is the one of the second language."""
    tree, s, ts = m.SUBSYSTEMS, (), tables(a)
    for name in path:
        s = next(x for x in tree if x[0] == name)
        tree = s[3]
    under = lambda x: list(x[2]) + [f for k in x[3] for f in under(k)]  # noqa: E731
    fqn = fqn or ".".join("Subsystem." + x for x in path)
    props = {"FQN": fqn, "Name": s[0], "Synonym": s[1] + en, "Include In Command Interface": "Yes", "Include Help In Contents": "Yes", "Use One Command": "No", **({"Parent Subsystem": path[-2]} if path[1:] else {})}
    inside = [{"Type": f.split(".")[0], "Name": f.split(".", 1)[1], "Synonym": m.BY_NAME[tuple(f.split(".", 1))].syn + en, "FQN": f} for f in sorted(set(under(s) if recursive else s[2]))]
    kids = [{"FQN": f"{fqn}.Subsystem.{k[0]}", "Synonym": k[1] + en, "Content": str(len(k[2])), "Children": str(len(k[3]))} for k in s[3]]
    title = re.fullmatch(r".*?(\S+) \((.*)\)", outline(a)[0])
    return (len(ts) == 3 and len(outline(a)) == 4 and bool(title) and title.groups() == (s[0], s[1] + en) and stated(a) == []
            and [(r["Property"], r["Value"]) for r in ts[0][1]] == list(props.items())
            and exactly(ts[1][1], inside) and ints(ts[1][0]) == [len(inside)] and exactly(ts[2][1], kids) and ints(ts[2][0]) == [len(kids)])


def masked(a: Answer, **mask: Callable[[str], Any]) -> list[tuple[str, list[Row]]]:
    """The tables of the answer with the cells of the named columns replaced by '*' where the column's test holds."""
    return [(h, [{k: "*" if k in mask and mask[k](v) else v for k, v in r.items()} for r in rs]) for h, rs in tables(a)]


def catalog_and_error(a: Answer) -> bool:
    """The card of Catalog.Договоры from the fixture (its synonym in every language, the attribute a number of 15 digits, 2 of them fractional), then one error row for the name that does not exist."""
    o = m.BY_NAME["Catalog", "Договоры"]
    want = [("Basic Properties", [{"Property": "Name", "Value": o.name}, {"Property": "Synonym", "Value": o.syn}]), ("Synonym", [{"Language": k, "Value": v} for k, v in m.synonyms("Catalog.Договоры").items()]),
            ("Attributes", [{"Name": x, "Synonym": s, "Type": NUMBER} for x, s, _ in o.attrs]), ("Errors", [{"FQN": "Catalog.Missing", "Status": "ERROR", "Reason": "*"}])]
    return (exactly(masked(a, Reason=bool), want) and outline(a)[1:] == ["Catalog: Договоры"] + [h for h, _ in want]
            and fields(a).get("Origin") == "core" and stated(a) == [])


def full_card(a: Answer, b: Answer) -> bool:
    """The full card of the order."""
    ta, tb, o = tables(a), tables(b), m.BY_NAME["Document", "ЗаказПокупателя"]
    spaced = lambda k: re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k)  # noqa: E731
    fixed = {"Uuid": m.uuid(ORDER + "."), "Name": o.name, **{spaced(k): YES.get(v, v) for k, v in m.DEFAULTS["Document"].items()},
             **{spaced(t): ", ".join(re.findall(r">([^<>]+)</xr:Item>", re.search(f"<{t}>(.*?)</{t}>", o.props)[1])) for t in ("BasedOn", "RegisterRecords")}}  # type: ignore[index]
    props = {r["Property"]: r["Value"] for r in ta[0][1]}
    for (ha, ra), (hb, rb) in zip(ta[1:-1], tb[1:]):
        more = [k for k in ra[0] if k not in rb[0]]
        if ha != hb or not exactly([{k: v for k, v in r.items() if k not in more} for r in ra], rb) or bool(more) != (set(rb[0]) == {"Name", "Synonym", "Type"}) or not all(r[k] for r in ra for k in more):
            return False
    made = ta[-1][1]
    ids = [r[k] for r in made for k in ("typeId", "valueTypeId")]
    return (len(ta) == len(tb) + 1 and len(props) == len(ta[0][1]) > len(tb[0][1]) and all(props.get(k) == v for k, v in fixed.items()) and all(len(r) == 2 for r in ta[0][1])
            and [(r["Object"], r["Type"]) for r in made] == [(ORDER, t + "Type") for t in ("object", "ref", "selection", "list", "manager")] + [(f"{ORDER}.TabularSection.{t}", k) for t, _ in o.tabs for k in ("objectType", "rowType")]
            and all(len(r) == 4 for r in made)  # the types the platform makes for a document and for each of its tabular sections
            and all(re.fullmatch(UUID, x) for x in ids) and len(set(ids)) == len(ids) and len(outline(a)) == len(outline(b)) + 1 and sum(x != y for x, y in zip(outline(a), outline(b))) == 1
            and fields(a).get("Origin") == fields(b).get("Origin") == "core")


def assignable(a: Answer, member: str) -> bool:
    """Assignable properties of the attribute Сумма."""
    (h, rs), (name, syn, _) = tables(a)[0], m.BY_NAME["Catalog", "Договоры"].attrs[0]
    by = {r["Property"]: r for r in rs}
    allowed = [r["Allowed values"].split(", ") for r in rs if r["Kind"] == "ENUM"]
    noted = {w for x in content(a) for w in re.findall(r"\b[a-z]+[A-Z]\w*\b", x)}
    return (len(tables(a)) == 1 and len(outline(a)) == 2 and h.split(": ")[-1] == member and len(by) == len(rs) and all(set(r) == {"Property", "Kind", "Current", "Allowed values"} and r["Property"] and r["Kind"] for r in rs)
            and by["name"]["Current"] == name and by["synonym"]["Current"].split("=")[-1] == syn and by["type"]["Current"] == NUMBER and len(allowed) > 1
            and all(r["Current"] in r["Allowed values"].split(", ") for r in rs if r["Kind"] == "ENUM") and all(len(set(x)) == len(x) > 1 for x in allowed)
            and all(r["Current"] in YES for r in rs if r["Kind"] == "BOOLEAN") and noted <= set(by) and by["indexing"]["Current"] == "DontIndex"
            and all(len({bool(r["Allowed values"]) for r in rs if r["Kind"] == k}) == 1 for k in {r["Kind"] for r in rs}))


def rights() -> list[tuple]:
    """Rights the fixture's role sets, from its Rights.xml: (object, right, allowed, the condition of its restriction or None)."""
    xml = str(m.BY_NAME["Role", "Менеджер"].extra["Ext/Rights.xml"])
    return [(o, r, v == "true", (re.findall(r"<condition>(.*?)</condition>", more) + [None])[0]) for o, body in re.findall(r"<object><name>(.*?)</name>(.*?)</object>", xml)
            for r, v, more in re.findall(r"<right><name>(\w+)</name><value>(\w+)</value>(.*?)</right>", body)]


def rights_in_english(a: Answer, b: Answer) -> bool:
    """The role card of the default answer but for the names of the rights."""
    (ma, mb), (ra, rb) = ([dict(tables(x))[h] for x in (a, b)] for h in ("Rights matrix", "Row-level security (RLS)"))
    allowed, key = {x[:2]: x[2] for x in rights()}, lambda r: (r["Object"], r["Right"])  # noqa: E731
    return (exactly(masked(a, Right=bool), masked(b, Right=bool)) and sorted(map(key, ma)) == sorted(allowed) and all((r["Value"] == ma[0]["Value"]) == (allowed[key(r)] == allowed[key(ma[0])]) for r in ma)
            and sorted((*key(r), r["Condition"]) for r in ra) == sorted((o, r, c) for o, r, _, c in rights() if c) and all(x["Right"] != y["Right"] for x, y in zip(ma + ra, mb + rb))
            and outline(a) == outline(b) and stated(a) == stated(b) == [len({x[0] for x in rights()})] and fields(a).get("Origin") == "core")


def rights_after(a: Answer, b: Answer, skip: int) -> bool:
    """The role card with the matrix rows of the objects after the first `skip` ones, a page that drops objects and keeps some; the count line states the objects and the window."""
    whole = dict(tables(b))["Rights matrix"]
    objects = list(dict.fromkeys(r["Object"] for r in whole))
    want = [(h, [r for r in rs if r["Object"] in objects[skip:]] if h == "Rights matrix" else rs) for h, rs in tables(b)]
    return (0 < skip < len(objects) and exactly(tables(a), want) and columns(a) == columns(b) and sorted((r["Object"], r["Value"] == whole[0]["Value"]) for r in whole) == sorted((x[0], x[2] == rights()[0][2]) for x in rights())
            and outline(a) == outline(b) and stated(a) == notice(len(objects), skip, len(objects) - skip) and stated(b) == [len(objects)] and fields(a).get("Origin") == "core")


def controlled_properties(a: Answer, b: Answer) -> bool:
    """Controlled properties of the extension's configuration."""
    rs, xml = one(a), m.configuration_xml([], [], m.EXT_CONF, m.EXT_MORE)
    in_xml = lambda r: re.findall(f"<{r['Property'][:1].upper()}{r['Property'][1:]}>(?:Version)?(.*?)</", xml) == [r["Base"].replace(".", "_")]  # noqa: E731
    return (sorted(r["Property"] for r in rs) == ["compatibilityMode", "defaultRunMode", "modalityUseMode"] and all(set(r) == {"Object", "Property", "Controlled", "Base", "Status"} and r["Object"] == "Configuration" and r["Controlled"].split(": ")[-1] == r["Base"]
                                                                  and r["Status"] == "MATCH" and in_xml(r) for r in rs)
            and stated(a) == [0, 0, 1] and len(outline(a)) == 1 and not [r for _, x in tables(b) for r in x if "Controlled" in r])


def xdto_page(a: Answer, b: Answer, offset: int, limit: int | None) -> bool:
    """A page of the properties of the XDTO type: the slice of the whole list (which is the fixture's) and the page notice."""
    whole = one(b)
    shown = len(whole[offset:None if limit is None else offset + limit])
    return (sliced(one(a), whole, offset, limit) and [(r["Name"], r["Type"].split(" ")[0]) for r in whole] == XDTO_PROPERTIES
            and frame(a, b, notice(len(whole), offset, shown)) and stated(b) == [len(whole)])


def pictures(a: Answer, b: Answer, en: str = "") -> bool:
    """The list of common pictures: one section per picture of the fixture, named with its synonym (the one of the second language with `en`), with the one variant row of its file as in b."""
    pics, ts = [(o.name, o.syn + en) for o in m.OBJECTS if o.kind == "CommonPicture"], tables(a)
    return ([rs for _, rs in ts] == [rs for _, rs in tables(b)] and [re.fullmatch(r"(\S+) \((.*)\)", h).groups() for h, _ in ts] == pics and outline(a)[0] == outline(b)[0] and len(outline(a)) == len(outline(b)) == 1 + len(pics)
            and stated(a) == stated(b) == [len(pics)] and all(len(rs) == 1 and rs[0]["Name"] == "Picture.png" and int(rs[0]["Size"]) == len(m.PNG) for _, rs in ts))


def inventory(a: Answer) -> bool:
    """The inventory of the picture: one record of a PNG variant named as the fixture's file, of the size of that file."""
    vs = a.d["variants"]
    return a.d.get("success") is True and vs == [VARIANT]


def picture(a: Answer, b: Answer) -> bool:
    """The selected variant: a PNG that decodes to the fixture's pixels, its record whole and its size the size of these bytes; the rest is b's inventory."""
    data = png(a)
    return (inventory(a) and same_but(a, b, added=("selected",)) and pixels(data) == PIXELS
            and exactly([{k: v for k, v in a.d["selected"].items() if k != "pngBase64"}], [{"name": "Picture.png", "contentType": "image/png", "sizeBytes": len(data)}]))


def tagged(a: Answer, shown: int | None = None, whole: Answer | None = None) -> bool:
    """Objects of the tag from the fixture."""
    total, rs = len(TAG["objects"]), one(a)
    listed, rest = [r for r in rs if r["#"].isdigit()], [r for r in rs if not r["#"].isdigit()]
    want = [{"#": str(i), "Object FQN": f} for i, f in enumerate(TAG["objects"], 1)]
    facts = {"Color": TAG["color"], "Description": TAG["description"], "Objects count": str(total)}
    ok = outline(a)[1:] == ["Tag: " + TAG["name"]] and {k: v for k, v in fields(a).items() if k in facts} == facts and len([x for x in content(a) if x.startswith("- ")]) == 3 and all(set(r) == {"#", "Object FQN"} for r in rs)
    if shown is None:
        return ok and exactly(rs, want) and stated(a) == [total, total, 1]
    return (ok and sliced(listed, one(whole), 0, shown) and rs[:shown] == listed and len(rest) == 1 and ints(rest[0]["Object FQN"]) == [total - shown]
            and stated(a) == [total, total, 1, shown] and exactly(one(whole), want))


def valid_package(a: Answer, fqn: str) -> bool:
    """The verdict on the package, named by its English full name."""
    verdict = re.fullmatch(r"\*\*(.+?)\*\*.*", a.text.splitlines()[0])
    pairs = [x.split(": ", 1) for x in content(a)[1:] if ": " in x]
    said = dict(pairs)
    return (bool(verdict) and len(pairs) == len(said) == 2 and sum(x.startswith("**") for x in content(a)) == 1 and inline([verdict[1]]) == [fqn] and re.findall(r"[\w-]+", verdict[1].split("`")[-1])[-1:] == ["valid"] and "not" not in verdict[1].split()  # type: ignore[index]
            and not tables(a) and not blocks(a) and stated(a) == [] and said.get("Project", "").strip("*") == DEMO and said.get("Objects filter") == fqn and len(outline(a)) == 1)


# --- the fixture: references and calls ---

CALL_LINES = [2, 6, 7, lineof(m.M_CALLS, "цены.ПЕРЕ")]


def title(a: Answer) -> list[str]:
    """Words of the first heading: the object, the module type and the method an answer is about close it."""
    return [w for w in re.split(r"[\s:]+", heads(a.t)[0][1]) if w]


def refs(a: Answer) -> dict[str, Any]:
    """A find_references answer as data."""
    parts = a.t.split("\n### ")
    out: dict[str, Any] = {"object": title(a)[-1], "meta": [x[2:].split(" - ") for x in parts[0].splitlines() if x.startswith("- ")], "code": [], "other": []}
    for p in parts[1:]:
        items = [x[2:] for x in p.splitlines() if x.startswith("- ")]
        hits = [re.fullmatch(r"(.+?) \[(\D*\d+(?:; \D*\d+)*)\]", x) for x in items]
        if items and all(hits):
            out["code"] += [[h[1], k] for h in hits for k in ints(h[2])]  # type: ignore[index]
        else:
            out["other"].append(items)
    return out


def references(a: Answer) -> bool:
    """The references to the module Цены."""
    f = refs(a)
    return (f["object"] == PRICES and [x[0] for x in f["meta"]] == [PRICES, "Configuration"] and all(len(x) == 3 and all(x) for x in f["meta"])
            and f["code"] == [[CALLS + " Module", x] for x in CALL_LINES] and f["other"] == [] and stated(a, True) == [len(f["meta"]) + len(f["code"])])


def references_page(a: Answer, b: Answer) -> bool:
    """Three references, each a reference of the whole answer and none twice."""
    fa, fb = refs(a), refs(b)
    shown, whole = fa["meta"] + fa["code"], fb["meta"] + fb["code"]
    return (fa["object"] == fb["object"] and len(shown) == 3 < len(whole) == n(b) and part(shown, whole) and fa["other"] == fb["other"] and not exactly(shown[:1] * 3, shown, False)
            and set(ints(next(iter(fields(a).values())))) == {3} and counters(b)[0] not in counters(a) and n(b) not in stated(a, True) and len({json.dumps(x) for x in shown}) == 3)


def references_scope(a: Answer, b: Answer) -> bool:
    """The metadata rows of the whole answer, all of them and nothing from code; the count is the number of rows."""
    fa, fb = refs(a), refs(b)
    return (fa["object"] == fb["object"] and where(fa["meta"] + fa["code"], fb["meta"] + fb["code"], lambda r: r in fb["meta"]) and fa["other"] == fb["other"]
            and stated(a, True) == [len(fa["meta"])] and stated(b, True)[:1] == [len(fb["meta"]) + len(fb["code"])] and counters(b)[0] not in counters(a)
            and not [x for x in content(a) if re.search(r" \[\D*\d+(?:; \D*\d+)*\]$", x)])  # the count is not the total of b, and no code reference is anywhere


def call(text: str, line: int, name: str) -> str:
    """The call of `name` on a 1-based line of a module text, whole: with its qualifier and arguments."""
    src = lines_of(text)[line - 1]
    start = re.search(r"[\w.]*\b" + re.escape(name) + r"\(", src, re.I)
    depth, at = 0, start.end() - 1  # type: ignore[union-attr]
    while True:
        depth += {"(": 1, ")": -1}.get(src[at], 0)
        at += 1
        if not depth:
            return src[start.start():at]  # type: ignore[union-attr]


def caller(i: int, fqn: str, kind: str, text: str, line: int, name: str, context: str = "-") -> Row:
    """A row of a callers table known from a module text: who calls `name` on the line."""
    return {"#": str(i), "fqn": fqn, "moduleType": kind, "Method": method_of(text, line=line)["name"], "Line": str(line), "Call Code": call(text, line, name), "Context": context}


def callee(i: int, text: str, line: int, name: str) -> Row:
    """A row of a callees table known from a module text: the call of `name` on the line."""
    return {"#": str(i), "Called Method": name, "Line": str(line), "Call Code": call(text, line, name), "Context": "-"}


def link(level: int, fqn: str, kind: str, text: str, piece: str, via: list[str] | None = None, edge: bool = False) -> list[Any]:
    """A row of a transitive callers table: the method that holds the piece calls the row `via`; edge: the row is at the depth limit."""
    line = lineof(text, piece)
    return [str(level), fqn, kind, method_of(text, line=line)["name"], str(line), via, edge]


def chain(a: Answer) -> list[list[Any]]:
    """Rows of a transitive callers table with 'Via #' replaced by the row it points at and the flag read as yes or no."""
    rs = one(a)
    by = {r["#"]: [r["fqn"], r["moduleType"], r["Method"]] for r in rs}
    dash = Counter(r["Via #"] for r in rs if r["Level"] == "1").most_common(1)[0][0]  # level 1 has no row to point at
    return [[r["Level"], *by[r["#"]], r["Line"], None if r["Via #"] == dash else by[r["Via #"]], r["Flags"] not in (dash, "")] for r in rs]


PRICE_CALLERS = [caller(i + 1, CALLS, "Module", m.M_CALLS, x, "Пересчитать") for i, x in enumerate(CALL_LINES)]
# the call of ОкруглитьСумму in ПередатьДанные sits in a loop and in a try block, the fixture is written so
ROUND_CALLERS = [caller(1, COMMON, "Module", m.M_COMMON, lineof(m.M_COMMON, "ОкруглитьСумму(Пара"), "ОкруглитьСумму", "loop, try"),
                 caller(2, ORDERS, "Module", m.M_ORDERS, lineof(m.M_ORDERS, "ОбщегоНазначения.ОкруглитьСумму"), "ОкруглитьСумму")]
# calls of Пересчитать whose receiver is not the module itself: a variable set from a call and a parameter named like the module
PRICE_UNRESOLVED = [{"fqn": CALLS, "moduleType": "Module", "Method": method_of(m.M_CALLS, line=x)["name"], "Line": str(x), "Receiver set by": y}
                    for x, y in ((lineof(m.M_CALLS, "МодульЦен.Пересчитать"), re.search(r"МодульЦен = (.+);", m.M_CALLS)[1]), (lineof(m.M_CALLS, "ОдноимённыйПараметр(Цены)") + 1, "-"))]  # type: ignore[index]
ROUND_TAKEN = [EXT, *reversed(re.search(r'(&\w+)\("ОкруглитьСумму"\)\n\w+ (\w+)\(', m.M_EXT).groups())]  # the extension, its method and the annotation  # type: ignore[union-attr]
POSTING_CALLEES = [callee(1, OBJECT_MODULE, 2, "ОбработатьЗаказ"), callee(2, OBJECT_MODULE, 3, "Записать")]
TWICE_CALLEES = [callee(1, m.M_CALLS, 6, "Пересчитать"), callee(2, m.M_CALLS, 7, "Пересчитать"), callee(3, m.M_CALLS, 7, "ТекущаяДата")]
_L1 = [link(1, COMMON, "Module", m.M_COMMON, "ОкруглитьСумму(Пара"), link(1, ORDERS, "Module", m.M_ORDERS, "ОбщегоНазначения.ОкруглитьСумму")]
_L2 = [link(2, ORDERS, "Module", m.M_ORDERS, "РассчитатьСумму(Строка", _L1[1][1:4]), link(2, ORDERS, "Module", m.M_ORDERS, "ОбщегоНазначения.ПередатьДанные", _L1[0][1:4])]
ROUND_CHAIN = _L1 + _L2 + [link(3, ORDERS, "Module", m.M_ORDERS, "ОбработатьЗаказ(Источник", _L2[0][1:4], True), link(3, ORDER, "ObjectModule", OBJECT_MODULE, "РаботаСЗаказами.ОбработатьЗаказ", _L2[0][1:4], True)]


def callers(a: Answer, want: list[Row], about: list[str], unresolved: list[Row] = [], notes: list[list[str]] = []) -> bool:
    """A callers answer about this method."""
    return (title(a)[-3:] == about and [rs for _, rs in tables(a)] == [x for x in (want, unresolved) if x] and stated(a, True) == [len(x) for x in (want, unresolved) if x]
            and [inline([q]) for q in quotes(a)] == notes)


def callees(a: Answer, want: list[Row], about: list[str]) -> bool:
    """A callees answer about this method: one table with exactly the calls of the method, the total calls found their number."""
    return title(a)[-3:] == about and one(a) == want and stated(a, True) == ints(fields(a)["Total calls found"]) == [len(want)]


def callers_chain(a: Answer, b: Answer) -> bool:
    """Depth 3: the chain of callers the fixture gives, numbered in sequence, every row tied to the row it was reached through."""
    rs = one(a)
    depth = [[ints(k), v.strip()] for line in prose(a) for k, v in re.findall(r"\*\*([^*]+):\*\*([^*]*)", line) if ints(k)]
    place = lambda r: [r["fqn"], r["moduleType"], r["Method"], r["Line"]]  # noqa: E731
    return (title(a)[-3:] == title(b)[-3:] == [COMMON, "Module", "ОкруглитьСумму"] and [r["#"] for r in rs] == [str(i + 1) for i in range(len(rs))] and exactly(chain(a), ROUND_CHAIN, ordered=False)
            and stated(a, True) == [3, len(rs), sum(r[-1] for r in ROUND_CHAIN)] and len({r["Flags"] for r in rs}) == 2 and depth == [[[3], "yes"]] and quotes(a) == quotes(b) and one(b) == ROUND_CALLERS
            and [place(r) for r in rs if r["Level"] == "1"] == [place(r) for r in one(b)])


def callers_page(a: Answer, b: Answer) -> bool:
    """The first caller of the whole table; every counter of the whole answer is kept, and what the page adds is the page size or the total."""
    fa, fb, whole = stated(a, True), stated(b, True), one(b, 0)
    return (title(a) == title(b) and whole == PRICE_CALLERS and sliced(one(a, 0), whole, 0, 1) and tables(a)[1:] == tables(b)[1:] and quotes(a) == quotes(b)
            and fb[:1] == [len(whole)] and fa == fb[:1] + [1, len(whole)] + fb[1:])


def marked(a: Answer, b: Answer, prefix: str) -> bool:
    """The table of the answer without the prefix, row by row; a row of the prefix marked by a word that is not a no."""
    ra, rb = one(a), one(b)
    off, hit = {r["ExtAPI"] for r in rb}, [y["Qualifier"].startswith(prefix) for y in rb]
    return (title(a) == title(b) and stated(a, True) == stated(b, True) == [len(rb)] and len(ra) == len(rb) and len(off) == 1 and any(hit) and not all(hit)
            and all({**x, "ExtAPI": ""} == {**y, "ExtAPI": ""} and (x["ExtAPI"].lower() not in {"", "-", "no", "false", "0", *map(str.lower, off)} if h else x["ExtAPI"] == y["ExtAPI"]) for x, y, h in zip(ra, rb, hit)))


def passed(text: str, piece: str, qualifier: str, arg: str, keys: list[str]) -> dict[str, Any]:
    """A record of get_outgoing_structures known from a module text: the variable `arg` goes into a call of another module."""
    line = lineof(text, piece)
    return {"qualifier": qualifier, "method": method_of(text, line=line)["name"], "line": line, "arg": arg, "keys": keys}


def structures(found: list[dict[str, Any]], truncated: bool = False) -> dict[str, Any]:
    """The whole answer of get_outgoing_structures with these records."""
    return {"success": True, "structureCount": len(found), "structures": found, "truncated": truncated}


ORDER_STRUCTURES = structures([passed(m.M_ORDERS, "ОбщегоНазначения.ОкруглитьСумму", "ОбщегоНазначения", "Сумма", []), passed(m.M_ORDERS, "ОбщегоНазначения.ПередатьДанные", "ОбщегоНазначения", "Данные", ["Дата", "Сумма"]), passed(m.M_ORDERS, "Сложный.EnglishName", "Сложный", "Данные", ["Дата", "Сумма"])])
POSTING_STRUCTURES = structures([passed(OBJECT_MODULE, "РаботаСЗаказами.ОбработатьЗаказ", "РаботаСЗаказами", "ЭтотОбъект", [])])


# --- the fixture: definitions, symbols, content assist ---

def defined(a: Answer, fqn: str, kind: str, text: str, name: str, source: bool = True, **more: str) -> bool:
    """A go_to_definition answer about a method."""
    keys, src = method_parts(text, name)
    head = {**{k: v for k, v in keys.items() if k != "declarationLine"}, "totalLines": str(len(lines_of(text)))}
    return (front(a) == {"projectName": DEMO, "fqn": fqn, "moduleType": kind, **head, **more}
            and blocks(a, True) == ([src] if source else []) and not after(a))


def members(text: str, fqn: str) -> list[dict[str, str]]:
    """Proposals content assist gives after 'Module.' for a common module."""
    out = [f"ЭтотОбъект : <{fqn}> ~ {fqn}"]
    for x, args in zip(bsltext.methods(text), declared(text)):
        args = [] if args == "-" else args.split(", ")
        must = next((i for i, p in enumerate(args) if "=" in p), len(args))
        out += [f"{x['name']}({', '.join(x['params'][:k])}) ~ {fqn}" for k in range(must, len(args) + 1) if x["export"]]
    return [{"displayString": x} for x in sorted(out)]


def assist(fqn: str, kind: str, line: int, column: int, text: str, module: str) -> dict[str, Any]:
    """The whole answer of get_content_assist after 'Module.' at this place: the members of that module, nothing filtered or skipped."""
    ps = members(text, module)
    return {"success": True, "fqn": fqn, "moduleType": kind, "line": line, "column": column, "proposals": ps, "returnedProposals": len(ps), "totalProposals": len(ps), "filteredOut": 0, "skipped": 0}


PRICE_ASSIST, ORDER_ASSIST = assist(CALLS, "Module", 2, 7, m.M_PRICES, PRICES), assist(ORDER, "ObjectModule", 2, 18, m.M_ORDERS, ORDERS)
# the comment of Цены.Пересчитать: description, parameter (name, type, text), returned value (type, text)
DOC = re.search(r"// (.+)\n//\n// Параметры:\n//   (\w+) - (\w+) - (.+)\n//\n// Возвращаемое значение:\n//   (\w+) - (.+)\n", m.M_PRICES).groups()  # type: ignore[union-attr]
TYPE_EN = {"Число": "Number", "Дата": "Date"}
CONTEXT = "[Server, mobile application (server), mobile standalone server, external connection]"  # where a fixture common module runs: Server and ExternalConnection on, no client


def symbol(a: Answer, alone: bool = True) -> tuple[str, ...]:
    """The first line of a symbol description as a record: kind, type, signature; the contexts of the module and a footnote for a '*' of the first line close it, nothing else when alone."""
    ls = [plain(x).strip() for x in after(a)]
    notes = ls[-1:] if "*" in ls[0] else []
    if not (all(x.startswith("* ") for x in notes) and ls[-1 - len(notes)] == CONTEXT and (not alone or len(ls) == 2 + len(notes))):
        raise ValueError("not a symbol of a fixture common module")
    return re.fullmatch(r"(\w+) <(.*?)>\*? (.+?)\*?", ls[0]).groups()  # type: ignore[union-attr]


def described(a: Answer) -> bool:
    """The description of Цены.Пересчитать."""
    text, arg, kind, about, back, result = DOC
    ls = [plain(x).strip() for x in after(a)]
    args = [re.fullmatch(r"\[(\w+)\] <(.*?)> \W+ (.+)", x) for x in ls[1:]]
    return (symbol(a, False) == ("Function", TYPE_EN[back], f"Пересчитать([{arg}])") and ls.count(text) == 1 and [x.groups() for x in args if x] == [(arg, TYPE_EN[kind], about)]
            and [x.split(": ", 1)[1] for x in ls[1:] if ": " in x and not x.startswith("[")] == [result])


def property_table(a: Answer) -> dict[str, str]:
    """A Property | Value table as a dict; a repeated property or an empty value is an error."""
    rs = one(a)
    out = {r["Property"].strip("*"): r["Value"] for r in rs}
    if len(out) != len(rs) or not all(out.values()):
        raise ValueError("a property is repeated or empty")
    return out


def at(a: Answer, fqn: str, kind: str, line: int, column: int) -> bool:
    """The header of a get_symbol_info answer names exactly this place."""
    return front(a) == {"projectName": DEMO, "fqn": fqn, "moduleType": kind, "line": str(line), "column": str(column)}


def other_place(a: Answer, line: int, column: int, own: list[str]) -> bool:
    """Proposals of another place of the module Запуск."""
    d, ps = a.d, a.d["proposals"]
    shown = [p.get("displayString") for p in ps]
    typed = re.search(r"\w*$", lines_of(m.M_CALLS)[line - 1][:column - 1])[0].lower()  # type: ignore[index]

    def fits(text: str) -> bool:
        rest = iter(re.split(r"[( :]", text)[0].lower())
        return all(ch in rest for ch in typed)
    return (holds(d, {"success": True, "fqn": CALLS, "moduleType": "Module", "line": line, "column": column, "filteredOut": 0, "skipped": 0})
            and all(isinstance(p, dict) and isinstance(p.get("displayString"), str) and p["displayString"].strip() for p in ps) and len(set(shown)) == len(shown)
            and shown == sorted(shown, key=lambda x: (x.upper().lower(), x)) and d["returnedProposals"] == len(ps) and type(d["totalProposals"]) is int and d["totalProposals"] >= len(ps)
            and all(fits(x) for x in shown) and all(shown.count(x) == 1 for x in own) and not set(shown) & {p["displayString"] for p in PRICE_ASSIST["proposals"]})


def documented(a: Answer, b: Answer) -> bool:
    """The answer without the parameter, proposal by proposal, plus descriptions."""
    ps = a.d["proposals"]
    docs = [(p["displayString"], p["documentation"]) for p in ps if "documentation" in p]

    def fits(shown: str, doc: Any) -> bool:
        kind = re.search(r" : <(\w+)", shown)
        return isinstance(doc, str) and bool(re.search(r"\w\w+\s+\w\w+", doc)) and (not kind or kind[1] in re.findall(r"<(\w+)>", plain(doc).splitlines()[0]))
    return (holds(b.d, PRICE_ASSIST) and {**a.d, "proposals": [{k: v for k, v in p.items() if k != "documentation"} for p in ps]} == b.d
            and bool(docs) and all(fits(*x) for x in docs) and not any("documentation" in p for p in b.d["proposals"]))


# --- the fixture: queries ---

def verdict(d: dict[str, Any], errors: int = 0) -> bool:
    """A complete query verdict whose flags and counters agree."""
    by = Counter(i["severity"] for i in d["issues"])
    return (holds(d, {"valid": errors == 0, "validationState": "INVALID" if errors else "VALID", "validationComplete": True, "unresolvedSources": [],
                      "errorCount": by["ERROR"], "warningCount": by["WARNING"], "infoCount": by["INFO"]})
            and by["ERROR"] == errors and len(d["issues"]) == by["ERROR"] + by["WARNING"] + by["INFO"] and re.findall(r"'([^']*)'", d["validationScope"]) == [DEMO])


def sources(d: dict[str, Any], query: str, table_name: str, catalog: str = "") -> bool:
    """The one source of the query, resolved, at its place in the text."""
    ss = d["sources"]
    if not (holds(ss, [{"source": table_name, "resolution": "RESOLVED", "offset": query.index(table_name)}]) and isinstance(ss[0].get("dbView", "-"), str) and ss[0].get("dbView", "-")):
        return False
    if not catalog:
        return "availableFields" not in ss[0]
    o, full, got = m.BY_NAME["Catalog", catalog], "Catalog." + catalog, ss[0]["availableFields"]
    own = [{"name": x, "nameRu": x} for x in [x[0] for x in o.attrs + o.tabs] + [x.name for x in m.OBJECTS if x.kind == "CommonAttribute" and full in x.props]]
    own += [{"name": full + ".Changes", "nameRu": m.ru_name(full) + ".Изменения"} for x in m.OBJECTS if x.kind == "ExchangePlan" and full in str(x.extra.get("Ext/Content.xml"))]
    return (part(own, got) and len({f["name"] for f in got}) == len(got) > len(own)
            and all(set(f) == {"name", "nameRu"} and re.fullmatch(r"[A-Za-z]+", f["name"]) and re.fullmatch(r"[А-Яа-яЁё]+", f["nameRu"]) for f in got if f not in own))


def bad_field(a: Answer) -> bool:
    """The verdict on the query with the field НетТакого."""
    at_, issues = BAD_QUERY.index("НетТакого"), a.d["issues"]
    return (holds(a.d, {"success": True, "dcsMode": False}) and verdict(a.d, 1) and holds(issues, [{"severity": "ERROR", "origin": "validator", "line": 1, "column": at_ + 1, "offset": at_}])
            and re.findall(r"'([^']*)'", issues[0]["message"]) == ["К.НетТакого"] and sources(a.d, BAD_QUERY, "Справочник.Контрагенты", "Контрагенты"))


def module_queries(d: dict[str, Any], fqn: str, kind: str, text: str, method: str = "") -> bool:
    """The answer about the query literals of a module (of one method when named): each with its method, line and column, valid, read with its line breaks, its source resolved at its place."""
    found = [(x.start(), "\n".join(re.sub(r"^\s*\|", "", y) for y in x[1].split("\n"))) for x in re.finditer(r'"(ВЫБРАТЬ[^"]*)"', text)]
    found = [(at_, q, method_of(text, line=text[:at_].count("\n") + 1)["name"]) for at_, q in found]
    want = [{"method": name, "line": text[:at_].count("\n") + 1, "column": at_ - text.rfind("\n", 0, at_), "dcsMode": False, "issues": []} for at_, q, name in found if not method or name == method]
    return (holds(d, {"success": True, "fqn": fqn, "moduleType": kind, "foundCount": len(want), "skippedCount": 0, "skipped": [], "dcsMode": False, "queries": want}) and 0 < len(want) < len(found) + (not method)
            and all(verdict(got) and sources(got, q, re.search(r"ИЗ\s+(\S+)", q)[1]) for got, (_, q, name) in zip(d["queries"], [x for x in found if not method or x[2] == method])))  # type: ignore[index]


# --- the fixture: forms and templates ---

SHOWN = ("InputField", "CheckBoxField", "LabelField", "Table", "Button", "LabelDecoration")  # elements of the fixture's forms a whole layout cannot miss
LANGUAGES = [re.search(r"<LanguageCode>(\w+)<", o.props)[1] for o in m.OBJECTS if o.kind == "Language"]  # type: ignore[index]  (codes of the fixture's languages, the default one first)
LISTS = ("areas", "cells", "merges", "drawings")


def snapshot(a: Answer) -> tuple[dict[str, str], list[dict[str, Any]], list[int]]:
    """A layout snapshot as data."""
    doc, _, tail = a.text.partition("\n---\n")
    top: dict[str, str] = {}
    nodes: list[dict[str, Any]] = []
    owner: dict[int, str] = {}
    open_: list[tuple[int, int]] = []  # (indent of the keys of a node, its index), the innermost last
    for line in doc.splitlines():
        s = line.strip()
        if not s:
            continue
        indent = len(line) - len(line.lstrip(" "))
        owner = {k: v for k, v in owner.items() if k <= indent}
        while open_ and open_[-1][0] > indent:
            open_.pop()
        if s.startswith("- "):
            s, indent = s[2:], indent + 2
            if owner.get(indent - 2) in ("elements:", "children:"):
                nodes.append({"depth": len(open_), "parent": open_[-1][1] if open_ else None, "name": None, "kind": None, "title": None})
                open_.append((indent, len(nodes) - 1))
        owner[indent] = s
        hit = re.match(r"(\w+): ?(.*)", s)
        if not hit:
            continue
        value = hit[2][1:-1].replace("''", "'") if re.fullmatch(r"'.*'", hit[2]) else hit[2]
        if indent == 0:
            top[hit[1]] = value
        if open_ and indent == open_[-1][0] and hit[1] in ("name", "formEntityType"):
            nodes[open_[-1][1]]["name" if hit[1] == "name" else "kind"] = value
        if open_ and indent == open_[-1][0] + 2 and owner.get(indent - 2) == "properties:" and hit[1] == "title":
            nodes[open_[-1][1]]["title"] = value
    return top, nodes, ints(tail)


def form_items(xml: str) -> dict[str, dict[str, Any]]:
    """Named elements of a fixture form in document order: the tag, the nearest named element around it, the titles the form gives it by language code and the attribute it shows; the form itself under ''."""
    out: dict[str, dict[str, Any]] = {}
    form, core = "{http://v8.1c.ru/8.3/xcf/logform}", "{http://v8.1c.ru/8.1/data/core}"
    said = lambda e: {x.findtext(core + "lang"): x.findtext(core + "content") for x in e.findall(f"{form}Title/{core}item")}  # noqa: E731

    def walk(e: ET.Element, parent: str | None) -> None:
        tag, name = e.tag.rsplit("}", 1)[-1], e.get("name")
        if name and tag not in ("Event", "Attribute", "Column", "Command"):
            out[name] = {"tag": tag, "parent": parent, "title": said(e), "shows": (e.findtext(form + "DataPath") or "").rsplit(".", 1)[-1]}
            parent = name
        if tag not in ("Attributes", "Commands"):
            for x in e:
                walk(x, parent)
    root = ET.fromstring(xml.encode("utf-8"))
    walk(root, None)
    out[""] = {"tag": "Form", "parent": None, "title": said(root)}
    return out


def layout(a: Answer, mode: str, xml: str = m.FORM_DOC) -> bool:
    """A snapshot of the document form in this mode, drawn in the language its form element states, a language of the fixture; in one of them where it states none."""
    said = re.search(r"^ +languageCode: (\S+)$", a.text, re.M)
    langs = [said[1]] if said else LANGUAGES
    return set(langs) <= set(LANGUAGES) and any(layout_in(a, mode, xml, lang) for lang in langs)


def layout_in(a: Answer, mode: str, xml: str, lang: str) -> bool:
    """A snapshot of the form drawn in this language: a title is the one the form gives in it; where the form gives it in another language only, the form has none and a field is titled by the attribute it shows, which the fixture gives no synonym in that language."""
    top, nodes, cut = snapshot(a)
    items = form_items(xml)
    form, order, count = items.pop(""), list(items), int(top["elementCount"])
    whole = not cut and count == len(nodes)
    clipped = len(cut) >= 2 and len(nodes) < count and cut[0] * 0.9 <= len(a.text) <= cut[0] < cut[1]
    if not (holds(top, {"success": "true", "projectName": DEMO, "fqn": FORM, "mode": mode}) and (whole or clipped) and 0 <= int(top["elementsWithBounds"]) <= count):
        return False
    if not nodes:
        return count == 0
    mine, kinds = [x for x in nodes if x["name"] in items], {}
    seen = [x["name"] for i, x in enumerate(mine) if i == 0 or x["name"] != mine[i - 1]["name"]]

    def around(x: dict[str, Any]) -> str | None:
        """The nearest element of the form above a node, other than the node's own element."""
        own = x["name"]
        while x["parent"] is not None:
            x = nodes[x["parent"]]
            if x["name"] in items and x["name"] != own:
                return x["name"]
        return None
    for x in mine:
        item = items[x["name"]]
        word = re.search(r"(Group|Field)$|$", item["tag"])[0]  # type: ignore[index]
        if around(x) != item["parent"] or not x["kind"].endswith(word or x["kind"]) or kinds.setdefault(item["tag"], x["kind"]) != x["kind"] or (item["title"] and x["title"] not in ("", None, item["title"].get(lang, item["shows"]))):
            return False
    at_ = iter(order)
    titled = [k for k in seen[:None if whole else -1] if items[k]["title"].get(lang)]
    return (all(x in at_ for x in seen) and len(set(seen)) == len(seen) and seen[:2] == order[:2] and (clipped or {k for k, v in items.items() if v["tag"] in SHOWN} <= set(seen))
            and all(any(x["title"] == items[k]["title"][lang] for x in mine if x["name"] == k) for k in titled)
            and [nodes[0]["depth"], nodes[0]["name"], nodes[0]["title"]] == [0, None, form["title"].get(lang, "")] and bool(nodes[0]["kind"]) and all(x["depth"] > 0 for x in nodes[1:]))


def sheet() -> dict[str, Any]:
    """The print template of the fixture as template_content reads it whole: areas and cells from the XML of the fixture."""
    ns = {"s": "http://v8.1c.ru/8.2/data/spreadsheet", "v8": "http://v8.1c.ru/8.1/data/core"}
    doc = ET.fromstring(m.SHEET.encode("utf-8"))
    said = lambda e, path: e.findtext(path, namespaces=ns)  # noqa: E731
    cells_ = []
    for item in doc.findall("s:rowsItem", ns):
        for i, c in enumerate(item.findall("s:row/s:c/s:c", ns)):
            name = said(c, "s:parameter")
            cells_.append({"row": int(said(item, "s:index")), "col": i, **({"type": "parameter", "parameter": name} if name else
                                                                         {"type": "text", "text": said(c, "s:tl/v8:item/v8:content"), "language": said(doc, "s:languageSettings/s:currentLanguage")})})
    areas = [{"type": said(x, "s:area/s:type").lower(), "fromRow": int(said(x, "s:area/s:beginRow")), "toRow": int(said(x, "s:area/s:endRow")), "name": said(x, "s:name")} for x in doc.findall("s:namedItem", ns)]
    return {"success": True, "fqn": PRINT, "method": "read", "template": {"areas": areas, "cells": cells_, "merges": [], "drawings": [], "offset": 0, "limit": 100}}


def read_whole(d: dict[str, Any]) -> bool:
    """The whole print template: the fixture's areas and cells, nothing cut and no filter."""
    return holds(d, sheet()) and not {"nextOffset", "areaName"} & set(d["template"])


def template_area(a: Answer, b: Answer, name: str) -> bool:
    """The area found by its name in any letter case: the area alone, the cells of its rows alone, its own name echoed."""
    t = b.d["template"]
    area = next(x for x in t["areas"] if x["name"].lower() == name.lower())
    inside = lambda c: area["fromRow"] <= c["row"] <= area["toRow"]  # noqa: E731
    return (read_whole(b.d) and where(a.d["template"]["cells"], t["cells"], inside) and where(a.d["template"]["areas"], t["areas"], lambda x: x == area)
            and a.d == {**b.d, "template": {**t, "areas": [area], "cells": [c for c in t["cells"] if inside(c)], "areaName": area["name"]}})


def template_page(a: Answer, b: Answer, offset: int, limit: int | None) -> bool:
    """A page of the template: every collection of the whole answer cut by the same offset and limit, the offset and limit echoed."""
    t = b.d["template"]
    end = None if limit is None else offset + limit
    want = {**t, **{k: t[k][offset:end] for k in LISTS}, "offset": offset, "limit": t["limit"] if limit is None else limit}
    if end is not None and any(len(t[k]) > end for k in LISTS):
        want["nextOffset"] = end
    return read_whole(b.d) and sliced(a.d["template"]["cells"], t["cells"], offset, limit) and a.d == {**b.d, "template": want}


def help_text(a: Answer, *methods: str) -> bool:
    """The help of template_content."""
    text = a.d["help"]
    items = [x for x in chapter(text, heads(text)[0][1]) if x.startswith("- ")]
    names = inline([x.split(":")[0] for x in items])
    return (holds(a.d, {"success": True, "method": "help"}) and not {"template", "fqn"} & set(a.d) and len(names) == len(items) == len(set(names)) and set(methods) <= set(names)
            and all(re.fullmatch(r"- `\w+`: \S.*", x) for x in items) and set(re.findall(r"method:\s*'(\w+)'", text)) <= set(names) and len(heads(text)) > 1 and len(lines(text)) > len(heads(text)) + len(items))


# --- the fixture: DCS ---

DCS_NS = "{http://v8.1c.ru/8.1/data-composition-system/schema}"


def tree(xml: str) -> tuple:
    """An XML text as data: (tag, attributes, own text, children) of its root."""
    walk = lambda e: (e.tag, sorted(e.attrib.items()), (e.text or "").strip(), [walk(x) for x in e])  # noqa: E731
    return walk(ET.fromstring(xml.encode("utf-8")))


def grown(got: tuple, want: tuple) -> bool:
    """The expected element is in the answer's element whole."""
    rest = iter(got[3])
    return (got[:3] == want[:3] and all(sum(x[0] == t for x in got[3]) == k for t, k in Counter(x[0] for x in want[3]).items())
            and all(any(grown(g, w) for g in rest) for w in want[3]))


def schema_xml(d: dict[str, Any], b: Answer | None = None) -> bool:
    """The whole XML of the fixture schema."""
    return (holds(d, {"success": True, "offset": 0, "hasMore": False, "totalChars": len(d["xml"])}) and "nextOffset" not in d and isinstance(d["hash"], str) and bool(d["hash"])
            and grown(tree(d["xml"]), tree(m.SCHEMA_XML)) and (b is None or d["hash"] == fields(b)["Hash"].strip("`")))


def data_sets(a: Answer) -> bool:
    """The list of data sets of the fixture schema."""
    sets = ET.fromstring(m.SCHEMA_XML.encode("utf-8")).findall(DCS_NS + "dataSet")
    rs, f = one(a), fields(a)
    return (title(a)[-1] == "dataSet" and f["Address"].strip("`") == SCHEMA + "#/dataSets" and stated(a, True) == [ints(f[k])[0] for k in ("Items", "Page items", "Offset")] == [len(rs), len(rs), 0] and len(rs) == len(sets)
            and all([r["Name"], r["Address"], r["Note"]] == [x.findtext(DCS_NS + "name"), f"{SCHEMA}#/dataSets/{x.findtext(DCS_NS + 'name')}", ""]
                    and r["Kind"].endswith(x.get("{http://www.w3.org/2001/XMLSchema-instance}type")) for r, x in zip(rs, sets)) and bool(re.fullmatch(r"[0-9a-f]{8,}", f["Hash"].strip("`"))))


def options(a: Answer) -> bool:
    """The reference of what a write of a DCS field accepts."""
    rs, f = one(a), fields(a)
    kind, member, typ_, values = list(rs[0])
    lists = [[x.strip() for x in r[values].split(",")] for r in rs]
    return (all(len(r) == 4 and all(r.values()) for r in rs) and len({r[member] for r in rs}) == len(rs) and stated(a, True) == [len(rs), 0, len(rs)]
            and all(all(re.fullmatch(r"\w+", x) for x in xs) and len(set(xs)) == len(xs) for xs in lists) and len({r[kind] for r in rs}) < len(rs)
            and [f[x].strip("`") for x in ("Address", "Type", "Configuration language")] == [SCHEMA, "field", "ru"]
            and len({(r[typ_], r[values]) for r in rs}) == len({r[typ_] for r in rs}) == len({r[values] for r in rs}) < len(rs))


def dynamic_list(a: Answer) -> bool:
    """The dynamic list of the list form."""
    addr, form = LIST + ".Attribute.Список", ET.fromstring(m.FORM_LIST.encode("utf-8"))
    query, main = (next(e.text for e in form.iter() if e.tag.endswith("}" + x)) for x in ("QueryText", "MainTable"))
    (_, counts), (_, props) = tables(a)
    values = {r["Property"]: r["Value"] for r in props}
    return (title(a)[-1] == addr and fields(a)["Address"].strip("`") == addr and all(r["Address"].startswith(addr + "#/") and r["Count"].isdigit() and r["Section"] for r in counts)
            and len({r["Address"] for r in counts}) == len({r["Section"] for r in counts}) == len(counts) > 1
            and [r["Count"] for r in counts] == [str(int(r["Address"].endswith("#/listSettings"))) for r in counts]  # the fixture's list declares no field, parameter or setting item: one settings object, all else empty
            and len(values) == len(props) and all(values) and stated(a, True) == [ints(fields(a)[k])[0] for k in ("Aggregate items", "Page items", "Offset")] == [len(props), len(props), 0]
            and holds(values, {"customQuery": "true", "mainTable": main}) and ints(values["queryText"])[:1] == [len(query)] and inline([values["queryText"]]) == [addr + "#/queryText"])  # type: ignore[arg-type]


# --- the fixture: problems ---

MODULE_RU = {"Module": "Модуль", "ObjectModule": "МодульОбъекта"}
PLACES = {m.ru_name(f"{o.kind}.{o.name}") for o in m.OBJECTS}  # the fixture's objects as problem locations name them


def issue(r: Row) -> list[Any]:
    """A problem row as a record: where it is, the check, and the names its description quotes."""
    return [r["Location"], r["fqn"], r["moduleType"], r["Line"], r["Check code"], re.findall(r"'([^']*)'", r["Description"]), r["Fix registered"]]


def error(fqn: str, kind: str, piece: str, check: str, name: str) -> list[Any]:
    """A compile error the fixture has: a name used in a module, at the piece, and not defined there."""
    return [f"{m.ru_name(fqn)}.{MODULE_RU[kind]}", fqn, kind, str(lineof(CODE[f"{fqn} {kind}"], piece)), check, [name], ""]


UNDEFINED = error(TRICKY, "Module", "Подождать(", "undefined-function", "Подождать")
ERRORS = [error(ORDER, "ObjectModule", "РаботаСЗаказами.", "undefined-variable", "РаботаСЗаказами"), UNDEFINED]


def sound(r: Row) -> bool:
    """A problem row that can be a row of this project: of an object of the fixture, or of a module of the fixture (of an object, of its form or command, of the configuration) at a line the module has."""
    home, names = r["Location"].split("."), r["fqn"].split(".")[1::2]  # the names on the address: the object, then its form or command
    if not (r["Description"] and re.fullmatch(r"[a-z][a-z0-9-]*", r["Check code"]) and r["Fix registered"] in ("", "yes")):
        return False
    if not r["fqn"]:
        return r["moduleType"] == r["Line"] == "" and ".".join(home[:2]) in PLACES
    text = CODE.get(f'{r["fqn"]} {r["moduleType"]}')
    own = len(home) == 2 if r["fqn"] == "Configuration" else ".".join(home[:2]) == m.ru_name(".".join(r["fqn"].split(".")[:2])) and home[1::2][:len(names)] == names and len(home) > 2 * len(names)
    if text is None or not own or not r["Line"].isdigit() or not 1 <= int(r["Line"]) <= len(text.splitlines()):
        return False
    line = text.splitlines()[int(r["Line"]) - 1]
    return all(x in line for x in re.findall(r"[\"'](\w+)[\"']", r["Description"]) if re.search(r"\b" + re.escape(x) + r"\b", text))


def pointed(key: str, line: int, at_: int, size: int, description: str) -> bool:
    """The marked place of a problem lies in its line of the module text and is a whole piece of code."""
    text = CODE[key]
    piece, names = text[at_:at_ + size], [x for x in re.findall(r"[\"'](\w+)[\"']", description) if x in text.splitlines()[line - 1]]
    inside = lambda i: 0 < i < len(text) and bool(re.match(r"\w\w", text[i - 1:i + 1]))  # noqa: E731  (a place between two letters of one word)
    return (size > 0 and at_ + size <= len(text) and "\n" not in piece and text[:at_].count("\n") + 1 == line and not inside(at_) and not inside(at_ + size)
            and bool(re.fullmatch(r"[&#]?\w(.*[\w)\"'])?", piece)) and piece.count("(") == piece.count(")") and piece.count('"') % 2 == 0 and (not names or piece in names))


def listed(a: Answer, want: list[list[Any]], whole: Answer) -> bool:
    """A problem list that is exactly these problems, each a whole row of the complete list, counted, with no page marks."""
    rs = one(a)
    return exactly([issue(r) for r in rs], want, ordered=False) and all(sound(r) for r in rs) and part(rs, one(whole)) and stated(a, True) == ints(fields(a)["Found"]) == [len(want)] and quotes(a) == []


def of_object(a: Answer, b: Answer, fqn: str, module: str = "", missing: list[str] = [], whole: bool = False) -> bool:
    """Problems of one object (or of one its module)."""
    place = m.ru_name(fqn)
    if module:
        mine = lambda r: [r["Location"], r["fqn"], r["moduleType"]] == [f"{place}.{MODULE_RU[module]}", fqn, module]  # noqa: E731
    else:
        mine = lambda r: (r["Location"] == place and not r["fqn"] + r["moduleType"] + r["Line"]) or (r["Location"].startswith(place + ".") and r["fqn"] == fqn and bool(r["moduleType"]))  # noqa: E731
    rs = one(a)
    return (all(mine(r) and sound(r) for r in rs) and exactly(rs, [dict(x) for x in dict.fromkeys(tuple(r.items()) for r in rs)])
            and part([r for r in one(b) if mine(r)], rs) and any(not mine(r) for r in one(b)) and (not whole or len(one(b)) == n(b) and exactly(rs, [r for r in one(b) if mine(r)])) and [issue(r) for r in rs].count(UNDEFINED) == 1 and stated(a, True) == ints(fields(a)["Found"]) == [len(rs)]
            and [re.findall(r"[^\W\d]\w*\.\w+", q) for q in quotes(a)] == ([missing] if missing else []))


def by_fqns(a: Answer, b: Answer, fqn: str, missing: str) -> bool:
    """Problems by object addresses, as data."""
    d, ps = a.d, a.d["problems"]
    report = Answer({"result": {"content": [{"type": "text", "text": d["report"]}]}})
    record = lambda p: [p["message"], p["objectPresentation"], p.get("fqn", ""), p.get("moduleType", ""), str(p.get("line", "")), p.get("checkId") or p["checkCode"]]  # noqa: E731
    return (holds(d, {"success": True, "objectsResolved": [fqn], "objectsNotFound": [missing], "objectsUnsupported": [], "problemsFound": len(ps), "problemsTotal": len(ps), "hasMore": False, "nextOffset": len(ps)})
            and of_object(report, b, fqn, missing=[missing]) and [record(p) for p in ps] == [[r["Description"], r["Location"], r["fqn"], r["moduleType"], r["Line"], r["Check code"]] for r in one(report)]
            and all(p["project"] == DEMO and type(p["hasDocumentation"]) is bool and type(p["hasQuickFix"]) is bool and isinstance(p["checkCode"], str) and bool(p["checkCode"]) for p in ps)
            and all(pointed(f'{p["fqn"]} {p["moduleType"]}', p["line"], p["offset"], p["length"], p["message"]) if "line" in p else not {"offset", "length", "fqn", "moduleType"} & set(p) for p in ps)
            and [r["Fix registered"] == "yes" for r in one(report)] == [p["hasQuickFix"] for p in ps])


def paged(a: Answer, total: int, offset: int, shown: int) -> bool:
    """The counters of a page that is not the last, in the order the answer states them, and the quoted note that names the same next offset."""
    return stated(a, True) == notice(total, offset, shown) and [k for q in quotes(a) for k in ints(q)] == [offset + shown]


def with_places(a: Answer, b: Answer, c: Answer) -> bool:
    """The rows of b with three more columns: the offset, the length and the documentation flag that the structured answer c gives for the same problems; a place points into the module at the row's line, a problem without a line has none."""
    ra, rb = one(a), one(b)
    added = [k for k in ra[0] if k not in rb[0]]
    (flag,) = [k for k in added if k not in ("Offset", "Length")]
    placed = lambda r: pointed(f'{r["fqn"]} {r["moduleType"]}', int(r["Line"]), int(r["Offset"]), int(r["Length"]), r["Description"]) if r["Line"] else r["Offset"] == r["Length"] == ""  # noqa: E731
    known_ = [[p["message"], p["objectPresentation"], str(p.get("line", "")), str(p.get("offset", "")), str(p.get("length", "")), str(p["hasDocumentation"]).lower()] for p in c.d["problems"]]
    return (set(added) > {"Offset", "Length"} and "doc" in flag.lower() and [{k: v for k, v in r.items() if k not in added} for r in ra] == rb and all(sound(r) and placed(r) for r in ra)
            and exactly([[r["Description"], r["Location"], r["Line"], r["Offset"], r["Length"], r[flag]] for r in ra], known_, ordered=False)
            and len({bool(r["Line"]) for r in ra}) == 2 and stated(a, True) == stated(b, True) == [len(rb)] and quotes(a) == quotes(b) == [])


def summed(a: Answer) -> dict[str, int]:
    """The counts of a sound summary by severity, in its order."""
    (_, sev), (_, by) = tables(a)
    out = {r["Severity"]: int(r["Count"]) for r in sev[:-1]}
    if len(out) != len(sev) - 1 or int(sev[-1]["Count"].strip("*")) != sum(out.values()) or [list(r.values()) for r in by] != [[DEMO, *map(str, out.values()), str(sum(out.values()))]]:
        raise ValueError("the summary does not add up")
    return out


def check_groups(a: Answer) -> tuple[list[Row], list[int]]:
    """A sound summary by check: its named groups and [total, number of groups, groups shown at most]."""
    rs = one(a)
    named, rest = [r for r in rs if not r["Check code"].startswith("*")], [r for r in rs if r["Check code"].startswith("*")]
    total, groups, top = (stated(a, True) + [len(named)])[:3]  # an answer that folds nothing states no number of groups shown
    counts = [int(r["Count"]) for r in named]
    order = [(-int(r["Count"]), r["Check code"]) for r in named]
    left = [[ints(r["Check code"])[0], int(r["Count"])] for r in rest]
    if not (order == sorted(set(order)) and all(c > 0 for c in counts) and all(re.fullmatch(r"[A-Z]+", r["Severity"]) and r["Fix registered"] in ("", "yes") and 0 <= int(r["Modules"]) <= int(r["Count"]) and re.fullmatch(r"[a-z][a-z0-9-]*", r["Check code"]) for r in named)
            and all(r["Severity"] == r["Fix registered"] == r["Modules"] == "" for r in rest)
            and len(named) == min(top, groups) and left == ([[groups - len(named), total - sum(counts)]] if groups > len(named) else []) and all(x > 0 for x in sum(left, []))
            and total == sum(counts) + sum(x[1] for x in left) and rs[:len(named)] == named):
        raise ValueError("the summary by check does not add up")
    return named, [total, groups, top]


def by_check(a: Answer, b: Answer, whole: bool = False) -> bool:
    """The summary by check for the same problems."""
    named, (total, _, _) = check_groups(a)
    per = summed(b)
    return (total == sum(per.values()) and all(k - sum(int(r["Count"]) for r in named if r["Severity"] == s) in ([0] if whole else range(k + 1)) for s, k in per.items()) and {r["Severity"] for r in named} <= set(per)
            and (not whole or len(named) == check_groups(a)[1][1])
            and [r["Count"] for r in named if r["Check code"] == "common-module-type"] == [str(sum(o.kind == "CommonModule" for o in m.OBJECTS))])


def top_groups(a: Answer, b: Answer, top: int) -> bool:
    """The first groups of the whole summary by check, the rest folded: the same total and number of groups."""
    (na, (ta, ca, pa)), (nb, (tb, cb, _)) = check_groups(a), check_groups(b)
    folded = lambda x: [re.sub(r"\d+", "#", r["Check code"]) for r in one(x) if r["Check code"].startswith("*")]  # noqa: E731  (what the numbers of the folded row are)
    return sliced(na, nb, 0, top) and [ta, ca, pa] == [tb, cb, top] and (not folded(b) or folded(a) == folded(b))


def check_card(a: Answer, c: Answer, check: str) -> bool:
    """The description of a check: titled with the check; its table of properties, none twice and all filled, states the check and what its record in the list of checks c says: the title, the default severity and the type;
    then sections of text, among them the link of the standard the table names and the class that implements the check, in the package of the check's contributor."""
    rs = one(a, 0)
    props = {list(r.values())[0].strip("*"): list(r.values())[1] for r in rs}
    (known_,) = [x for x in checks(c) if x["checkId"] == check]
    standard, linked = urls(props.get("1C Standard", "")), urls("\n".join(prose(a)))
    classes = [x for x in blocks(a, raw=True) if len(x) == 1 and re.fullmatch(re.escape(known_["contributorId"]) + r"(\.\w+)+", x[0].strip())]
    return (title(a) == [check] and [props[k] for k in ("Check ID", "Title", "Severity", "Type", "Default State")] == [check, known_["title"], known_["defaultSeverity"], known_["type"], ["Disabled", "Enabled"][known_["defaultEnabled"]]]
            and known_["hasDocumentation"] is True
            and len(props) == len(rs) > 4 and all(props.values()) and len(outline(a)) > 2 and len(content(a)) > 2 and bool(standard) and set(standard) <= set(linked) and len(classes) == 1)


def urls(text: str) -> list[str]:
    """Targets of the Markdown links of a text, in order."""
    return re.findall(r"\]\((https?://[^)\s]+)\)", text)


# --- checks, markers, documentation, guides ---

def checks(a: Answer) -> list[dict[str, Any]]:
    """Check records of a list answer whose counters agree with them; otherwise an error."""
    got = a.d["checks"]
    if a.d["returned"] != len(got) or a.d["total"] < a.d["offset"] + len(got):
        raise ValueError("counters disagree with the rows")
    return got


def bare(check: dict[str, Any]) -> dict[str, Any]:
    """A check record without the parameters a list by identifiers adds; the parameters must be records of name, value, default flag and type."""
    if not all(set(x) == {"name", "value", "isDefault", "type"} and x["name"] and type(x["isDefault"]) is bool and x["type"] for x in check["parameters"]):
        raise ValueError("parameters are not parameter records")
    return {k: v for k, v in check.items() if k != "parameters"}


def profiles(a: Answer) -> bool:
    """The check profiles of the project: named records, none twice, exactly one active and it is the profile the answer names; no check is customized in the fixture."""
    d, ps = a.d, a.d["profiles"]
    return (holds(d, {"success": True, "action": "profiles", "project": DEMO}) and [p["name"] for p in ps if p["active"] is True] == [d["activeProfile"]] == [d["profile"]] and len({p["name"] for p in ps}) == len(ps)
            and all(set(p) == {"name", "active", "customizedChecks"} and isinstance(p["name"], str) and p["name"] and type(p["active"]) is bool and type(p["customizedChecks"]) is int and p["customizedChecks"] == 0 for p in ps))


def task_markers() -> list[Row]:
    """Task markers of the fixture as whole table rows: every TODO and FIXME comment of its modules."""
    return [{"Kind": "task", "Type": hit[2], "Priority": "high" if hit[2] == "FIXME" else "normal", "Message": hit[1].strip(), "Project": DEMO, "fqn": key.split()[0], "moduleType": key.split()[1], "Line": str(i)}
            for key, text in CODE.items() for i, line in enumerate(text.split("\n"), 1) for hit in [re.search(r"//\s*((TODO|FIXME)\b.*)$", line)] if hit]


def markers(a: Answer, count: int) -> list[Row]:
    """Rows of the markers table when the answer states this count and nothing but this count; otherwise an error."""
    got = one(a, none=True)
    if set(ints(fields(a)["Found"])) != {count} or len(got) != count:
        raise ValueError("the stated number of markers is not the number of rows")
    return got


def doc_tree(a: Answer) -> list[Any]:
    """A documentation answer parsed whole: [title, lines before the sections, [[section, its lines, [[member, its lines], ...]], ...]]."""
    tree: list[Any] = [None, [], []]
    for line in lines(a.text):
        if line.startswith("# "):
            if tree != [None, [], []]:
                raise ValueError("the title is not the first line")
            tree[0] = line[2:].strip()
        elif line.startswith("## "):
            tree[2].append([line[3:].strip(), [], []])
        elif line.startswith("### "):
            tree[2][-1][2].append([line[4:].strip(), []])
        elif tree[2]:
            (tree[2][-1][2][-1][1] if tree[2][-1][2] else tree[2][-1][1]).append(line)
        else:
            tree[1].append(line)
    return tree


def two_names(text: str) -> bool:
    """A name in two languages: English / Russian."""
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]* / [А-Яа-яЁё][А-Яа-яЁё0-9_]*", text))


def concise(a: Answer, en: str = "", ru: str = "") -> list[Any]:
    """The tree of a sound concise documentation of a type."""
    title, intro, sections = tree = doc_tree(a)
    names = [x[0] for _, _, members in sections for x in members]
    if not (two_names(title) and (not en or title == f"{en} / {ru}") and intro and all(re.match(r"- \S|\*\*[^*]+:\*\*", x) for x in intro) and sections and len({s[0] for s in sections}) == len(sections)
            and all(members and not text and len({x[0] for x in members}) == len(members) for _, text, members in sections) and all(two_names(x) for x in names if "/" in x) and any("/" in x for x in names)
            and not any(x[1] for _, _, members in sections for x in members)):
        raise ValueError("not a concise documentation of a type")
    return tree


def doc_only(tree: list[Any], keep: Callable[[str, str], bool]) -> list[Any]:
    """The documentation tree with only the members a filter of (section, member) keeps; a section left without members is not shown."""
    return [tree[0], tree[1], [[name, text, [x for x in members if keep(name, x[0])]] for name, text, members in tree[2] if any(keep(name, x[0]) for x in members)]]


def doc_filter(a: Answer, b: Answer, keep: Callable[[str, str], bool]) -> bool:
    """A filter of members: the sound whole documentation with exactly the members it keeps, some kept and some dropped."""
    whole = concise(b)
    return doc_tree(a) == doc_only(whole, keep) != whole and bool(doc_tree(a)[2])


def doc_page(a: Answer, b: Answer, limit: int) -> bool:
    """A limited documentation: the first members of the sound whole one, section by section, and one closing line that states the limit."""
    got, whole = doc_tree(a), concise(b)
    order = [(name, x[0]) for name, _, members in whole[2] for x in members]
    note = got[2][-1][2][-1][1].pop()
    return len(order) > limit and got == doc_only(whole, lambda name, member: (name, member) in order[:limit]) and ints(note) == [limit]


def member(body: list[str]) -> tuple[list[tuple], str | None, list[str]]:
    """A documented member as data: (parameters as (name, types, optional), returned types, description lines); an error for a line of unknown shape."""
    params, returns, text, marks = [], None, [], 0
    for line in body:
        hit = re.match(r"- `([^`]+)` \(([^)]+)\)( - \*optional\*)?$", line)
        if hit:
            params.append((hit[1], hit[2], bool(hit[3])))
        elif re.match(r"\*\*[^*]+:\*\* *\S", line) and returns is None:
            returns = line.split(":**", 1)[1].split(" - ")[0].strip()
        elif re.fullmatch(r"\*\*[^*]+:\*\*|\*[^*]+\*", line):
            marks += 1
        elif line.startswith(("-", "*", "#", "|")):
            raise ValueError("a line of unknown shape")
        else:
            text.append(line)
    if marks != bool(params) + (returns is not None):
        raise ValueError("labels do not match the parameters and the returned value")
    return params, returns, text


def detailed(a: Answer, b: Answer, other: Answer, russian: bool = False) -> bool:
    """The detailed documentation of a type against the concise one b and the detailed one in the other language."""
    got, brief_ = doc_tree(a), concise(b)
    swap = lambda x: " / ".join(x.split(" / ")[::-1]) if russian else x  # noqa: E731
    if [swap(got[0]), [[s, [swap(x[0]) for x in members]] for s, _, members in got[2]]] != [brief_[0], [[s, [x[0] for x in members]] for s, _, members in brief_[2]]]:
        return False
    mine, theirs = ([(x[0], *member(x[1])) for _, _, members in doc_tree(d)[2] for x in members] for d in (a, other))
    pairs = set()
    for (name, params, returns, text), (_, params2, returns2, text2) in zip(mine, theirs):
        words = [x for p in params for x in p[:2]] + (returns or "").split(" | ") + text
        if (len({p[0] for p in params}) != len(params) or len(text) != ("/" in name) or [p[2] for p in params] != [p[2] for p in params2] or [returns is None, len((returns or "").split(" | "))] != [returns2 is None, len((returns2 or "").split(" | "))]
                or (russian and not all(re.search("[А-Яа-яЁё]", x) for x in words if x))):
            return False
        pairs |= {(x, y) for p, q in zip(params, params2) for x, y in zip(p[:2], q[:2])} | set(zip((returns or "").split(" | "), (returns2 or "").split(" | "))) | {(" ".join(text), " ".join(text2))}
    for x, y in zip(got[1][1:], brief_[1]):  # the facts of the type: the same, but a type name, which answers its English one
        if x != y and not (russian and x.split(":** ")[0] == y.split(":** ")[0] and pairs.add((x, y)) is None):
            return False
    return (len(mine) == len(theirs) and len({x for x, _ in pairs}) == len({y for _, y in pairs}) == len(pairs) and len(got[1]) == len(brief_[1]) + 1 and not got[1][0].startswith(("*", "-", "#"))
            and (bool(re.search("[А-Яа-яЁё]", got[1][0])) if russian else got[1][1:] == brief_[1]) and any(m_[1] for m_ in mine) and any(m_[2] for m_ in mine))


def guide_params(a: Answer, tool: str, passed: dict[str, Any], required: list[str]) -> bool:
    """A tool guide: titled with the tool, its table of parameters exactly the ones this scan passes, of their types, required exactly where this scan must pass them."""
    rs, hs = one(a, 0), heads(a.text)
    by = {r["Parameter"]: (r["Required"] == "yes", r["Type"].split()[0]) for r in rs}
    json_type = {str: "string", int: "integer", bool: "boolean", list: "array", dict: "object"}
    return ([x[:2] for x in hs[:1]] == [(1, tool)] and len(by) == len(rs) and all(r["Description"] for r in rs) and sum(x.startswith("|") for x in chapter(a.text, hs[1][1])) == len(rs) + 2
            and all(by[k][1] == json_type[type(v)] for k, v in passed.items()) and set(by) == {*passed, *required} and {k for k, v in by.items() if v[0]} == set(required))


def guide_default(a: Answer, c: Answer) -> bool:
    """The default view of a guide: the full guide c, or its text up to its topics and then one row per topic with its selector."""
    core, _, rest = a.text.partition("\n\n| Topic |")
    topics = [{"Topic": x[1], "Fetch with": "section=#" + x[2]} for x in heads(c.text)[len(heads(core)):] if x[0] == 2]
    return a.text == c.text or (bool(rest) and c.text.startswith(core) and tables(a)[-1][1] == topics)


def guide_summary(a: Answer, b: Answer) -> bool:
    """The summary of a guide: everything the default answer b has before its guide text, then one row per section and per topic of b with the anchor of each."""
    ha, hb = heads(a.text), heads(b.text)
    core = [{"Section": title, "Anchor": "#" + anchor} for level, title, anchor, _ in hb if level == 2]
    topics = [{"Section": r["Topic"], "Anchor": "#" + r["Fetch with"].split("section=#", 1)[1]} for r in tables(b)[-1][1]]
    found = tables(a)
    return (len(found) == 2 and found[0] == tables(b)[0] and exactly(found[1][1], core + topics) and not blocks(a) and len(lines(a.text.rsplit("|\n", 1)[-1])) <= 1 and len(topics) > 1 < len(core) and [x[:2] for x in ha[:2]] == [x[:2] for x in hb[:2]] and len(ha) == 3
            and lines("\n".join(a.text.split("\n")[:ha[2][3]])) == lines("\n".join(b.text.split("\n")[:[x for x in hb if x[0] == 2][1][3]])))


def guide_hits(a: Answer, b: Answer, word: str) -> bool:
    """The search of a guide: one item per line of the whole guide b with the word, under its section and anchor, and both counts."""
    want, here = [], None
    marks_ = {x[3]: x for x in heads(b.text)}
    for i, line in enumerate(b.text.split("\n")):
        here = marks_.get(i, here)
        if word.lower() in line.lower():
            want.append((here[1], here[2], line.strip()))  # type: ignore[index]
    got = [re.match(r"- (.+?) \(#([^)\s]+)\): (.*)$", x) for x in lines(a.text)[1:]]
    return 0 < len(want) < len(lines(b.text)) and all(got) and [x.groups() for x in got] == want and ints(lines(a.text)[0]) == [len(want), len({x[1] for x in want})]  # type: ignore[union-attr]


# --- the server: history and activity ---

RECORD = {"timestampMs": int, "method": str, "tool": str, "durationMs": int, "status": str, "interrupted": bool, "requestChars": int, "responseChars": int}
BODY_CAP = 20000  # McpCallHistory.MAX_PAYLOAD_CHARS: a longer body keeps its first 20000 characters
HIDDEN = ("set_infobase_credentials", "create_infobase", "git", "ask_workmate")  # tools whose bodies the server never stores
STAT = ("tool", "calls", "sharePercent", "totalDurationMs", "avgDurationMs", "requestChars", "requestWords", "responseChars", "responseWords", "approxTokens", "approxTokensDisplay", "contextWeight", "errorCount")


def history(a: Answer, extra: tuple = ()) -> list[dict[str, Any]]:
    """Records of a history answer, each well formed, newest first, with the counters that describe them; otherwise an error."""
    got, d = a.d["records"], a.d
    for r in got:
        if (set(r) - {"backgroundOutcome"} != set(RECORD) | set(extra) or not all(type(r[k]) is t for k, t in RECORD.items()) or not r["tool"] or not r["method"] or r["status"] not in ("ok", "error")
                or min(r["timestampMs"], r["durationMs"], r["requestChars"], r["responseChars"]) < 0):
            raise ValueError("not a history record")
    if [r["timestampMs"] for r in got] != sorted((r["timestampMs"] for r in got), reverse=True):
        raise ValueError("records are not newest first")
    if not (d["returned"] == len(got) == min(d["matched"], d["limit"]) and d["matched"] <= min(d["totalRecorded"], d["bufferSize"]) and d["success"] is True):
        raise ValueError("counters disagree with the records")
    return got


def newest(a: Answer, b: Answer, *changed: str, added: tuple = ()) -> bool:
    """A history of one record taken after the history b."""
    return (len(a.d["records"]) == 1 and history(b) != [] and a.d["records"][0]["timestampMs"] >= b.d["records"][0]["timestampMs"] and a.d["totalRecorded"] >= b.d["totalRecorded"]
            and a.d["matched"] == min(a.d["totalRecorded"], a.d["bufferSize"]) and same_but(a, b, "records", "totalRecorded", "matched", *changed, added=added))


def later(a: Answer, b: Answer, keep: Callable[[dict], bool]) -> bool:
    """A history a taken after the whole history b: every record of b it keeps that the buffer still holds (the oldest ones leave it past its size), newest first, as far as a and b show them."""
    got, was = history(a), history(b)
    start, floor = was[0]["timestampMs"], was[-1]["timestampMs"] if b.d["matched"] > len(was) else -1  # what b does not show is not compared
    gone = max(0, a.d["totalRecorded"] - a.d["bufferSize"] - (b.d["totalRecorded"] - len(was)))  # the oldest records b shows that the buffer no longer holds
    old, mine = [r for r in was[:max(0, len(was) - gone)] if keep(r) and r["timestampMs"] < start], [r for r in got if floor <= r["timestampMs"] < start]
    complete = a.d["matched"] == len(got)
    return (all(keep(r) for r in got) and (old == mine if complete else old[:len(mine)] == mine) and (not complete or gone or part([r for r in was if keep(r) and r["timestampMs"] == start], got))
            and a.d["totalRecorded"] >= b.d["totalRecorded"] and same_but(a, b, "records", "totalRecorded", "matched", "returned"))


def tallied(a: Answer, b: Answer, c: Answer) -> bool:
    """The failures history a holds between the whole history b and the history with statistics c are, per tool, the errors c counts less the failures of b: all of them when c was asked before a."""
    mine = Counter(r["tool"] for r in history(a) if r["status"] == "error" and history(b)[0]["timestampMs"] < r["timestampMs"] <= history(c)[0]["timestampMs"])
    theirs = Counter({r["tool"]: r["errorCount"] for r in c.d["stats"]["rows"]}) - Counter(r["tool"] for r in history(b) if r["status"] == "error")
    held = c.d["totalRecorded"] <= c.d["bufferSize"] and a.d["totalRecorded"] - a.d["bufferSize"] <= b.d["totalRecorded"]  # c counts every record and a lost none newer than b
    exact = c.d["totalRecorded"] < a.d["totalRecorded"] and b.d["matched"] == len(history(b)) and a.d["matched"] == len(history(a))
    return not held or (mine == theirs if exact else not mine - theirs)


def nothing(a: Answer, b: Answer, keep: Callable[[dict], bool]) -> bool:
    """A filter no record can pass: an empty list with zero counters, and the whole history b has records and none passes either."""
    return history(a) == [] and a.d["matched"] == 0 and where([], history(b), keep, some=False) and same_but(a, b, "records", "totalRecorded", "matched", "returned")


def body(text: str, size: int) -> dict[str, Any] | None:
    """The JSON-RPC message of a recorded body of the stated size; None when the server cut it, and then the size is the kept part plus the omitted characters."""
    cut = re.fullmatch(r"(.*)\.\.\.\[truncated\] \((\d+) chars omitted\)", text, re.S)
    if size != len((cut[1] if cut else text).encode("utf-16-le")) // 2 + int(cut[2] if cut else 0) or cut and len(cut[1].encode("utf-16-le")) // 2 != BODY_CAP:
        raise ValueError("the stated size is not the size of the body")
    message = None if cut else json.loads(text)
    if message is not None and message.get("jsonrpc") != "2.0":
        raise ValueError("not a JSON-RPC message")
    return message


def bodies(a: Answer, b: Answer) -> bool:
    """History with bodies: the record carries the JSON-RPC request and response it describes, of the stated sizes; the rest is as in b."""
    r, = history(a, ("requestJson", "responseJson"))
    if r["tool"] not in HIDDEN or (r["requestJson"], r["responseJson"]) != ("{}", "{}"):
        ask, answer = body(r["requestJson"], r["requestChars"]), body(r["responseJson"], r["responseChars"])
        if ask and not (ask["method"] == r["method"] and (r["method"] != "tools/call" or ask["params"]["name"] == r["tool"] and isinstance(ask["params"].get("arguments", {}), dict))):
            return False
        if answer and not (("error" in answer or bool(answer["result"].get("isError"))) == (r["status"] == "error") and (not ask or "id" not in ask or answer["id"] == ask["id"])):
            return False
    return newest(a, b)


def statistics(a: Answer, b: Answer, c: Answer) -> bool:
    """History with statistics: one row per tool whose derived figures follow from its counts (share of calls, average duration, a token per four characters, weight);
    while the buffer has lost nothing, a row holds at least the calls, errors, time and characters of its tool in the earlier whole history c."""
    s, total = a.d["stats"], a.d["matched"]
    rows_, chars = s["rows"], sum(r["responseChars"] for r in s["rows"])
    by, was, keys = {r["tool"]: r for r in rows_}, {}, ("calls", "errorCount", "totalDurationMs", "requestChars", "responseChars")
    for r in history(c):
        was[r["tool"]] = [x + y for x, y in zip(was.get(r["tool"], [0] * 5), (1, r["status"] == "error", r["durationMs"], r["requestChars"], r["responseChars"]))]
    if a.d["totalRecorded"] <= a.d["bufferSize"] and not all(t in by and all(by[t][k] >= x for k, x in zip(keys, v)) for t, v in was.items()):
        return False
    for r in rows_:
        if (set(r) != set(STAT) or not r["tool"] or not all(type(r[k]) is int and r[k] >= 0 for k in STAT if k not in ("tool", "sharePercent", "approxTokensDisplay")) or not 0 < r["calls"] >= r["errorCount"]
                or abs(r["sharePercent"] - r["calls"] * 100.0 / total) > 1e-9 or r["avgDurationMs"] != int(r["totalDurationMs"] / r["calls"] + 0.5) or r["approxTokens"] != r["responseChars"] // 4
                or r["approxTokensDisplay"] != f"~{r['approxTokens']}" or r["contextWeight"] != r["responseChars"] + r["approxTokens"] or r["tool"] not in HIDDEN and [r[k] > 0 for k in STAT[5:9]] != [r["requestChars"] > 0] * 2 + [r["responseChars"] > 0] * 2):  # words come from the stored bodies
            return False
    return (set(s) == {"summary", "rows", "top3"} and rows_ == sorted(rows_, key=lambda r: (-r["contextWeight"], -r["calls"], r["tool"])) and len({r["tool"] for r in rows_}) == len(rows_) and s["top3"] == rows_[:3]
            and s["summary"] == {"totalCalls": total, "totalOutputChars": chars, "approxTotalTokens": chars // 4, "approxTotalTokensDisplay": f"~{chars // 4}", "totalErrors": sum(r["errorCount"] for r in rows_)}
            and sum(r["calls"] for r in rows_) == total and len(history(a)) == 1 and {r["tool"] for r in a.d["records"] + b.d["records"]} <= {r["tool"] for r in rows_} and newest(a, b, added=("stats",)))


def threads(a: Answer) -> list[dict[str, Any]]:
    """Every thread record of a BM activity answer, after the whole answer is checked for shape."""
    d = a.d
    gate = d["gate"]
    if not (set(d) - {"uiThread"} == {"verdict", "verdictReason", "advice", "sampleMs", "gate", "transactions", "waitingServiceOperations", "blockedOnGate", "startingProjects", "success"}
            and d["success"] is True and all(isinstance(d[k], str) and d[k] for k in ("verdict", "verdictReason", "advice")) and type(d["sampleMs"]) is int
            and set(gate) - {"serviceOperationRunner"} == {"state", "activeTransactions", "serviceOperationRunning", "waitingServiceOperations", "uninterruptableOperations"}
            and isinstance(gate["state"], str) and type(gate["serviceOperationRunning"]) is bool and type(gate["uninterruptableOperations"]) is int
            and all(isinstance(d[k], list) for k in ("blockedOnGate", "startingProjects")) and all(set(t) == {"thread", "readOnly", "namespaces", "observedForMs", "ownerIsMcpTool"} for t in d["transactions"])
            and all(set(t) == {"thread", "operation", "observedForMs"} for t in d["waitingServiceOperations"])
            and [gate["activeTransactions"], gate["waitingServiceOperations"]] == [len(d["transactions"]), len(d["waitingServiceOperations"])]):
        raise ValueError("not a BM activity answer")
    out = [d[k] for k in ("uiThread",) if k in d] + [gate[k] for k in ("serviceOperationRunner",) if k in gate] + [t["thread"] for t in d["transactions"] + d["waitingServiceOperations"]] + d["blockedOnGate"]
    if not all(set(t) - {"job", "cpuMsInSample", "stackChangedInSample", "waitingOn"} == {"name", "id", "state", "topFrames"} and isinstance(t["name"], str) and type(t["id"]) is int and isinstance(t["state"], str) and t["state"]
               and isinstance(t["topFrames"], list) and all(isinstance(f, str) and re.fullmatch(r"\S+", f) for f in t["topFrames"]) for t in out):
        raise ValueError("not a thread record")
    return out


def activity(a: Answer, b: Answer, most: int | None = None) -> bool:
    """Two sound BM activity answers with the same keys about the same UI thread (or none in both), which has a stack; with `most`, the top of the stack of b, which an idle UI thread keeps."""
    ui, was = a.d.get("uiThread"), b.d.get("uiThread")
    return (set(a.d) == set(b.d) and threads(b) is not None and [(t["name"], t["id"], bool(t["topFrames"])) for t in (ui,) if t] == [(t["name"], t["id"], True) for t in (was,) if t]
            and (most is None or all(len(t["topFrames"]) <= most for t in threads(a)) and (not ui or ui["topFrames"] == was["topFrames"][:most])))


# --- the fixture: logs ---

LEVELS = {"I": "Information", "E": "Error", "W": "Warning", "N": "Note"}
EVENTS = {"path": TJ, "mode": "events"}
SINCE, UNTIL = "2026-07-05T14:31:00", "2026-07-05T14:30:01"


def log_records() -> list[dict[str, Any]]:
    """The records of the fixture event log as the tool must return them, whole: read from the files of the fixture."""
    lgf, lgp = (v.decode("utf-8-sig") for _, v in sorted(m.event_log().items(), key=lambda x: x[0].endswith(".lgp")))
    name = {(k, i): (v, u) for k, u, v, i in re.findall(r'\{(\d),(?:([0-9a-f-]{36}),)?"([^"]*)",(\d+)\}', lgf)}
    out = []
    for t, user, app, event, level, comment, md, data, session in re.findall(r'\{(\d{14}),N,\s*\{0,0\},(\d+),1,(\d+),\d+,(\d+),(\w),"([^"]*)",(\d+),\s*\{"U"\},"([^"]*)",1,1,0,(\d+),0', lgp):
        r = {"date": datetime.datetime.strptime(t, "%Y%m%d%H%M%S").isoformat(), "severity": level, "severityPresentation": LEVELS[level], "user": name["1", user][0], "computer": name["2", "1"][0],
             "application": name["3", app][0], "event": name["4", event][0], "comment": comment, "session": int(session)}
        r.update({"metadata": name["5", md][0], "metadataUuid": name["5", md][1]} if md != "0" else {}, **({"data": data} if data else {}))
        out.append(r)
    return out


def journal(a: Answer, offset: int = 0) -> list[dict[str, Any]]:
    """Records of an event log answer whose envelope agrees with them and with the fixture log; otherwise an error."""
    got, d, whole = a.d["events"], a.d, log_records()
    if not (d["success"] is True and d["returned"] == len(got) and d["offset"] == offset and d["scanned"] == len(whole) and d["truncated"] is False and d["newestEventIso"] == max(r["date"] for r in whole)
            and len(got) <= d["limit"] and d["matched"] >= offset + len(got) and re.search(r"(^|[\\/])1Cv8Log$", d["resolvedLogDir"])):
        raise ValueError("the envelope disagrees with the records")
    return got


def selected(a: Answer, b: Answer, keep: Callable[[dict], bool]) -> bool:
    """A filter of the event log: exactly the fixture records it keeps, all of them counted as matched; b is the whole log."""
    return where(journal(a), journal(b), keep) and exactly(b.d["events"], log_records()) and a.d["matched"] == len(a.d["events"]) and b.d["matched"] == len(b.d["events"]) and same_but(a, b, "events", "matched", "returned")


def tj_rows() -> list[tuple[Row, str]]:
    """Rows of the events table for the fixture log, every column but the generated occurrence id, each with the start of its event."""
    (path, raw), = m.tech_log().items()
    out, at_ = [], 0
    for line in raw.split(b"\n")[:-1]:
        p = json.loads(line.decode("utf-8-sig"))
        out.append(({"End time": p["ts"], "Duration ms": "%.3f" % (int(p["duration"]) / 1000), "Event": p["name"], "Process": p["process"], "Session": p["SessionID"], "User": p["Usr"], "Connection": "",
                     "Context": p["Context"], "SQL / query": p.get("Sql", ""), "Plan": "",
                     "All properties / provenance": "{%s} @ %s#%d" % (", ".join(f"{k}={p[k]}" for k in sorted(p, key=str.lower)), path.rsplit("/", 1)[-1], at_)},
                    (datetime.datetime.fromisoformat(p["ts"]) - datetime.timedelta(microseconds=int(p["duration"]))).isoformat()))
        at_ += len(line) + 1
    return out


def occurrences(a: Answer, indexed: Callable[[Row, str], bool] = lambda row, start: True, shown: list[int] | None = None) -> list[Row]:
    """Rows of an events answer without the occurrence id, after its header is checked against the fixture."""
    f, got, pool = fields(a), one(a, none=True), [x for x in tj_rows() if indexed(*x)]
    ids = [r.pop("occurrenceId") for r in got]
    hosts = [", ".join(sorted(set(x))) for x in zip(*[(r["Process"], re.search(r"p:processName=([^,}]*)", r["All properties / provenance"])[1]) for r, _ in tj_rows()])]  # type: ignore[index]
    if (len(set(ids)) != len(ids) or not all(re.fullmatch(r"[0-9a-f]{24}", x) for x in ids) or ints(f["Files"]) != [1, len(tj_rows()), len(pool), 0, 0] or ints(f["Occurrences"]) != (shown or [len(got)]) or re.findall(r"\[([^\]]*)\]", plain(f["Processes"])) != hosts
            or re.findall(r"\d{4}-\d\d-\d\dT[\d:.]+\d", f["Time span"]) != [min(s for _, s in pool), max(r["End time"] for r, _ in pool)]):
        raise ValueError("the header or the ids disagree with the fixture log")
    return got


def found_in(a: Answer, b: Answer | None, keep: Callable[[Row], bool], indexed: Callable[[Row, str], bool] = lambda row, start: True) -> bool:
    """A filter of the technological log."""
    key = "All properties / provenance"
    ids = b and {r[key]: r["occurrenceId"] for r in one(b)}
    return (all(ids is None or ids.get(r[key]) == r["occurrenceId"] for r in one(a)) and where(occurrences(a, indexed), [r for r, _ in tj_rows()], keep)
            and (b is None or exactly(occurrences(b), [r for r, _ in tj_rows()])))


def tj_page(a: Answer, b: Answer, offset: int, limit: int | None) -> bool:
    """A page of the events of the fixture log: whole rows of the whole answer with its ids, the total, the range shown and the next offset if any."""
    whole = [r for r, _ in tj_rows()]
    ids = {r["End time"]: r["occurrenceId"] for r in one(b)}
    return (all(ids.get(r["End time"]) == r["occurrenceId"] for r in one(a)) and exactly(occurrences(b), whole)
            and sliced(occurrences(a, shown=notice(len(whole), offset, len(whole[offset:][:limit]))), whole, offset, limit))


def reference(a: Answer, b: Answer, name: str, category: str) -> dict[str, Any]:
    """The labelled values of a reference entry."""
    head, facts = card(prose(a))
    index = {k: v.split(", ") for k, v in fields(b).items()}
    for label, value in facts.items():
        known_ = next((v for k, v in index.items() if k.rstrip("s") == label.lower().rstrip("s")), None)
        if known_ is not None and not set(value.split(", ") if label.lower() in index else value.split()[:1]) <= set(known_):
            raise ValueError("a name the index does not list")
    if not (head == name in index[category] and not tables(a) and len(facts) > 2 and isinstance(facts["Sources"], list) and all(re.fullmatch(r"\[[^\]]+\]\(https?://\S+\)", x) for x in facts["Sources"])):
        raise ValueError("not the reference entry")
    return facts


def profile_entry(a: Answer, b: Answer, c: Answer, name: str) -> bool:
    """The reference entry of a capture profile is the entry the capture preview c of this profile ends with, label by label, and the configuration generated there has its events in its order, its cutoff and its retention."""
    facts, made = reference(a, b, name, "profiles"), preview(c)
    return (made["profile"] == name and facts == made["facts"] and facts["Events"].split(", ") == made["events"] and not made["more"]
            and int(facts["Minimum duration (ms)"]) * 1000 == made["cut"] and ints(facts["Retention (hours)"]) == [int(made["attrs"]["history"])])


def problem_entry(a: Answer, b: Answer, c: Answer, name: str) -> bool:
    """The reference entry of a problem sends to the profile of the capture preview c: it names that profile and the cutoff in milliseconds that the profile's own entry and generated configuration have;
    the events its evidence names are events the profile captures, and a threshold cites one of the entry's sources."""
    facts, made = reference(a, b, name, "problems"), preview(c)
    named = set(re.findall(r"[A-Z][A-Z0-9]+", facts["Evidence"])) & set(fields(b)["events"].split(", "))
    return (facts["Profile"].split()[0] == made["profile"] and ints(facts["Profile"]) == [int(made["facts"]["Minimum duration (ms)"])] and made["cut"] == ints(facts["Profile"])[0] * 1000 > 0
            and bool(named) and named <= set(made["events"]) and set(urls(" ".join(facts.get("Thresholds", [])))) <= set(urls(" ".join(facts["Sources"]))))


def preview(a: Answer) -> dict[str, Any]:
    """A capture preview as data, after it is checked against itself."""
    xml = re.findall(r"```xml\n(.*?)```", a.text, re.S)
    text = prose(a)
    cut = max(i for i, x in enumerate(text) if x.startswith("## "))
    root, rs, (profile, facts) = ET.fromstring(xml[0].strip().encode("utf-8")), one(a), card(text[cut:])
    tag = lambda e: e.tag.replace(TL, "")  # noqa: E731
    at_ = max(i for i, e in enumerate(root) if tag(e) == "log")
    log, events = root[at_], [e for e in root[at_] if tag(e) == "event"]
    tests = [[(tag(q), q.get("property"), q.get("value")) for q in e] for e in events]
    names = [t[0][2] for t in tests]
    bases, cuts = {t[1][2] for t in tests if t[1:] and t[1][1] == "p:processName"}, {t[-1][2]: t[0][2] for t in tests if t[-1][:2] == ("ge", "durationus")}
    extra = [tag(e) for e in root[at_ + 1:]]
    want = [[("eq", "name", x)] + [("eq", "p:processName", y) for y in bases] + [("ge", "durationus", v) for v in cuts if cuts[v] and x in [t[0][2] for t in tests if t[-1] == ("ge", "durationus", v)]] for x in names]
    elements = ["log"] + list(dict.fromkeys(tag(e) for e in log)) + ["event " + x for x in names] + ["durationus"] * bool(cuts) + ["infobase"] * bool(bases) + extra
    if not (len(xml) == 1 and tag(root) == "config" and all(e.tag.startswith(TL) for e in root.iter()) and tests == want and len(bases) < 2 and len(cuts) < 2 and len(set(names)) == len(names) and names[:len(facts["Events"].split(", "))] == facts["Events"].split(", ")
            and [r["Element"] for r in rs] == elements and all(len(r) == 3 and all(r.values()) for r in rs) and all(re.fullmatch(r"\[[^\]]+\]\(https?://\S+\)", x) for x in facts["Sources"])):
        raise ValueError("the preview disagrees with itself")
    timed = [t[0][2] for t in tests if t[-1][0] == "ge"]
    return {"foreign": [ET.tostring(e) for e in root[:at_]], "attrs": dict(log.attrib), "kept": [ET.tostring(e) for e in log if tag(e) != "event"], "events": names, "more": names[len(facts["Events"].split(", ")):], "infobase": "".join(bases), "timed": timed,
            "cut": int("".join(cuts) or 0), "extra": extra, "rows": {r["Element"]: r for r in rs}, "text": text[:cut], "profile": profile, "facts": facts}


def previewed(a: Answer, b: Answer, **change: Any) -> bool:
    """A capture preview a against the preview b without the parameter."""
    new, old = preview(a), preview(b)
    was = old["facts"]
    want = {**old, "rows": 0, "facts": new["facts"]}
    for k, v in change.items():
        if k == "profile":
            want.update(profile=v, events=new["events"], timed=new["timed"], cut=new["cut"])
        elif k == "thresholdMs":
            want["cut"] = v * 1000
        elif k in ("historyHours", "rotationMb"):
            want["attrs"] = {**old["attrs"], {"historyHours": "history", "rotationMb": "rotationsize"}[k]: str(v)}
        elif k == "extraEvents":
            want.update(events=old["events"] + [v], more=[v])
        elif k == "infobase":
            want["infobase"] = v
        else:
            want["extra"] = old["extra"] + [{"plans": "plansql", "dbmsLocks": "dbmslocks"}[k]]
    mine = int(new["facts"]["Minimum duration (ms)"]) * 1000
    return ({**new, "rows": 0} == want and all(r == old["rows"].get(k, r) for k, r in new["rows"].items()) and old["attrs"]["location"] and not old["more"]
            and old["cut"] == int(was["Minimum duration (ms)"]) * 1000 and bool(old["timed"]) == (old["cut"] > 0) and ints(was["Retention (hours)"]) == [int(old["attrs"]["history"])]
            and ("thresholdMs" in change or new["cut"] == mine and bool(new["timed"]) == (mine > 0)) and (new["facts"] == was or "profile" in change))
