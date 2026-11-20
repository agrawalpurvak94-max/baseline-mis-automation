// Executes the ORIGINAL n8n Code-node JavaScript of WF-0.1 and WF-0.2 (read straight out of the workflow JSON, nothing retyped) against real data, offline.
// Only the integration nodes are replaced by their data: the Google Sheets HTTP reads return {statusCode:200, body:{values}} exactly as the Sheets API did,
// and the Execute-Workflow node "Run WF-0.1" returns the WF-0.1 Result item. The Google writes (Ensure Output Tabs / Write WF0 *) are NOT executed here: the payload
// the workflow would have written is captured from "Release Gate + Build Output Payload" (aggSourceRows / workingRows / validationRows).
// Usage: node n8n_js_runner.js <wf01.json> <wf02.json> <inputs_dir> <out_file> [period_json|null]
const fs = require("fs");
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

function load(p) { return JSON.parse(fs.readFileSync(p, "utf8")); }
function chain(wf) {                      // follow the (single) main chain from the Manual Trigger
  const next = {};
  for (const [src, v] of Object.entries(wf.connections)) next[src] = v.main[0].map(x => x.node);
  const order = []; let cur = "Manual Trigger";
  while (cur) { order.push(cur); const n = next[cur]; cur = n && n.length ? n[0] : null; }
  return order;
}

async function runWorkflow(wf, injected, hooks) {
  const outputs = {};
  const byName = Object.fromEntries(wf.nodes.map(n => [n.name, n]));
  const trace = [];
  let prev = null;
  for (const name of chain(wf)) {
    const node = byName[name];
    let out;
    if (name in injected) out = injected[name];
    else if (node.type === "n8n-nodes-base.code") {
      const $ = nm => { if (!(nm in outputs)) throw new Error(`node '${nm}' has not run yet (referenced by '${name}')`); return { first: () => outputs[nm][0], all: () => outputs[nm], last: () => outputs[nm][outputs[nm].length - 1] }; };
      const $input = { first: () => (outputs[prev] || [])[0], all: () => outputs[prev] || [] };
      const fn = new AsyncFunction("$", "$input", "$json", node.parameters.jsCode);
      out = await fn($, $input, prev && outputs[prev] ? outputs[prev][0].json : {});
      if (hooks && hooks[name]) out = hooks[name](out);
    } else if (node.type === "n8n-nodes-base.manualTrigger") out = [{ json: {} }];
    else throw new Error(`node '${name}' (${node.type}) has no injected output and is not a Code node`);
    outputs[name] = out; trace.push({ node: name, type: node.type, items: out.length }); prev = name;
  }
  return { outputs, trace };
}

(async () => {
  const [wf01p, wf02p, inDir, outFile, periodArg] = process.argv.slice(2);
  const wf01 = load(wf01p), wf02 = load(wf02p);
  const fbl3n = load(inDir + "/fbl3n.json"), ke5z = load(inDir + "/ke5z.json"), rawTb = load(inDir + "/raw_tb_input.json");
  const period = periodArg && periodArg !== "null" ? JSON.parse(fs.existsSync(periodArg) ? fs.readFileSync(periodArg, "utf8").replace(/^﻿/, "") : periodArg) : null;
  const http = v => [{ json: { statusCode: 200, body: { values: v } } }];

  // ---- WF-0.1 -------------------------------------------------------------------------------------------------------------------------
  const r1 = await runWorkflow(wf01, { "Read FBL3N": http(fbl3n), "Read KE5Z": http(ke5z) }, {
    "Load WF-0.1 Config": o => { o[0].json.cfg.reporting_period = period; return o; },      // the operator-declared period (original default: null)
  });
  const wf01Result = r1.outputs["WF-0.1 Result"][0].json;

  // ---- WF-0.2 (Run WF-0.1 returns the WF-0.1 Result item, as the Execute Workflow node does) ---------------------------------------------------------
  const notExecuted = [{ json: { statusCode: 200, body: {}, NOT_EXECUTED_OFFLINE: "Google Sheets write replaced by capture of its payload" } }];
  const r2 = await runWorkflow(wf02, { "Read RAW TB": http(rawTb), "Run WF-0.1": [{ json: wf01Result }], "Ensure Output Tabs": notExecuted,
                                       "Write WF0 Aggregated Source": notExecuted, "Write WF0 Working": notExecuted, "Write WF0 Validation": notExecuted }, {
    "Load WF-0.2 Config": o => { o[0].json.cfg.wf01_workflow_id = "EMULATED-WF01"; return o; },   // the operator's post-import setup step
  });
  const payload = r2.outputs["Release Gate + Build Output Payload"][0].json;
  const wf02Result = r2.outputs["WF-0.2 Result"][0].json;
  fs.writeFileSync(outFile, JSON.stringify({
    period, wf01_trace: r1.trace, wf02_trace: r2.trace, wf01_result: wf01Result, wf02_result: wf02Result,
    wf02_enriched: r2.outputs["Enrich RAW TB + Reconcile"][0].json.enriched,
    payload: { aggSourceRows: payload.aggSourceRows, workingRows: payload.workingRows, validationRows: payload.validationRows, ensureRequests: payload.ensureRequests, outId_present: !!payload.outId },
  }));
  console.log(JSON.stringify({ wf01: [wf01Result.status, wf01Result.proceed, wf01Result.validation_summary], wf02: [wf02Result.status, wf02Result.proceed, wf02Result.validation_summary] }));
})().catch(e => { console.error("RUNNER ERROR:", e.stack || e); process.exit(2); });
