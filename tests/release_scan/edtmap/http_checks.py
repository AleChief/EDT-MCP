"""Протокол: сессии, чужие источники, битые сообщения, подсказки, ресурсы, второй режим выдачи."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .client import OPENER, PROTOCOL, Client
from .lab import Lab


def raw(url: str, body: Any, head: dict[str, str], method: str = "POST") -> tuple[int, str]:
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body, ensure_ascii=False).encode()
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **head}
    try:
        with OPENER.open(urllib.request.Request(url, data, h, method=method), timeout=10) as r:
            return r.status, r.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(4000).decode("utf-8", "replace")
    except OSError as e:
        return 0, repr(e)


def run(lab: Lab, port: int) -> None:
    c = Client(port)
    init = c.open()
    s = {"Mcp-Session-Id": c.session, "MCP-Protocol-Version": PROTOCOL}
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

    def put(key: str, title: str, ok: bool, got: Any, want: str, sent: str, sev: str = "major") -> None:
        lab.add(f"http.{key}", title, ok, tool="HTTP", area="contract", sev=sev, cause=f"http-{key}", expected=want, actual=f"HTTP {got[0]} {got[1][:500]}" if isinstance(got, tuple) else str(got)[:700], call={"code": sent}, table="Рабочая область")
    put("init", "initialize отвечает правилами работы", "instructions" in init and init.get("serverInfo", {}).get("name") == "edt-mcp-server", init, "serverInfo и instructions", "initialize")
    for key, title, args, want, sent in (("origin", "Чужой Origin отвергнут", (ping, {**s, "Origin": "http://evil.example"}), 403, "ping с Origin: http://evil.example"), ("host", "Чужой Host отвергнут", (ping, {**s, "Host": "evil.example"}), 403, "ping с Host: evil.example"),
                                         ("nosession", "Без сессии запрос отвергнут", (ping, {}), 400, "ping без Mcp-Session-Id"), ("badsession", "Неизвестная сессия отвергнута", (ping, {**s, "Mcp-Session-Id": "x"}), 404, "ping с чужой сессией")):
        g = raw(c.url, args[0], args[1])
        put(key, title, g[0] == want, g, f"HTTP {want}", sent, "crit" if key in ("origin", "host") else "major")
    g = raw(c.url, ping, {**s, "MCP-Protocol-Version": "1999-01-01"})
    put("version", "Неизвестная версия протокола отвергнута", g[0] == 400, g, "HTTP 400, как требует спецификация MCP", "ping с MCP-Protocol-Version: 1999-01-01", "minor")
    g = raw(c.url, b'{"jsonrpc":', s)
    put("badjson", "Битый JSON: код -32700", "-32700" in g[1], g, "ошибка -32700", '{"jsonrpc":')
    g = raw(c.url, {"jsonrpc": "2.0", "id": 1, "method": "нет/такого"}, s)
    put("method", "Неизвестный метод: код -32601", "-32601" in g[1], g, "ошибка -32601", "нет/такого")
    g = raw(c.url, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_modules", "arguments": "строка"}}, s)
    put("arguments", "arguments не объект: вызов отвергнут", "-32602" in g[1] or '"isError":true' in g[1], g, "отказ", 'tools/call list_modules с arguments: "строка"', "minor")
    r = c.rpc("resources/list").get("result", {}).get("resources", [])
    uris = {x["uri"] for x in r}
    put("resources", "Справка каждого инструмента есть среди ресурсов", all(f"guide://{t}" in uris for t in c.tools), sorted(t for t in c.tools if f"guide://{t}" not in uris) or "все есть", "guide:// для каждого инструмента", "resources/list")
    p = Client(port, path="/mcp/plaintext")
    p.open()
    a = p.call("list_projects", {"format": "json"})
    put("plaintext", "Режим plaintext отдаёт JSON текстом", '"projects"' in a.text, a.text, "полный JSON в тексте ответа", "/mcp/plaintext list_projects format=json")
