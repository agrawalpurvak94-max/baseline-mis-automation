"""MIS phase `mis_wf0_raw_tb` of the shared Medreich Workbook Builder (contract v1) - SAP input intake + RAW TB workbook (WF-0.1 / WF-0.2).

Same division of labour as the Inventory phases: the builder renders and validates; every business calculation, classification and reconciliation is done by
SQL Server (MedreichMIS_Dev) and arrives in the build payload. Nothing here decides a business outcome.

  intake(kind, bytes)   one SAP export / RAW TB file (one worksheet) -> the exact staging rows for mis.usp_stage_rows_batch: 1-based sheet row numbers, blank rows
                        kept (they become WF0_BLANK_ROW_EXCLUDED findings in SQL), cells as text, trailing empty cells trimmed. A file of the wrong kind is refused.
  build(payload)        the WF-0.2 output workbook the original n8n workflow wrote to Google Sheets, as one .xlsx: `WF0 Aggregated Source` (values), `WF0 Working`
                        (formula-backed: B / K / M / N:AB / AC are live formulas using the project's regenerate_formulas templates VERBATIM, with cached values so the
                        file is verifiable without Excel), `WF0 Validation` (the exception report) and `WF0 Run` (run identity, gate, counts).
  validate(bytes, exp)  independent check of a built workbook: sheet set, every formula against its template, every cached value re-evaluated from the other cells
                        (K, M, N:AB = COUNTIFS/SUMIFS over the aggregated tab, AC), error tokens, expected counts and gate. Any failed check => passed = False.
"""
import datetime
import hashlib
import io
import json
import re

import openpyxl
import xlsxwriter

# The streaming SAP reader (mis_sap_stream -> python-calamine) is the fast path for intake(); openpyxl stays the
# fallback. The import is GUARDED on purpose: this module is what the Workbook Builder image boots on, and the
# project has been bitten before by a new module or dependency missing from Dockerfile.mis (the builder then does
# not start at all). Without calamine present, intake() still works -- just at openpyxl speed.
try:
    import mis_sap_stream
except ImportError:                                  # pragma: no cover - exercised by the image, not the suite
    mis_sap_stream = None

PHASE = "mis_wf0_raw_tb"
UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
TEMPL = {"B": '=IF($D{r}<2999999,"BS","PL")', "K": "=+G{r}+H{r}-I{r}", "M": "=J{r}-K{r}", "AC": '=IF($B{r}="BS",0,(SUM($N{r}:$AB{r})-$K{r}))'}  # config/project-config.json regenerate_formulas
SHEETS = ["WF0 Aggregated Source", "WF0 Working", "WF0 Validation", "WF0 Run"]
AGG = SHEETS[0]
NAB = ("=IF(COUNTIFS('" + AGG + "'!$A:$A,$D{r},'" + AGG + "'!$B:$B,\"{pc}\")=0,\"\",SUMIFS('" + AGG + "'!$D:$D,'" + AGG + "'!$A:$A,$D{r},'" + AGG + "'!$B:$B,\"{pc}\"))")
WORKING_HEADER = ["", "Nature", "CoCd", "G/L acct", "Short Text", "Crcy", "Balance Carryforward", "Debit rept.period", "Credit report per.", "Accumulated balance",
                  "Total", "", "Difference"] + UNIT_ORDER + ["Reconciliation"]
OUTPUT_NAME_RE = r"^MIS_WF0_RAWTB_\d{4}-\d{2}_MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}_(RELEASED|NOT_RELEASED)\.xlsx$"
INPUT_NAME_RE = r"^MIS_(FBL3N|KE5Z|RAWTB)_(\d{4}-\d{2})\.xlsx$"
MAX_COLS = 50
# the key header that identifies each file kind (the same header names the existing workflow / oracle locate the columns by)
KIND = {"fbl3n": {"key": "g/l acct", "scan_rows": 1, "name": "FBL3N"},
        "ke5z": {"key": "account", "scan_rows": 1, "name": "KE5Z"},
        "raw-tb": {"key": "g/l acct", "scan_rows": 10, "name": "RAWTB"}}


class IntakeError(Exception):
    pass


class PayloadError(Exception):
    pass


def describe():
    return {"phase": PHASE, "title": "MIS WF-0 - SAP input intake + RAW TB build workbook (SQL engine results -> workbook)", "contract_version": "1",
            "capabilities": ["build", "validate", "intake"], "intake": list(KIND),
            "intake_request": "xlsx bytes of ONE input file (exactly one worksheet); query file_name (must match %s), batch_size (default 1000)" % INPUT_NAME_RE,
            "build_request": "JSON {run, unit_order, aggregated_source[], raw_tb[], findings[]} - the result of mis.usp_wf02_output_payload, unchanged",
            "validate_request": "xlsx bytes + header X-Expected (JSON: data_rows, aggregated_rows, finding_rows, pl_rows, recon_pass, recon_fail, proceed, run_id)",
            "sheets": SHEETS, "output_name_regex": OUTPUT_NAME_RE, "needs_database": [],
            "notes": "Stateless and database-free: n8n posts the SQL results. Formulas are live and carry cached values; recalculation in Excel reproduces them (verified offline)."}


# ---- intake -------------------------------------------------------------------------------------------------------------------------------------------
def _cell_text(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(int(v)) if v == int(v) and abs(v) < 1e15 else repr(v)
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.strftime("%d.%m.%Y")                 # a native date cell -> the SAP text form the rules parse (same date)
    s = str(v)
    return s


def _intake_norm(v):
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _read_rows_openpyxl(data, max_row=None):
    """The ORIGINAL reader, kept as the fallback for any file the streaming reader declines.

    `max_row` bounds the walk at the sheet's real last row of content (mis_sap_stream.content_bound). Every row
    past it is one openpyxl would have returned blank and the trailing-blank trim below would have dropped, so
    the result is identical -- it just stops walking a 1,048,334-row <dimension> over a 520-row trial balance.
    """
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:                           # not an xlsx
        raise IntakeError("not a readable .xlsx workbook: %s" % str(e)[:200])
    if len(wb.worksheets) != 1:
        raise IntakeError("an input file must contain exactly one worksheet, found %d: %s" % (len(wb.worksheets), wb.sheetnames))
    ws = wb.worksheets[0]
    rows = []
    for r in ws.iter_rows(values_only=True, max_row=max_row):
        cells = [_cell_text(v) for v in r]
        while cells and cells[-1] in (None, ""):
            cells.pop()
        if len(cells) > MAX_COLS:
            raise IntakeError("row %d has %d populated columns; at most %d are supported" % (len(rows) + 1, len(cells), MAX_COLS))
        rows.append(cells)
    while rows and not rows[-1]:
        rows.pop()
    return ws.title, rows


def _read_rows(data):
    """-> (sheet title, text rows). calamine (Rust) first, openpyxl unchanged as the fallback.

    PERFORMANCE (2026-11-26): openpyxl is the slowest step in the whole Full MIS path -- measured 84.3 s on the real
    September FBL3N (220,495 rows), against 13.6 s for the same file, same rows, same text, through mis_sap_stream.
    A file calamine cannot open (CalamineError) still goes through openpyxl, so a file that used to be accepted can
    never be newly refused; it is only ever read faster. The two readers are pinned to identical output by
    tests/test_mis_sap_stream.py on every real export in the repository.
    """
    if mis_sap_stream is None:
        return _read_rows_openpyxl(data)
    try:
        title, names, rows = mis_sap_stream.read_text_rows(data, _cell_text, MAX_COLS)
    except (mis_sap_stream.CalamineError, mis_sap_stream.UnreadableErrorCells,
            mis_sap_stream.OutsideDeclaredDimension):
        return _read_rows_openpyxl(data, max_row=mis_sap_stream.content_bound(data))
    except ValueError as e:                          # the >MAX_COLS refusal, raised with the wording below
        raise IntakeError(str(e))
    if len(names) != 1:
        raise IntakeError("an input file must contain exactly one worksheet, found %d: %s" % (len(names), names))
    return title, rows


def intake(kind, data, file_name=None, batch_size=1000):
    if kind not in KIND:
        raise IntakeError("unknown intake kind %r (valid: %s)" % (kind, ", ".join(KIND)))
    if not data:
        raise IntakeError("empty request body: the file bytes are required")
    if file_name is not None:
        m = re.match(INPUT_NAME_RE, file_name)
        if not m or m.group(1) != KIND[kind]["name"]:
            raise IntakeError("file name %r does not follow MIS_%s_<YYYY-MM>.xlsx" % (file_name, KIND[kind]["name"]))
    if not (1 <= int(batch_size) <= 5000):
        raise IntakeError("batch_size must be 1..5000")
    sheet_name, rows = _read_rows(data)
    if not rows:
        raise IntakeError("the worksheet is empty")
    # the file-kind test and the batching are the ORIGINAL expressions, kept here and not delegated: mis_sap_stream
    # is the optional fast READER, and intake() must not stop working when the image does not carry it.
    key = KIND[kind]["key"]
    if not any(key in [_intake_norm(c) for c in rows[i]] for i in range(min(KIND[kind]["scan_rows"], len(rows)))):
        raise IntakeError("WRONG_FILE_KIND: no %r header in the first %d row(s) - this is not a %s file" % (key, KIND[kind]["scan_rows"], KIND[kind]["name"]))
    staged = [{"row": i + 1, "cells": c} for i, c in enumerate(rows)]
    bs = int(batch_size)
    batches = [{"batch_no": n + 1, "rows_json": json.dumps(staged[k:k + bs], separators=(",", ":"))} for n, k in enumerate(range(0, len(staged), bs))]
    return {"phase": PHASE, "kind": kind, "file_name": file_name, "sheet_name": sheet_name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "rows_in_file": len(rows), "batch_count": len(batches), "batches": batches}


# ---- build -------------------------------------------------------------------------------------------------------------------------------------------
def _num(v, what):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise PayloadError("%s is not numeric: %r" % (what, v))


def _check_payload(p):
    if not isinstance(p, dict):
        raise PayloadError("payload must be a JSON object")
    for k in ("run", "unit_order", "aggregated_source", "raw_tb", "findings"):
        if k not in p:
            raise PayloadError("payload is missing %r" % k)
    run = p["run"]
    for k in ("run_id", "period_label", "proceed", "status", "tolerance_inr"):
        if k not in run:
            raise PayloadError("payload.run is missing %r" % k)
    if not re.match(r"^MED-MIS-\d{8}-\d{6}-[0-9a-f]{6}$", str(run["run_id"])) or not re.match(r"^\d{4}-\d{2}$", str(run["period_label"])):
        raise PayloadError("payload.run.run_id / period_label malformed")
    if [str(x) for x in p["unit_order"]] != UNIT_ORDER:
        raise PayloadError("unit_order differs from the 15 approved profit centres in the approved order")
    if not p["raw_tb"]:
        raise PayloadError("raw_tb is empty: there is nothing to build")
    for i, r in enumerate(p["raw_tb"]):
        for k in ("gl", "g", "h", "i", "j", "nature"):
            if k not in r:
                raise PayloadError("raw_tb[%d] missing %r" % (i, k))
    for i, a in enumerate(p["aggregated_source"]):
        for k in ("gl", "profit_centre", "source", "amount"):
            if k not in a:
                raise PayloadError("aggregated_source[%d] missing %r" % (i, k))


def output_name(run):
    return "MIS_WF0_RAWTB_%s_%s_%s.xlsx" % (run["period_label"], run["run_id"], "RELEASED" if run["proceed"] else "NOT_RELEASED")


def build(p):
    """-> (xlsx bytes, summary). Raises PayloadError on a malformed payload (never builds a partial workbook)."""
    _check_payload(p)
    run = p["run"]
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    hdr = wb.add_format({"bold": True, "bg_color": "#D9E1F2", "border": 1})
    money = wb.add_format({"num_format": "#,##0.000"})
    txt = wb.add_format({})
    # -- WF0 Aggregated Source (VALUES): the decision-aware list (a rejected source-location exception never reaches it)
    ws = wb.add_worksheet(AGG)
    ah = ["GL", "Profit Centre", "Source", "Amount", "Expected Source", "Source Decision", "Validation Status", "Exception Code"]
    ws.write_row(0, 0, ah, hdr)
    sums = {}
    for n, a in enumerate(p["aggregated_source"], 1):
        gl, pc, amt = int(a["gl"]), str(a["profit_centre"]), _num(a["amount"], "aggregated amount")
        ws.write_number(n, 0, gl)
        ws.write_string(n, 1, pc)
        ws.write_string(n, 2, str(a["source"]))
        ws.write_number(n, 3, amt, money)
        for c, k in enumerate(("expected_source", "source_decision", "validation_status", "exception_code"), 4):
            ws.write_string(n, c, "" if a.get(k) is None else str(a.get(k)))
        sums[(gl, pc)] = sums.get((gl, pc), 0.0) + amt
    ws.freeze_panes(1, 0)
    ws.set_column(0, 0, 11), ws.set_column(1, 2, 13), ws.set_column(3, 3, 18), ws.set_column(4, 7, 22)
    # -- WF0 Working (FORMULA-BACKED, cached values = the formula results over the cells written above)
    ww = wb.add_worksheet(SHEETS[1])
    ww.write_row(0, 0, WORKING_HEADER, hdr)
    tol = _num(run["tolerance_inr"], "tolerance_inr")
    pl = pass_n = fail_n = 0
    for i, r in enumerate(p["raw_tb"]):
        x, rn = i + 1, i + 2
        gl = int(r["gl"])
        g, h, ii, j = (_num(r[k], "raw_tb %s" % k) for k in ("g", "h", "i", "j"))
        nature = "BS" if gl < 2999999 else "PL"
        k = g + h - ii
        ww.write_formula(x, 1, TEMPL["B"].format(r=rn), txt, nature)
        ww.write_string(x, 2, "" if r.get("company_code") is None else str(r["company_code"]))
        ww.write_number(x, 3, gl)
        ww.write_string(x, 4, str(r.get("short_text") or ""))
        ww.write_string(x, 5, "INR")
        for c, v in zip((6, 7, 8, 9), (g, h, ii, j)):
            ww.write_number(x, c, v, money)
        ww.write_formula(x, 10, TEMPL["K"].format(r=rn), money, k)
        ww.write_formula(x, 12, TEMPL["M"].format(r=rn), money, j - k)
        tot = 0.0
        for n, pc in enumerate(UNIT_ORDER):
            v = sums.get((gl, pc))
            ww.write_formula(x, 13 + n, NAB.format(r=rn, pc=pc), money, "" if v is None else v)
            tot += v or 0.0
        ac = 0.0 if nature == "BS" else tot - k
        ww.write_formula(x, 28, TEMPL["AC"].format(r=rn), money, ac)
        if nature == "PL":
            pl += 1
            pass_n += abs(ac) <= tol
            fail_n += abs(ac) > tol
    ww.freeze_panes(1, 4)
    ww.set_column(1, 2, 7), ww.set_column(3, 3, 10), ww.set_column(4, 4, 26), ww.set_column(6, 12, 17), ww.set_column(13, 27, 14), ww.set_column(28, 28, 15)
    # -- WF0 Validation (VALUES): every finding of WF-0.1 and WF-0.2
    wv = wb.add_worksheet(SHEETS[2])
    vh = ["Workflow", "Step", "Seq", "Code", "Severity", "Source", "Sheet", "Row", "Field", "Actual", "Expected", "Message"]
    wv.write_row(0, 0, vh, hdr)
    for n, f in enumerate(p["findings"], 1):
        for c, k in enumerate(("workflow", "step", "seq", "code", "severity", "source", "sheet", "row", "field", "actual", "expected", "message")):
            v = f.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                wv.write_number(n, c, v)
            else:
                wv.write_string(n, c, "" if v is None else str(v))
    wv.freeze_panes(1, 0)
    wv.set_column(0, 2, 9), wv.set_column(3, 3, 38), wv.set_column(4, 8, 13), wv.set_column(9, 10, 22), wv.set_column(11, 11, 90)
    # -- WF0 Run
    wr = wb.add_worksheet(SHEETS[3])
    meta = [("run_id", run["run_id"]), ("period", run["period_label"]), ("fy_start", run.get("fy_start")), ("period_end", run.get("period_end")),
            ("company_code", run.get("company_code")), ("data_classification", run.get("data_classification")), ("wf01_status", run.get("wf01_status")),
            ("wf02_status", run["status"]), ("released (proceed)", "TRUE" if run["proceed"] else "FALSE"), ("tolerance_inr", tol),
            ("raw_tb_rows", len(p["raw_tb"])), ("aggregated_source_rows", len(p["aggregated_source"])), ("findings", len(p["findings"])),
            ("pl_rows", pl), ("reconciliation_pass", pass_n), ("reconciliation_fail", fail_n), ("output_file_name", output_name(run)),
            ("generated_utc", datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")), ("builder_phase", PHASE)]
    wr.write_row(0, 0, ["Item", "Value"], hdr)
    for n, (k, v) in enumerate(meta, 1):
        wr.write_string(n, 0, k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            wr.write_number(n, 1, v)
        else:
            wr.write_string(n, 1, "" if v is None else str(v))
    wr.set_column(0, 0, 24), wr.set_column(1, 1, 70)
    wb.close()
    data = buf.getvalue()
    summary = {"output_file_name": output_name(run), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "data_rows": len(p["raw_tb"]),
               "aggregated_rows": len(p["aggregated_source"]), "finding_rows": len(p["findings"]), "formula_cells": len(p["raw_tb"]) * 19,
               "pl_rows": pl, "recon_pass": pass_n, "recon_fail": fail_n, "proceed": bool(run["proceed"]), "run_id": run["run_id"]}
    return data, summary


# ---- validate ----------------------------------------------------------------------------------------------------------------------------------------
_ERR = re.compile(r"^#(REF!|DIV/0!|VALUE!|N/A|NAME\?|NUM!|NULL!|ERROR!)")


def validate(data, expected):
    checks = []

    def chk(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})

    try:
        wf = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
        wv = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:
        chk("workbook can be opened", False, e)
        return {"passed": False, "checks": checks, "failed": [c for c in checks if not c["ok"]]}
    chk("sheet set and order", wf.sheetnames == SHEETS, wf.sheetnames)
    if wf.sheetnames != SHEETS:
        return {"passed": False, "checks": checks, "failed": [c for c in checks if not c["ok"]]}
    a, fw, cw = wv[AGG], wf[SHEETS[1]], wv[SHEETS[1]]
    agg = {}
    n_agg = 0
    for row in a.iter_rows(min_row=2, values_only=True):
        if row[0] is None:
            continue
        n_agg += 1
        agg[(int(row[0]), str(row[1]))] = agg.get((int(row[0]), str(row[1])), 0.0) + float(row[3])
    rows = fw.max_row - 1
    chk("working rows == expected", rows == expected.get("data_rows"), "%s vs %s" % (rows, expected.get("data_rows")))
    chk("aggregated rows == expected", n_agg == expected.get("aggregated_rows"), "%s vs %s" % (n_agg, expected.get("aggregated_rows")))
    nf = wv[SHEETS[2]].max_row - 1 if wv[SHEETS[2]].max_row > 1 else 0
    chk("finding rows == expected", nf == expected.get("finding_rows"), "%s vs %s" % (nf, expected.get("finding_rows")))
    chk("working header", [fw.cell(1, c).value for c in range(14, 29)] == UNIT_ORDER)
    bad_f, bad_v, errs, pl, pas, fai, tol = [], [], 0, 0, 0, 0, float(expected.get("tolerance_inr", 100))
    for rn in range(2, rows + 2):
        f = lambda c: fw[c + str(rn)].value
        v = lambda c: cw[c + str(rn)].value
        for col in ("B", "K", "M", "AC"):
            if f(col) != TEMPL[col].format(r=rn):
                bad_f.append(col + str(rn))
        gl = v("D")
        if not isinstance(gl, (int, float)):
            bad_v.append("D%d" % rn)
            continue
        gl = int(gl)
        tot = 0.0
        for n, pc in enumerate(UNIT_ORDER):
            col = openpyxl.utils.get_column_letter(14 + n)
            if f(col) != NAB.format(r=rn, pc=pc):
                bad_f.append(col + str(rn))
            exp = agg.get((gl, pc))
            got = v(col)
            if exp is None:
                if got not in (None, ""):
                    bad_v.append(col + str(rn))
            elif not isinstance(got, (int, float)) or abs(got - exp) > 0.0005:
                bad_v.append(col + str(rn))
            else:
                tot += got
        nat = "BS" if gl < 2999999 else "PL"
        try:
            k = float(v("G")) + float(v("H")) - float(v("I"))
            if v("B") != nat or abs(float(v("K")) - k) > 0.0005 or abs(float(v("M")) - (float(v("J")) - k)) > 0.0005:
                bad_v.append("B/K/M%d" % rn)
            ac = 0.0 if nat == "BS" else tot - k
            if abs(float(v("AC")) - ac) > 0.0005:
                bad_v.append("AC%d" % rn)
            if nat == "PL":
                pl += 1
                pas += abs(ac) <= tol
                fai += abs(ac) > tol
        except (TypeError, ValueError):
            bad_v.append("row %d non-numeric" % rn)
    for ws in wv.worksheets:
        for row in ws.iter_rows(values_only=True):
            errs += sum(1 for c in row if isinstance(c, str) and _ERR.match(c))
    chk("every formula equals its template (B, K, M, N:AB, AC)", not bad_f, bad_f[:5])
    chk("every cached value equals the formula re-evaluated from the other cells", not bad_v, bad_v[:5])
    chk("no error tokens in any sheet", errs == 0, errs)
    chk("PL rows / reconciliation pass / fail == expected", (pl, pas, fai) == (expected.get("pl_rows"), expected.get("recon_pass"), expected.get("recon_fail")), (pl, pas, fai))
    run = {r[0]: r[1] for r in wv[SHEETS[3]].iter_rows(min_row=2, values_only=True) if r[0]}
    chk("run sheet: run_id and release gate == expected", run.get("run_id") == expected.get("run_id") and run.get("released (proceed)") == ("TRUE" if expected.get("proceed") else "FALSE"),
        (run.get("run_id"), run.get("released (proceed)")))
    failed = [c for c in checks if not c["ok"]]
    return {"passed": not failed, "checks": checks, "failed": failed, "formula_cells": rows * 19}
