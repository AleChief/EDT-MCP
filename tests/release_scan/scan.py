#!/usr/bin/env python3
"""Карта EDT-MCP: что отвалилось в инструментах, параметрах, ответах и записи в проект.

  python scan.py --edt "C:\\1C\\1CE\\components\\1c-edt-2027.1.0-x86_64"     проверить плагин, который уже установлен в этой EDT
  python scan.py --edt КАТАЛОГ --release 2.33.0 --baseline 2.32.1       поставить два выпуска в копии EDT и сравнить
  python scan.py --edt КАТАЛОГ --site ./repository --name main          своя сборка плагина (папка p2 или zip)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import signal
import sys
import tempfile
import time
import zipfile
from pathlib import Path

if sys.version_info < (3, 9):
    sys.exit("Нужен Python 3.9 или новее.")

from edtmap import checks, edits, extras, findings, http_checks, model, release, report, selftest, static_java
from edtmap.edt import Edt
from edtmap.effects import DEMO, EXT
from edtmap.lab import Lab

HERE = Path(__file__).resolve().parent


def known() -> list[dict]:
    out = json.loads((HERE / "known_issues.json").read_text(encoding="utf-8"))
    sent = json.loads((HERE / "sent.json").read_text(encoding="utf-8")) if (HERE / "sent.json").is_file() else {}
    return out + [{"url": sent.get(f.id) or f"issues/{f.id}.md", "title": f"{f.id}. {f.title}", "checks": f.checks} for f in findings.ALL if f.checks]


def files(edt: Edt) -> None:
    """Эталонная выгрузка, расширение и журналы в разрешённой папке scan."""
    for folder, content in (("cf", model.dump_files()), ("cfe", model.extension_files()), ("old", {"Configuration.xml": findings.DUMP}), ("", model.event_log()), ("", model.tech_log())):
        for rel, body in content.items():
            p = edt.files / folder / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))


def scan(home: Path, java: Path | None, source: Path | None, name: str, keep: bool, quick: bool) -> dict:
    started = time.monotonic()
    box = Path(tempfile.mkdtemp(prefix="edtmap-")).resolve()
    edt = Edt(home, box / "ws", java)
    try:
        print(f"Запускаю EDT из {home}", flush=True)
        edt.wait()
        files(edt)
        lab = Lab(edt.client, known())
        st = lab.call("get_server_status").d
        version, build = st.get("pluginVersion") or "", st.get("edtVersion") or ""
        if not build.startswith("2"):  # старые выпуски называют версию Eclipse, а не EDT
            build = next((p.name.split("_")[-1].removesuffix(".jar") for p in sorted((home / "plugins").glob("com._1c.g5.v8.dt.core_*"))), build)
        channel = release.CHANNELS.get(build.split(".")[0], build)
        print(f"  плагин {version}, EDT {channel} ({build}), инструментов {len(lab.schema)}", flush=True)

        def load(project: str, folder: str, **more: str) -> object:
            a = lab.call("import_configuration_from_xml", {"projectName": project, "importPath": folder, "waitSeconds": 45, **({} if more else {"platformVersion": "8.5.1"}), **more}, again=True)
            if not a.error:
                edits.Project(lab, edt, project).ready()
            return a
        a = load(DEMO, "scan/cf")
        if a.error and "does not exist" in a.text:
            lab.root = str(edt.files)
            a = load(DEMO, "scan/cf")
        lab.add("import.demo", "Эталонная конфигурация загружена из XML", not a.error, tool="import_configuration_from_xml", param="importPath", area="edit", sev="crit", cause="answer-error", call=a, expected="проект Demo готов")
        if a.error:
            raise SystemExit("EDT не загрузила эталон. Эталону нужна поддержка платформы 8.5.1: если её нет в этой EDT, установите её как компонент EDT. Ответ инструмента: " + a.text[:700])
        a = load(EXT, "scan/cfe", baseProjectName=DEMO)
        lab.add("import.extension", "Расширение загружено из XML", not a.error, tool="import_configuration_from_xml", param="baseProjectName", area="edit", cause="answer-error", call=a, expected="проект DemoExt готов")
        tags = edt.ws / DEMO / ".settings/metadata-tags.yaml"
        tags.parent.mkdir(exist_ok=True)
        tags.write_text(model.TAGS, encoding="utf-8")
        edits.Project(lab, edt, DEMO).ready()
        time.sleep(3)  # фоновые проверки EDT дописывают маркеры

        def step(title: str, *run: object) -> None:
            t = time.monotonic()
            for f in run:
                f()  # type: ignore[operator]
            print(f"  {title}: {time.monotonic() - t:.0f} с", flush=True)
            if not edt.alive():
                lab.add("server.alive", f"EDT отвечает после шага «{title}»", False, area="tool", sev="crit", cause="server-down", table="Рабочая область", expected="сервер отвечает на /health", actual="ответа нет")
                raise ConnectionError(title)
        w = edits.Project(lab, edt, edits.W)
        try:
            step("ответы", *[lambda f=f: f(lab) for f in (checks.base, checks.params, checks.negative, checks.objects, checks.properties, checks.forms, checks.modules, checks.calls, checks.queries, checks.extension, checks.descriptions)], lambda: selftest.run(lab), lambda: http_checks.run(lab, edt.port), lambda: extras.run(lab))
            if not quick:
                step("правки кода и переименования", lambda: load(edits.W, "scan/cf"), lambda: edits.modules(lab, w), lambda: edits.debug(lab, w), lambda: edits.fresh(lab, w))
                step("переименования подряд", lambda: load("Race", "scan/cf"), lambda: edits.rename(lab, edits.Project(lab, edt, "Race")), lambda: edits.race(lab, edits.Project(lab, edt, "Race")))
                step("объекты и формы", lambda: edits.kinds(lab, w), lambda: edits.structure(lab, w, edt), lambda: edits.formwork(lab, w))
                step("выгрузка, проекты, расширение, git", lambda: edits.projects(lab, edt, load), lambda: edits.adopt(lab, edt, EXT), lambda: edits.git(lab, edt))
                step("свойства", lambda: load("Props", "scan/cf"), lambda: edits.properties(lab, edits.Project(lab, edt, "Props")))
        except ConnectionError:
            pass
        checks.contract(lab)
        checks.uncovered(lab)
        bad = sorted(x for x in set(edt.errors()) if "Infobase connection" not in x)  # сервера 1С и не должно быть
        place = lambda b: re.search(r" ← \S*?([A-Z][\w$]*\.[\w$]+)\(", b)  # noqa: E731
        for x in {re.split(r"[:\s]", b)[0].rsplit(".", 1)[-1] + ("." + place(b)[1] if place(b) else ""): b for b in bad}.items():  # type: ignore[index]
            lab.add(f"log.{x[0]}", f"{x[0]} в журнале EDT", False, area="source", sev="minor", cause="log-errors", table="Рабочая область", expected="исключений нет", actual=x[1])
        if not bad:
            lab.add("log.errors", "Плагин не пишет исключений в журнал EDT", True, area="source", table="Рабочая область", expected="исключений нет")
        static = static_java.run(source, lab.schema) if source else {"tools": {}}
        return report.build(lab, static, name or version, channel, time.monotonic() - started)
    finally:
        edt.stop()
        if keep:
            print(f"Временная папка сохранена: {box}")
        else:
            shutil.rmtree(box, ignore_errors=True)


def save(rep: dict, diff: dict | None, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (folder / "summary.txt").write_text(report.summary(rep, diff) + "\n", encoding="utf-8")
    report.html(rep, diff, folder / "map.html")
    return report.drafts(rep, diff, folder / "new_issues")


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # иначе EDT останется работать
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--edt", type=Path, help="каталог установленной 1C:EDT, где лежит 1cedt; в Linux x86_64 можно не указывать")
    ap.add_argument("--edt-version", default="2026.2", metavar="2026.2", help="какую EDT скачать, если --edt не указан, и к какому сайту обновлений обращаться")
    ap.add_argument("--java", type=Path, help="каталог JDK 25; нужен, только если EDT собрана поверх обычного Eclipse")
    ap.add_argument("--release", metavar="X.Y.Z|latest", help="выпуск плагина: будет поставлен в копию EDT")
    ap.add_argument("--site", type=Path, help="своя сборка плагина: папка p2 или MCP-EDT.*.zip")
    ap.add_argument("--source", type=Path, help="исходники плагина для колонки «Код»; для выпусков скачиваются сами")
    ap.add_argument("--name", default="", help="имя отчёта; по умолчанию версия плагина")
    ap.add_argument("--baseline", metavar="X.Y.Z|report.json|no", help="с чем сравнить: выпуск, готовый отчёт или no; по умолчанию предыдущий выпуск, если указан --release")
    ap.add_argument("--quick", action="store_true", help="только ответы, без записи в проект")
    ap.add_argument("--out", type=Path, default=HERE / "results", help="папка отчётов")
    ap.add_argument("--cache", type=Path, default=HERE / "cache", help="папка скачанного и копий EDT")
    ap.add_argument("--fresh", action="store_true", help="прогнать прошлую версию заново, даже если её отчёт уже есть")
    ap.add_argument("--keep", action="store_true", help="не удалять временную папку")
    args = ap.parse_args()
    args.out, args.cache = args.out.resolve(), args.cache.resolve()
    java = args.java.resolve() if args.java else None
    home = args.edt.resolve() if args.edt else None
    if home is None:
        home = release.base(args.edt_version, java, args.cache)
        args.release = args.release or ("" if args.site else "latest")

    args.edt_version = release.channel_of(home, args.edt_version)

    def prepared(version: str) -> tuple[Path, Path]:
        plugin = release.site(version, args.cache)
        return release.with_plugin(home, args.edt_version, plugin, version, java, args.cache), release.source(version, args.cache)

    version = ""
    if args.site:
        site = args.site.resolve()
        if site.is_file():
            box = args.cache / f"site-{site.stem}"
            zipfile.ZipFile(site).extractall(box)
            site = box
        version = args.name or "своя-сборка"
        target, source = release.with_plugin(home, args.edt_version, site, version, java, args.cache), args.source
    elif args.release:
        version = release.published() if args.release == "latest" else args.release.lstrip("v")
        target, source = prepared(version)
    else:
        target, source = home, args.source

    base = None
    if args.baseline and args.baseline.endswith(".json"):
        base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    elif args.baseline != "no" and (args.baseline or args.release):
        prev = (args.baseline or release.published(version)).lstrip("v")
        ready = args.out / prev / "report.json"
        if ready.is_file() and not args.fresh:
            base = json.loads(ready.read_text(encoding="utf-8"))
        else:
            old_home, old_source = prepared(prev)
            base = scan(old_home, java, old_source, prev, args.keep, args.quick)
            save(base, None, args.out / prev)

    rep = scan(target, java, source.resolve() if source else None, args.name or version, args.keep, args.quick)
    diff = report.compare(rep, base) if base else None
    folder = args.out / re.sub(r"[^\w.-]", "_", rep["version"])
    new = save(rep, diff, folder)
    print()
    print(report.summary(rep, diff))
    print(f"\nКарта: {folder / 'map.html'}")
    if new:
        print(f"Черновики issue по новым причинам ({len(new)}): {folder / 'new_issues'}")
    crashed = any(c["cause"] == "server-down" and c["status"] == "fail" for c in rep["checks"])
    return 2 if crashed else 1 if diff and diff["regressed"] else 0


if __name__ == "__main__":
    sys.exit(main())
