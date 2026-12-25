"""Сборка отчёта, сравнение с прошлой версией, HTML-карта и черновики issue."""

from __future__ import annotations

import datetime
import json
import os
import platform
import re
from pathlib import Path
from typing import Any

from . import model
from .causes import cause
from .lab import AREAS, SOURCES, Lab
from .units import GROUPS

HERE = Path(__file__).resolve().parent
SEV = {"crit": 0, "major": 1, "minor": 2}


# Итог этих проверок зависит от скорости машины: в сравнение версий они не входят, на карте остаются.
LUCK = ("fresh.", "timeout.", "speed.", "rename.race")


def build(lab: Lab, static: dict[str, Any], version: str, edt: str, seconds: float) -> dict[str, Any]:
    seen: dict[str, int] = {}
    for c in lab.checks:
        n = seen[c["id"]] = seen.get(c["id"], 0) + 1
        if n > 1:
            c["id"] += f"#{n}"
        c["at"] = c.get("at") or default_at(c, static)
        if not c["at"]:
            del c["at"]
    return {"format": 1, "version": version, "edt": edt, "version_line": f"EDT-MCP {version}, EDT {edt}", "platform": f"{platform.system()} {platform.machine()}",
            "date": datetime.datetime.now().astimezone().isoformat(timespec="minutes"), "seconds": round(seconds, 1), "calls": lab.count,
            "schema": {n: {"description": t["description"], "params": {p: {"type": kind(s), "description": s.get("description") or "", "enum": enum(s)} for p, s in t["params"].items()}, "required": t["required"], "write": t["write"]} for n, t in sorted(lab.schema.items())},
            "static": static, "checks": sorted(lab.checks, key=lambda c: c["id"]), "answers": lab.snap}


def default_at(c: dict[str, Any], static: dict[str, Any]) -> str | None:
    t = static.get("tools", {}).get(c.get("tool") or "")
    return ((t["params"].get(c.get("param") or "") or {}).get("at") or f"{t['handler']['file']}:{t['handler']['line']}") if t else None


def kind(s: dict[str, Any]) -> str:
    t = s.get("type") or next((x.get("type") for x in s.get("anyOf", []) if x.get("type") != "null"), None) or "любой"
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "любой")
    if t == "array":
        return f"array<{kind(s.get('items') or {})}>"
    return t


def enum(s: dict[str, Any]) -> list[Any]:
    return s.get("enum") or (s.get("items") or {}).get("enum") or []


# ─────────────────────────── сравнение версий ───────────────────────────────

def compare(new: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    a, b = {c["id"]: c for c in old["checks"]}, {c["id"]: c for c in new["checks"]}
    failed = lambda c: c and c["status"] == "fail"  # noqa: E731
    a, b = ({i: c for i, c in x.items() if not i.startswith(LUCK)} for x in (a, b))
    out: dict[str, Any] = {"old": old["version"], "new": new["version"], "old_edt": old["edt"], "new_edt": new["edt"],
                           "regressed": [i for i, c in b.items() if failed(c) and i in a and a[i]["status"] == "pass"],
                           "appeared": [i for i, c in b.items() if failed(c) and i not in a],
                           "fixed": [i for i, c in a.items() if failed(c) and i in b and b[i]["status"] == "pass"],
                           "gone": [i for i, c in a.items() if c["status"] == "pass" and i not in b]}
    schema = []
    for t in sorted(set(old["schema"]) | set(new["schema"])):
        x, y = old["schema"].get(t), new["schema"].get(t)
        if not x or not y:
            schema.append({"tool": t, "what": "новый инструмент" if y else "инструмент убран", "bad": not y})
            continue
        for p in sorted(set(x["params"]) | set(y["params"])):
            m, n = x["params"].get(p), y["params"].get(p)
            if not m or not n:
                schema.append({"tool": t, "param": p, "what": "новый параметр" if n else "параметр убран", "bad": not n or p in y["required"]})
            else:
                for key, title in (("type", "тип"), ("enum", "список значений"), ("description", "описание")):
                    if m[key] != n[key]:
                        schema.append({"tool": t, "param": p, "what": f"изменилось: {title}", "bad": key == "type", "old": m[key], "new": n[key]})
        for p in sorted(set(x["required"]) ^ set(y["required"])):
            if p in x["params"] and p in y["params"]:
                schema.append({"tool": t, "param": p, "what": "стал обязательным" if p in y["required"] else "больше не обязателен", "bad": p in y["required"]})
        if x["description"] != y["description"]:
            schema.append({"tool": t, "what": "изменилось описание инструмента", "bad": False, "old": x["description"], "new": y["description"]})
    answers = []
    for key in sorted(set(old["answers"]) & set(new["answers"])):
        x, y = old["answers"][key], new["answers"][key]
        if x["answer"] == y["answer"]:
            continue
        answers.append({"tool": y["tool"], "args": y["args"], "old": x["answer"][:2500], "new": y["answer"][:2500], "delta": delta(x["answer"], y["answer"])})
    out.update(schema=schema, answers=answers)
    return out


def delta(old: str, new: str) -> list[str]:
    x, y = old.split("\n"), new.split("\n")
    return [f"− {i}"[:220] for i in x if i.strip() and i not in set(y)][:8] + [f"+ {i}"[:220] for i in y if i.strip() and i not in set(x)][:8]


# ─────────────────────────── группы по причинам ─────────────────────────────

def groups(rep: dict[str, Any], diff: dict[str, Any] | None) -> list[dict[str, Any]]:
    reg = set(diff["regressed"]) if diff else set()
    out: dict[str, dict[str, Any]] = {}
    for c in rep["checks"]:
        if c["status"] != "fail":
            continue
        g = out.setdefault(c["cause"], {"cause": c["cause"], **cause(c["cause"]), "checks": [], "sev": "minor", "regressed": 0, "new": 0})
        if g["title"] == c["cause"]:
            g["title"] = c["title"]
        g["checks"].append(c["id"])
        g["sev"] = min(g["sev"], c["sev"], key=SEV.get)
        g["regressed"] += c["id"] in reg
        g["new"] += not c.get("known")
    return sorted(out.values(), key=lambda g: (-g["regressed"], g["kind"] != "bug", SEV[g["sev"]], -len(g["checks"])))


def summary(rep: dict[str, Any], diff: dict[str, Any] | None) -> str:
    n = {s: sum(c["status"] == s for c in rep["checks"]) for s in ("pass", "fail", "skip")}
    lines = [f"{rep['version_line']}: проверок {len(rep['checks'])}, порядок {n['pass']}, сбои {n['fail']}, без проверки {n['skip']}. Вызовов {rep['calls']}, {rep['seconds']} с."]
    by = {c["id"]: c for c in rep["checks"]}
    if diff:
        lines.append(f"По сравнению с {diff['old']} на EDT {diff['old_edt']}: отвалилось {len(diff['regressed'])}, новые сбои {len(diff['appeared'])}, исправлено {len(diff['fixed'])}, "
                     f"изменений в схеме {len(diff['schema'])}, изменившихся ответов {len(diff['answers'])}.")
        tools: dict[str, int] = {}
        for i in diff["regressed"]:
            k = by[i].get("tool") or by[i].get("table") or by[i]["title"]
            tools[k] = tools.get(k, 0) + 1
        for k, v in sorted(tools.items(), key=lambda x: -x[1]):
            lines.append(f"  отвалилось  {k}: {v}")
    lines.append("")
    for g in groups(rep, diff):
        mark = "отвалилось" if g["regressed"] else {"crit": "ошибка!", "major": "ошибка", "minor": "мелочь"}[g["sev"]] if g["kind"] == "bug" else "улучшение"
        lines.append(f"  {mark:<11} {g['regressed'] or len(g['checks']):>3}  {g['title']}" + ("" if g["new"] else "  (уже описано)"))
    return "\n".join(lines)


# ─────────────────────────── черновики issue ────────────────────────────────

def drafts(rep: dict[str, Any], diff: dict[str, Any] | None, out: Path) -> list[Path]:
    """По файлу на причину, которой нет ни в known_issues.json, ни в findings. Готово к отправке как есть."""
    by = {c["id"]: c for c in rep["checks"]}
    reg = set(diff["regressed"]) if diff else set()
    files = []
    if out.is_dir():
        for p in out.glob("*.md"):
            p.unlink()
    for g in groups(rep, diff):
        fresh = [by[i] for i in g["checks"] if not by[i].get("known")]
        if not fresh or g["cause"].startswith(("scanner", "no-check")):
            continue
        fresh.sort(key=lambda c: (c["id"] not in reg, SEV[c["sev"]]))
        body = [f"# {g['title']}", "", f"**Версия:** {rep['version_line']}, {rep['platform']}.", "", g["why"], ""]
        if any(c["id"] in reg for c in fresh):
            body += [f"В {diff['old']} эти же вызовы работали верно.", ""]
        for c in fresh[:6]:
            body += [f"**{c['title']}**" + (f" (`{c['tool']}`)" if c.get("tool") else ""), ""]
            call = c.get("call") or {}
            if call.get("tool"):
                body += ["```json", json.dumps({"tool": call["tool"], "arguments": call["args"]}, ensure_ascii=False), "```", ""]
            elif call.get("code"):
                body += ["```", call["code"], "```", ""]
            body += [f"Ожидается: {c['expected']}", "", "Сейчас:", "", "````", c["actual"][:700], "````", ""]
            if c.get("at"):
                body += [f"Код: `{c['at']}`", ""]
        rest = fresh[6:]
        if rest:
            body += ["То же самое:", "", *[f"- `{c.get('tool') or c.get('table') or c.get('lang') or c['title']}`" + (f", `{c['param']}`" if c.get("param") else "") for c in rest], ""]
        out.mkdir(parents=True, exist_ok=True)
        p = out / (re.sub(r"[^a-zA-Z0-9_.-]", "_", g["cause"]) + ".md")
        p.write_text("\n".join(body), encoding="utf-8")
        files.append(p)
    return files


# ─────────────────────────── HTML ───────────────────────────────────────────

def html(rep: dict[str, Any], diff: dict[str, Any] | None, out: Path) -> None:
    data = {k: rep[k] for k in ("version", "version_line", "platform", "date", "seconds", "calls", "schema", "checks")}
    data["static"], data["sources"], data["groups_of"], data["kinds"] = rep["static"], SOURCES, GROUPS, [[k.en, k.ru] for k in model.KINDS.values()]
    # ссылки на готовые тексты: из папки отчёта в send.html рядом со scan.py
    root = os.path.relpath(HERE.parent, out.resolve().parent).replace(os.sep, "/") if out.resolve().drive == HERE.drive else HERE.parent.as_uri()
    data["checks"] = [{**c, "known": {**c["known"], "url": re.sub(r"^issues/(\w+)\.md$", root + r"/send.html#\1", c["known"]["url"])}} if c.get("known") else c for c in data["checks"]]
    data["areas"], data["groups"], data["diff"] = AREAS, groups(rep, diff), diff
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\!--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    page = (HERE / "template.html").read_text(encoding="utf-8")
    out.write_text(page.replace("/*DATA*/null", text), encoding="utf-8")
