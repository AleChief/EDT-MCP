"""Сервер: задания, наборы инструментов, поиск по смыслу, скорость."""

from __future__ import annotations

import re
import time

from .effects import DEMO
from .lab import Lab


def run(lab: Lab) -> None:
    a = lab.call("export_configuration_to_xml", {"projectName": DEMO, "outputPath": "scan/job", "waitSeconds": 0}, again=True, follow=False)
    job = re.search(r"jobId[^0-9a-f]*([0-9a-f-]{36})", a.full())
    if job:
        b = lab.call("get_job_status", {"jobId": job[1], "waitSeconds": 45}, again=True)
        lab.add("job.poll", "Долгая операция отвечает номером, результат приходит по нему", "done" in b.text and not b.error, tool="get_job_status", param="jobId", cause="job-wrong", call=b, expected="status: done и результат")
        c = lab.call("cancel_job", {"jobId": job[1], "confirm": True}, again=True)
        lab.add("job.cancel", "Отмена законченного задания объяснена", re.search(r"done|finished|already|terminal|completed", c.full(), re.I) is not None, tool="cancel_job", param="jobId", sev="minor", cause="job-wrong", call=c, expected="сказано, что задание уже закончено")
    a = lab.call("get_job_status", {"jobId": "нет"}, again=True)
    lab.add("job.unknown", "Неизвестное задание отвергнуто", a.error, tool="get_job_status", param="jobId", cause="unknown-name", call=a, expected="отказ")
    a = lab.call("enable_toolset", {"toolsets": ["нет_такого"]}, again=True)
    lab.add("toolset.unknown", "Неизвестный набор отвергнут", a.error or "нет_такого" in a.full(), tool="enable_toolset", param="toolsets", sev="minor", cause="bad-value", call=a, expected="отказ или имя среди неизвестных")
    lab.call("semantic_index", {"action": "start"}, again=True, follow=False)
    for _ in range(40):
        a = lab.call("semantic_search", {"query": "Пересчитать", "projects": [DEMO], "top": 3}, again=True)
        if "Пересчитать" in a.text.split("Keyword", 1)[-1] and not a.error:
            break
        time.sleep(0.5)
    lab.add("semantic.exact", "Поиск по имени метода находит метод", "CommonModule.Цены" in a.t, tool="semantic_search", param="query", cause="semantic-wrong", call=a, expected="CommonModule.Цены, метод Пересчитать")
    for tool, args in (("find_references", {"objectFqn": "Catalog.Номенклатура"}), ("search_in_code", {"query": "Экспорт"}), ("get_method_call_hierarchy", {"fqn": "CommonModule.ОбщегоНазначения", "methodName": "ОкруглитьСумму", "depth": 5}), ("get_metadata_details", {"objectFqns": ["Document.ЗаказПокупателя"], "full": True})):
        t = time.monotonic()
        a = lab.call(tool, {"projectName": DEMO, **args}, again=True)
        dt = time.monotonic() - t
        lab.add(f"speed.{tool}", f"{tool}: повторный ответ быстрее пяти секунд", dt < 5, tool=tool, sev="minor", cause="slow", call=a, expected="меньше 5 с на маленькой конфигурации", actual=f"{dt:.1f} с")
