"""Node inventory of an n8n workflow JSON (+ optional execution detail from the n8n API): type, called SQL procedure / endpoint, error behaviour, and - when an
execution is given - the number of calls (items) and the measured time of each node. Writes Markdown + JSON.
Usage: python -I -B workflow_inventory.py <workflow.json> <out_prefix> [<execution.json from GET /executions/{id}?includeData=true>]"""
import json
import re
import sys


def describe(n):
    p, t = n["parameters"], n["type"].split(".")[-1]
    call = ""
    if t == "microsoftSql":
        call = ", ".join(re.findall(r"EXEC\s+([\w.]+)", p.get("query", "")))
    elif t == "httpRequest":
        call = p.get("method", "GET") + " " + re.sub(r"\{\{.*?\}\}", "{..}", p.get("url", "")).lstrip("=")
    elif t == "executeWorkflow":
        call = "sub-workflow " + str(p.get("workflowId", {}).get("value"))
    elif t == "if":
        call = " AND ".join(re.sub(r"\{\{\s*|\s*\}\}", "", c["leftValue"]).lstrip("=")[:60] + " " + c["operator"]["operation"] for c in p["conditions"]["conditions"])
    elif t == "set":
        call = "fields: " + ", ".join(a["name"] for a in p["assignments"]["assignments"])
    err = n.get("onError") or ("neverError" if p.get("options", {}).get("response", {}).get("response", {}).get("neverError") else "throw")
    return t, call, err


def main(wf_p, out, ex_p=None):
    wf = json.load(open(wf_p, encoding="utf-8"))
    run = {}
    if ex_p:
        ex = json.load(open(ex_p, encoding="utf-8"))
        run = ex["data"]["resultData"]["runData"]
    rows = []
    for n in sorted(wf["nodes"], key=lambda n: (n["position"][0], n["position"][1])):
        t, call, err = describe(n)
        r = run.get(n["name"], [])
        items_in = sum(len(((x.get("data") or {}).get("main") or [[]])[0] or []) for x in r)
        ms = sum(x.get("executionTime", 0) for x in r)
        rows.append({"node": n["name"], "type": t, "call": call, "on_error": err, "executed": bool(r), "items_out": items_in, "ms": ms})
    json.dump(rows, open(out + ".json", "w", encoding="utf-8"), indent=1)
    with open(out + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write("# %s - %d nodes\n\n| # | Node | Type | Calls | On error | items out | ms |\n|---|---|---|---|---|---|---|\n" % (wf["name"], len(rows)))
        for i, r in enumerate(rows, 1):
            f.write("| %d | %s | %s | %s | %s | %s | %s |\n" % (i, r["node"], r["type"], r["call"].replace("|", "/"), r["on_error"], r["items_out"] if r["executed"] else "-", r["ms"] if r["executed"] else "-"))
    sql_calls = sum(r["items_out"] for r in rows if r["type"] == "microsoftSql" and r["executed"])
    print(wf["name"], "nodes", len(rows), "| executed", sum(r["executed"] for r in rows), "| SQL calls (items)", sql_calls, "| node ms", sum(r["ms"] for r in rows))


if __name__ == "__main__":
    main(*sys.argv[1:4])
