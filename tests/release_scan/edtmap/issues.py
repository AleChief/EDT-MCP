"""Файлы для отправки: ERRORS.md, IMPROVEMENTS.md, issues/<номер>.md и send.html.

Поля те же, что в формах проекта .github/ISSUE_TEMPLATE/bug.yml и feature.yml: свободные issue там отключены.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .findings import ERRORS, IMPROVEMENTS, OBSERVED, F

HERE = Path(__file__).resolve().parent
REPO = "https://github.com/DitriXNew/EDT-MCP"
DATE = "25.12.2026"
BUG = {"tools": "Tools", "area": "Area", "versions": "Versions", "steps": "Steps to reproduce", "expected": "Expected result", "actual": "Actual result", "language": "Configuration language", "risk": "Risk", "cases": "Cases a fix must cover", "checked": "What was checked", "related": "Related issues"}
FEATURE = {"kind": "Kind", "area": "Area", "problem": "Problem", "proposal": "Proposed contract", "cases": "Acceptance cases", "platform": "Platform building blocks", "risk": "Risk", "related": "Related issues"}
SAY = {"есть": "повторяется", "частично": "повторяется частично", "нет": "не повторяется"}


def swap(r: dict, n: int) -> list[dict]:
    """Шаги повтора номер n с подставленными именами: так же, как в repro.py."""
    v = {k: r.get("BADC"["ABCD".index(k)] if n % 2 else k, "") for k in "ABCD"} | {"n": str(n), "line": str(r.get("line", [0, 0])[0] + n * r.get("line", [0, 0])[1])}
    return json.loads(re.sub(r"\{([ABCDn]|line)\}", lambda m: v[m[1]], json.dumps(r["steps"], ensure_ascii=False)))


def script(f: F) -> list[dict]:
    """Все шаги для repro.py."""
    return [*f.setup, *([f.repeat] if f.repeat else []), *({"tool": c.tool, "arguments": c.args} for c in f.calls)]


def line(tool: str, args: dict) -> str:
    return json.dumps({"tool": tool, "arguments": args}, ensure_ascii=False)


def steps(f: F, tries: int) -> str:
    out = [f"// файл {k} в разрешённой папке scan:\n{v.rstrip()}\n// вызов:" for k, v in f.files.items()]
    pause = [s for s in f.setup if "sleep" in s]
    out += [line(s["tool"], s["arguments"]) for s in f.setup if "tool" in s]
    if pause:
        out.append("// подождать несколько секунд, пока EDT закончит проверку")
    if f.repeat:
        shown = min(max(tries, 1), 3)
        out += [line(s["tool"], s["arguments"]) for n in range(shown) for s in swap(f.repeat, n)]
        out.append("// без пауз между вызовами; если сбоя нет, продолжить в том же порядке")
    return "\n".join(out + [line(c.tool, c.args) for c in f.calls])


def clip(text: str, cut: int) -> str:
    return text[:cut].rstrip() + (" …" if len(text) > cut else "")


def shown(f: F, got: list[str], tries: int) -> str:
    calls = [(s["tool"], s["arguments"], "", 900) for s in swap(f.repeat, tries - 1)][-2:] if f.repeat else [(c.tool, c.args, c.note, c.cut) for c in f.calls]
    return "\n\n".join(f"### {t} {json.dumps(a, ensure_ascii=False)}" + (f"   ({note})" if note else "") + "\n" + clip(x, cut) for (t, a, note, cut), x in zip(calls, got[-len(calls):]))


def fields(f: F, bug: bool, versions: list[str], edt: str, row: dict[str, str], got: list[str], tries: int, commit: str) -> dict[str, str]:
    answers = f"````\n{shown(f, got, tries)}\n````"
    state = ", ".join(f"{'master ' + commit if v == 'master' and commit else v} — {SAY[row[v]]}" for v in versions)
    where = f" Номера строк — для коммита {commit}." if commit and re.search(r"\.java:\d", f.checked) else ""
    checked = f"{f.checked}{where}\n\nВозможное решение: {f.fix[0].lower() + f.fix[1:]}"
    if bug:
        again = f"\n\nСбой зависит от скорости машины. В этом прогоне он появился на повторе {tries}." if f.repeat else ""
        names = list(dict.fromkeys([t.strip(",:") for t in f.title.split(":")[0].split() if re.fullmatch(r"[a-z_]+_[a-z_]+,?", t)] or [f.calls[0].tool]))
        return {"tools": ", ".join(names), "area": f.area, "versions": f"EDT-MCP: {state}. {edt}", "steps": steps(f, tries), "expected": f.expected, "actual": f"{f.text}{again}\n\n{answers}",
                "language": "Russian script variant", "risk": f.risk, "cases": f.cases, "checked": checked, "related": f.related}
    return {"kind": "enhancement (extends the contract of an existing tool)", "area": f.area, "problem": f"{f.text}\n\nEDT-MCP: {state}. {edt}\n\n```json\n{steps(f, tries)}\n```\n\n{answers}", "proposal": f.expected, "cases": f.cases, "platform": checked, "risk": f.risk, "related": f.related}


def markdown(values: dict[str, str], bug: bool) -> str:
    """Тот же вид, в каком GitHub сохраняет заполненную форму."""
    names = BUG if bug else FEATURE
    return "\n\n".join(f"### {names[k]}\n\n" + (f"```json\n{v}\n```" if k == "steps" else v or "_No response_") for k, v in values.items()) + "\n"


def write(dest: Path, versions: list[str], edt: str, table: dict[str, dict[str, str]], answers: dict[str, tuple[list[str], int]], commit: str) -> None:
    (dest / "issues").mkdir(parents=True, exist_ok=True)
    for old in (dest / "issues").glob("*.md"):
        old.unlink()
    pages = []
    cell = lambda s: s.replace("|", "\\|")  # noqa: E731
    for name, title, lead, items in (("ERRORS.md", "Ошибки", "Ответ неверный, действие не выполнено или отказ вводит в заблуждение.", ERRORS), ("IMPROVEMENTS.md", "Улучшения", "Инструмент работает как описан, но агенту приходится делать лишние вызовы или догадываться.", IMPROVEMENTS)):
        bug = name == "ERRORS.md"
        live = [f for f in items if any(table[f.id][v] != "нет" for v in (versions[0], "master") if v in versions)]
        out = [f"# {title} EDT-MCP {versions[0]}", "", f"{lead} Каждый пункт — готовый issue: поля те же, что в форме проекта. Похожие темы искал {DATE} среди открытых и закрытых issue. Близкие названы в тексте.", "",
               f"Проверить пункт: `python3 verify.py {items[0].id} --edt КАТАЛОГ_EDT`. Отправить: откройте `send.html`.", ""]
        if "master" in versions:
            out += [f"Столбец «master» — моя сборка коммита {commit}: видно, что ещё не исправлено.", ""]
        out += ["| № | " + ("Важность | " if bug else "") + "Суть | " + " | ".join(versions) + " |", "|---|" + ("---|" if bug else "") + "---|" + "---|" * len(versions)]
        out += [f"| [{f.id}](issues/{f.id}.md) | " + (f"{f.sev} | " if bug else "") + f"{cell(f.title)} | " + " | ".join(table[f.id][v] for v in versions) + " |" for f in live] + [""]
        for f in live:
            got, tries = answers[f.id]
            v = fields(f, bug, versions, edt, table[f.id], got, tries, commit)
            (dest / "issues" / f"{f.id}.md").write_text(markdown(v, bug), encoding="utf-8")
            calls = [(s["tool"], s["arguments"], "") for s in swap(f.repeat, 0)] if f.repeat else [(c.tool, c.args, c.note) for c in f.calls]
            out += [f"## {f.id}. {f.title}", "", f.text, "", "Вызовы:", "", *[f"- `{t}` `{json.dumps(a, ensure_ascii=False)}`" + (f": {n}" if n else "") for t, a, n in calls], "", f"Ожидается: {f.expected}", "", f"Проверено: {f.checked}", "", f"Возможное решение: {f.fix}", "",
                    *([f"Рядом: {f.related}", ""] if f.related else []), f"[Все поля issue с ответами сервера](issues/{f.id}.md) · [отправить](send.html#{f.id})", ""]
            pages.append({"id": f.id, "kind": title, "form": "bug.yml" if bug else "feature.yml", "title": f.title, "text": f.text.split("\n\n")[0], "sev": f.sev if bug else "", "body": markdown(v, bug),
                          "fields": [[k, (BUG if bug else FEATURE)[k], x] for k, x in v.items() if x]})
        if bug:
            out.append(OBSERVED)
        text = re.sub(r"(?<![\w/&\[])#(\d{3,4})\b", rf"[#\1]({REPO}/issues/\1)", "\n".join(out))
        (dest / name).write_text(text, encoding="utf-8")
    data = json.dumps(pages, ensure_ascii=False).replace("</", "<\\/")
    page = (HERE / "send.html").read_text(encoding="utf-8")
    (dest / "send.html").write_text(page.replace("/*DATA*/null", data).replace("{VERSION}", versions[0]), encoding="utf-8")
