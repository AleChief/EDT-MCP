"""Проверка самих проверок: ответ без параметра не должен проходить проверку этого параметра."""

from __future__ import annotations

from . import checks
from .effects import EFFECTS
from .lab import Lab


def run(lab: Lab) -> None:
    blind = []
    for e in EFFECTS:
        if not lab.has(e.tool, e.param) or e.param in lab.schema[e.tool]["required"] or e.value in ("ru", "Demo") or (e.tool, e.param) in OK:
            continue
        b = lab.call(e.tool, checks.with_project(lab, e.tool, e.rest))
        try:
            if e.test(b, b):
                blind.append(f"{e.tool}.{e.param}")
        except Exception:  # noqa: BLE001 — на ответе без параметра проверка и не должна проходить
            pass
    lab.add("scanner.effects", "Проверки параметров не проходят без самого параметра", not blind, area="source", sev="minor", cause="scanner", table="Рабочая область", expected="каждая отличает ответ с параметром от ответа без него", actual=", ".join(blind))


# Здесь значение совпадает с тем, что действует по умолчанию: проверяется, что вызов не ломается.
OK = {("list_common_pictures", "limit"), ("validate_xdto_package", "limit"), ("get_form_layout_snapshot", "refresh"), ("get_method_call_hierarchy", "exactTotal"), ("get_bm_activity", "maxFrames"), ("list_configurations", "type"), ("list_breakpoints", "projectName"), ("search_in_dcs", "objectFqns"),
      ("get_problem_summary", "top"), ("get_markers", "objectFqns"), ("edt_dialog", "action"), ("find_references", "scope"), ("validate_query", "dcsMode")}
