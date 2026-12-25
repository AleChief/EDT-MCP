"""python3 mcp.py steps.jsonl [ПОРТ]   отправляет вызовы по порядку в запущенную EDT и печатает ответы"""
import json, re, sys, time, urllib.request
URL, SID, N = f"http://127.0.0.1:{sys.argv[2] if len(sys.argv) > 2 else 8765}/mcp", [""], [0]
def rpc(method, params):
    N[0] += 1; h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25", **({"Mcp-Session-Id": SID[0]} if SID[0] else {})}
    q = urllib.request.Request(URL, json.dumps({"jsonrpc": "2.0", "id": N[0], "method": method, "params": params}).encode(), h)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=200) as r:
        SID[0] = r.headers.get("Mcp-Session-Id") or SID[0]; t = r.read().decode()
    return json.loads(t if t.lstrip()[:1] == "{" else [x[5:] for x in t.splitlines() if x.startswith("data:") and len(x) > 6][-1])
def call(tool, args):
    end = time.time() + 90
    while True:
        r = rpc("tools/call", {"name": tool, "arguments": args}); x = r.get("result") or {}; d = x.get("structuredContent")
        t = "\n".join(c.get("text") or (c.get("resource") or {}).get("text") or "<картинка>" for c in x.get("content", [])) or json.dumps(r.get("error"), ensure_ascii=False)
        t = json.dumps(d, ensure_ascii=False) if d is not None and t.startswith("OK - ") else t
        job = re.search(r'jobId[^0-9a-f]{1,8}([0-9a-f-]{36})', t) if re.search(r'Pending:|"status": "running"', t) else None
        if job and tool != "get_job_status": return call("get_job_status", {"jobId": job[1], "waitSeconds": 40})
        if x.get("isError") and re.search(r"(?i)project is building|still being computed|restarting", t) and time.time() < end: time.sleep(0.4); continue
        return bool(x.get("isError")), t
def ready(p):
    for _ in range(300):
        if re.search(rf"\| {p} \| ready", call("list_projects", {})[1]): return
        time.sleep(0.3)
rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "repro", "version": "1"}})
steps = [json.loads(x) for x in open(sys.argv[1], encoding="utf-8") if x.strip()]
def run(s, show=True):
    if "ready" in s: return ready(s["ready"])
    if "sleep" in s: return time.sleep(s["sleep"])
    if "repeat" in s:  # повторять, меняя местами A и B, пока в ответе последнего шага не появится признак; {n} — номер повтора, {line} — номер строки
        for n in range(s["repeat"]):
            v = {k: s.get("BADC"["ABCD".index(k)] if n % 2 else k, "") for k in "ABCD"} | {"n": str(n), "line": str(s.get("line", [0, 0])[0] + n * s.get("line", [0, 0])[1])}
            swap = lambda t: re.sub(r"\{([ABCDn]|line)\}", lambda m: v[m[1]], t)
            out = [(y, *call(y["tool"], y["arguments"])) for y in json.loads(swap(json.dumps(s["steps"], ensure_ascii=False)))]
            if re.search(swap(s["until"]), out[-1][2]): break
        print(f"### повтор {n + 1} из {s['repeat']}\n")
        for y, e, t in out: print("### " + y["tool"] + " " + json.dumps(y["arguments"], ensure_ascii=False) + "\n" + ("[isError] " if e else "") + t.strip() + "\n")
        return
    e, t = call(s["tool"], s["arguments"])
    if show or e: print("### " + s["tool"] + " " + json.dumps(s["arguments"], ensure_ascii=False) + "\n" + ("[isError] " if e else "") + t.strip() + "\n")
for s in steps: run(s, not s.get("quiet"))
