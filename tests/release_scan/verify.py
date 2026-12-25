#!/usr/bin/env python3
"""Перепроверка описанных ошибок и улучшений на любой версии плагина.

  python verify.py --edt КАТАЛОГ                      что осталось в установленном плагине
  python verify.py E02 E05 --edt КАТАЛОГ              только эти, с полными ответами
  python verify.py --edt КАТАЛОГ --release 2.34.0 --also 2.33.0
                                                      два выпуска рядом: что исправлено
  python verify.py --edt КАТАЛОГ --release 2.34.0 --write
                                                      заново собрать ERRORS.md, IMPROVEMENTS.md, issues/ и send.html
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if sys.version_info < (3, 9):
    sys.exit("Нужен Python 3.9 или новее.")

from edtmap import issues, release
from edtmap.edt import Edt
from edtmap.findings import ALL, F

HERE = Path(__file__).resolve().parent
HEAD = re.compile(r"^### (?=[a-z_]+ \{)", re.M)


def replay(edt: Edt, f: F) -> tuple[list[str], int, str]:
    """Ответы на вызовы находки, номер удачного повтора и ошибка подготовки."""
    if "| Repro |" in edt.client.call("list_projects").text:
        edt.client.call("delete_project", {"projectName": "Repro", "confirm": True, "deleteContent": True})
    for name, body in f.files.items():
        p = edt.files / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    todo = edt.files / "steps.jsonl"
    todo.write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in issues.script(f)), encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        r = subprocess.run([sys.executable, str(HERE / "edtmap" / "repro.py"), str(todo), str(edt.port)], capture_output=True, timeout=240, env=env)
        text, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        text, err = "", "нет ответа за 240 секунд"
    g = re.search(r"повтор (\d+) из", text)
    want = len(f.repeat["steps"]) if f.repeat else len(f.calls)
    out = [x.split("\n", 1)[1].strip() for x in HEAD.split(text)[1:]]
    trouble = err[-600:] if len(out) < want else "\n".join(out[:-want]) if len(out) > want else ""
    return out[-want:], int(g[1]) if g else 1, trouble


def visible(f: F, got: list[str], tries: int) -> list[bool | None]:
    """Виден ли признак ошибки в каждом ответе; None — вызов для сравнения."""
    if f.repeat:
        until = json.loads(json.dumps(f.repeat["until"]))
        v = {**f.repeat, "steps": [until]}
        return [None] * (len(got) - 1) + [bool(got and re.search(issues.swap(v, tries - 1)[0], got[-1]))]
    return [None if not c.bad else bool(re.search(c.bad, a, re.S)) for c, a in zip(f.calls, got)]


def verdict(seen: list[bool | None]) -> str:
    known = [x for x in seen if x is not None]
    return "нет" if not any(known) else "есть" if all(known) else "частично"


def run(home: Path, java: Path | None, items: list[F]) -> tuple[str, dict[str, tuple[list[str], int, str]]]:
    box = Path(tempfile.mkdtemp(prefix="edtmap-verify-")).resolve()
    edt = Edt(home, box / "ws", java)
    try:
        edt.wait()
        st = edt.client.call("get_server_status").d
        return f"{st.get('pluginVersion')}|{st.get('edtVersion')}", {f.id: replay(edt, f) for f in items}
    finally:
        edt.stop()
        shutil.rmtree(box, ignore_errors=True)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # иначе EDT останется работать
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*", help="номера находок; по умолчанию все")
    ap.add_argument("--edt", type=Path, help="каталог установленной 1C:EDT; в Linux x86_64 можно не указывать")
    ap.add_argument("--edt-version", default="2026.2", metavar="2026.2", help="какую EDT скачать, если --edt не указан")
    ap.add_argument("--java", type=Path, help="каталог JDK 25, если EDT собрана поверх обычного Eclipse")
    ap.add_argument("--release", metavar="X.Y.Z|latest", help="выпуск плагина; без него проверяется плагин, установленный в --edt")
    ap.add_argument("--also", nargs="*", default=[], metavar="X.Y.Z|имя=КАТАЛОГ_EDT", help="ещё версии для сравнения")
    ap.add_argument("--write", action="store_true", help="пересобрать файлы issue по ответам первой версии")
    ap.add_argument("--commit", default="", help="коммит сборки master для текста issue")
    ap.add_argument("--cache", type=Path, default=HERE / "cache")
    ap.add_argument("--dest", type=Path, default=HERE, help="куда писать файлы при --write")
    args = ap.parse_args()
    ids = {i.upper() for i in args.ids}
    items = [f for f in ALL if not ids or f.id in ids]
    if ids - {f.id for f in ALL}:
        ap.error("нет таких номеров: " + ", ".join(sorted(ids - {f.id for f in ALL})))
    if args.write and args.ids:
        ap.error("--write пересобирает все файлы сразу: без номеров")
    java, cache = args.java.resolve() if args.java else None, args.cache.resolve()
    home = args.edt.resolve() if args.edt else release.base(args.edt_version, java, cache)

    args.edt_version = release.channel_of(home, args.edt_version)

    def find(spec: str) -> tuple[str, Path]:
        name, eq, path = spec.partition("=")
        if eq:
            return name, Path(path).resolve()
        v = release.published() if spec == "latest" else spec.lstrip("v")
        return v, release.with_plugin(home, args.edt_version, release.site(v, cache), v, java, cache)
    first = args.release or ("" if args.edt else "latest")
    homes = [find(first) if first else ("", home), *(find(s) for s in args.also)]
    with ThreadPoolExecutor(3) as pool:
        got = list(pool.map(lambda h: run(h[1], java, items), homes))
    names = [n or g[0].split("|")[0] for (n, _), g in zip(homes, got)]
    table = {f.id: {n: verdict(visible(f, *g[1][f.id][:2])) for n, g in zip(names, got)} for f in items}
    for n, g in zip(names, got):
        for f in items:
            if g[1][f.id][2]:
                print(f"{n} {f.id}: подготовка прошла не полностью: {g[1][f.id][2][:400]}")
    if args.ids:
        for f in items:
            answers, tries, _ = got[0][1][f.id]
            print(f"\n{f.id}. {f.title}: {table[f.id][names[0]]}\nОжидается: {f.expected}")
            calls = [(s["tool"], s["arguments"]) for s in issues.swap(f.repeat, tries - 1)] if f.repeat else [(c.tool, c.args) for c in f.calls]
            for (tool, a), text, bad in zip(calls, answers, visible(f, answers, tries)):
                print(f"\n  {tool} {json.dumps(a, ensure_ascii=False)}\n  [{ {None: 'для сравнения', True: 'ОШИБКА ВИДНА', False: 'ошибки нет'}[bad] }] {text[:3000]}")
    else:
        print("номер  " + "  ".join(f"{n:<10}" for n in names) + "  находка")
        for f in items:
            print(f"{f.id:<6} " + "  ".join(f"{table[f.id][n]:<10}" for n in names) + f"  {f.title}")
    if args.write:
        build = got[0][0].split("|")[1]
        edt = f"EDT {release.CHANNELS.get(build.split('.')[0], build)} ({build}), {platform.system()} {platform.machine()}. Платформы 1С на машине нет: вызовы её не запускают."
        issues.write(args.dest, names, edt, table, {f.id: got[0][1][f.id][:2] for f in items}, args.commit)
        print(f"\nЗаписано: {args.dest / 'ERRORS.md'}, {args.dest / 'IMPROVEMENTS.md'}, {args.dest / 'issues'}, {args.dest / 'send.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
