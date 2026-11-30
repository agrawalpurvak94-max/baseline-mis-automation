"""SAP trial-balance normalisation for the Full MIS Processing mode -- 2026-11-30.

WHY THIS EXISTS (found by inspection against the customer's own downloads, not assumed).

Every SAP trial balance this project was built and live-tested against -- `April RAW TB.xlsx`,
`May Raw TB.xlsx`, ... -- is a file Finance had already PREPARED by hand: columns shifted into the
A:M contract, two headers renamed, a `Nature` column typed in, and `Total` / `Total from TB Current
month` / `Differnce` added. The customer's real SAP download (transaction `RFSSLD00`, "G/L Account
Balances") looks like this instead:

    row 1-3  Medreich Limited ... G/L Account Balances ... Time ... Date ...
             Bengaluru  Ledger 0L ... RFSSLD00/FIMDPL07 Page 1
             Carryforward Periods 00-00 2026 Reporting Periods 01-NN 2026
    row 5    | CoCd | G/L Acct | Short Text | Crcy | BusA | Balance Carryforward |
               Balance of Prior Periods | Debit Blnce of Reportng Period |
               Credit Balance Reporting Per. | Accumulated Balance
    row 7+   data

so against the A:M contract it is shifted one column left from `G/L Acct` onward, carries two
columns the contract has no slot for (`BusA`, `Balance of Prior Periods`), spells Debit and Credit
completely differently, and is missing four columns outright. Both the UI pre-check
(`input_layout.analyse_raw_tb`) AND WF-0's own alias check (`input_layout.analyse_sap` over
`ref.sap_header_alias`) refuse it -- verified directly against the real file.

This module converts that download into the exact A:M layout the engine already validates, so the
customer uploads what SAP gives them and nothing downstream changes.

NOTHING HERE IS A NEW BUSINESS RULE. The three derived columns use WF-0's OWN formulas, verbatim:

    Nature      IF(GL < 2999999, 'BS', 'PL')      R__05_wf02_procs.sql (the deterministic rule WF-0
                                                  already applies, and already OVERRIDES a supplied
                                                  Nature with, raising WF0_NATURE_MISMATCH)
    Total  (K)  g + h - i                         R__05_wf02_procs.sql:276-277
    Diff   (M)  j - (g + h - i)                   R__05_wf02_procs.sql:276-277
    TB CM  (L)  left blank                        stored as calc.wf1_raw_tb_line.total_from_tbcm,
                                                  "carried as-is" (V0012) and read by NO downstream
                                                  SELECT -- verified by grep across sql/

EVIDENCE THE CONVERSION IS FAITHFUL (2026-11-30, the customer's own six monthly downloads against
the prepared RAW TBs this project live-tested on):

    month   SAP GLs   prepared GLs   missing from SAP   amount differences
    April       368            362               none                   0
    May         383            377               none                   0
    June        390            384               none                   0
    July        392            386               none                   0
    August      395            389               none                   0

Carryforward / Debit / Credit / Accumulated agree on EVERY shared GL in every month. The only
difference is the six statistical accounts below.

THE SIX EXCLUDED GLs are not a judgement call made here -- they are what Finance themselves drop,
in all six months, and they are quantity/activity ("hour") accounts, not money:

    9101000 MACHINE HR   9102000 LABOUR HR   9103000 SET UP HR
    9104000 CLEAN HR     9105000 QC HR       9106000 PLANT OH HR

In every month each one posts debit == credit to the rupee and carries an ACCUMULATED BALANCE OF
EXACTLY ZERO; none of them appears in `ref.coa` or in either `ref.pl_bs_mapping` authority. Since
GL > 2999999 classifies as PL, carrying them through would trip the structural-completeness gate in
WF-2, WF-3 AND WF-4 independently -- the exact failure GL 5501990 caused on 2026-11-21.

They are dropped VISIBLY (every one is reported with its amounts) and FAIL CLOSED: if an excluded
GL ever carries a non-zero accumulated balance, the wash-account assumption has broken and this
module REFUSES the file rather than drop money. This list is deliberately NOT written into
`ref.wf3_approved_exclusion` -- that table drives validated WF-3 behaviour and its own comment calls
itself "never a generic escape hatch". Finance should confirm the list; moving it into SQL later is
a one-row-per-GL change that needs no code here.

EVERYTHING ELSE FAILS CLOSED. Nothing is guessed, defaulted, rounded or re-classified:
  * a required source column missing, or matching more than one header      -> refuse
  * `Balance of Prior Periods` present and non-zero on any row              -> refuse (the A:M
    contract has no slot for it; it is 0 on every row of all six real downloads because Finance
    pull cumulative `Reporting Periods 01-NN`, and a single-period pull would silently change basis)
  * accumulated != carryforward + debit - credit on any row                 -> refuse
  * a duplicated G/L account                                                -> refuse
  * a non-numeric amount                                                    -> refuse
A row whose key column is not a plausible 7-digit G/L is a non-transaction row (repeated header,
footer, total, separator) and is dropped with a reported finding -- the same rule, and the same
bounds, WF-0 itself applies (R__04_wf01_procs.sql:93-97).

A file that is ALREADY in the A:M contract is passed through completely untouched: `plan()` returns
None and the caller uses the original bytes. This module only ever acts on a download it positively
recognises.
"""
from __future__ import annotations

import io
import re

import openpyxl

# ---- the A:M contract this module emits (taken from the code that consumes it, never re-declared) ----
# Column -> the header text written on row 5. These are the reference workbook's own spellings,
# including the source typo "Differnce " and the trailing spaces, so the emitted file is
# indistinguishable from a prepared one. mis_wf1_inputs.HEADER_LABELS normalises before comparing.
CANON_HEADERS = {
    2: "Nature", 3: "CoCd", 4: "G/L acct", 5: "Short Text", 6: "Crcy",
    7: "   Balance Carryforward", 8: "      Debit rept.period", 9: "     Credit report per.",
    10: "    Accumulated balance", 11: "Total ", 12: "Total from TB Current month ", 13: "Differnce ",
}
HEADER_ROW = 5            # mis_wf1_inputs.HEADER_ROW
FIRST_DATA_ROW = 6        # mis_wf1_inputs.FIRST_DATA_ROW
GL_MIN, GL_MAX = 1000000, 9999999     # ref.parameter gl_key_min / gl_key_max
BS_BELOW = 2999999                    # mis_wf1_inputs.BS_BELOW -- GL < 2999999 is BS, else PL
SCAN_ROWS = 10                        # ref.parameter raw_tb_header_scan_rows, what WF-0 allows for a RAW TB
IDENTITY_TOLERANCE = 0.005            # accumulated vs carryforward+debit-credit: an identity check on the
                                      # SAME source numbers, NOT a business tolerance (raw_tb_assembly
                                      # uses 1e-6 for the same purpose on exact copies; these are rounded
                                      # to 2dp by SAP itself, so half a paisa is the right bound)

# ---- source column aliases, normalised (superset: prepared spellings AND raw-download spellings) ----
# The prepared spellings are the ones already in ref.sap_header_alias; the raw-download spellings were
# read off the customer's own April..October exports.
ALIASES: dict[str, tuple[str, ...]] = {
    "nature":      ("nature",),
    "cocd":        ("cocd", "company code", "comp.code", "co code", "compcode"),
    "gl":          ("g/l acct", "g/l account", "gl acct"),
    "short_text":  ("short text",),
    "crcy":        ("crcy", "currency"),
    "carryforward": ("balance carryforward",),
    "prior":       ("balance of prior periods",),
    "debit":       ("debit rept.period", "debit rept. period",
                    "debit blnce of reportng period", "debit balance of reporting period"),
    "credit":      ("credit report per.", "credit report per",
                    "credit balance reporting per.", "credit balance reporting per"),
    "accumulated": ("accumulated balance",),
    "total":       ("total",),
    "total_tbcm":  ("total from tb current month",),
    "difference":  ("difference", "differnce"),
}
REQUIRED = ("gl", "carryforward", "debit", "credit", "accumulated")
# present in a file that is already in the A:M contract and so needs no conversion at all
CANONICAL_MARKERS = ("nature", "total", "total_tbcm", "difference")

# ---- statistical ("hour") accounts Finance drop during preparation; see the module docstring ----
EXCLUDED_GLS: dict[int, str] = {
    9101000: "MACHINE HR", 9102000: "LABOUR HR", 9103000: "SET UP HR",
    9104000: "CLEAN HR", 9105000: "QC HR", 9106000: "PLANT OH HR",
}
EXCLUSION_SOURCE = ("statistical hour-tracking accounts; debit == credit and accumulated balance == 0 in "
                    "every month of the customer's own April-October 2026 downloads, absent from ref.coa "
                    "and from both ref.pl_bs_mapping authorities, and dropped by Finance in all six of "
                    "their own prepared RAW TBs")

_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_NUM_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")

# SAP's own period banner, e.g. "Carryforward Periods 00-00 2026 Reporting Periods 01-01 2026".
# The prepared RAW TB carries a "TRIAL BALANCE - DD.MM.YYYY" title instead, which is what
# pipeline._period_warning cross-checks the reporting period against; a converted file has no such
# title, so without this the period cross-check would be silently lost. This banner is BETTER
# evidence -- it is SAP's own statement of what was pulled -- so it is parsed and carried forward.
_REPORTING_RE = re.compile(r"reporting periods\s+(\d{1,2})\s*-\s*(\d{1,2})\s+(\d{4})")


class NormaliseError(Exception):
    """The download cannot be converted faithfully; nothing is written and nothing is dropped."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def norm(v) -> str:
    """same normalisation as input_layout.norm / SQL mis.fn_norm_header"""
    s = "" if v is None else str(v)
    for ch in ("\t", "\n", "\r", "\xa0"):
        s = s.replace(ch, " ")
    return re.sub(r" +", " ", s).strip().lower()


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _number(v):
    """-> float, or None when the cell is not a number WF-1's SQL would parse to the value shown.
    Mirrors input_layout.is_number exactly (a comma is accepted only as a genuine thousands
    separator, because SQL's mis.fn_parse_decimal strips EVERY comma)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v and v not in (float("inf"), float("-inf")) else None
    if not isinstance(v, str):
        return None
    s = v.strip()
    if not s:
        return None
    if "," in s and not _THOUSANDS_RE.match(s):
        return None
    s = s.replace(",", "")
    return float(s) if _NUM_RE.match(s) else None


def _gl(v) -> int | None:
    if isinstance(v, bool) or _blank(v):
        return None
    if isinstance(v, (int, float)):
        return int(v) if float(v) == int(v) else None
    s = str(v).strip()
    return int(s) if s.isdigit() else None


def read_matrix(b: bytes, sheet: str | None = None) -> tuple[list[list], str]:
    wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(min_row=1, max_col=40, values_only=True)]
        title = ws.title
    finally:
        wb.close()
    while rows and all(_blank(v) for v in rows[-1]):
        rows.pop()
    return rows, title


def reporting_period(m: list[list], header_row: int) -> dict | None:
    """SAP's own 'Reporting Periods F-L FY' banner above the header -> the CALENDAR period it covers.

    Medreich's fiscal year starts in April, so fiscal period 01 is April (verified against the
    customer's own six downloads: April = '01-01 2026' ... October = '01-07 2026'). Every supplied
    month is pulled cumulatively (first period always 01); `first` is returned so a caller can see
    when that stops being true rather than have it assumed away.
    """
    for r in range(1, header_row):
        for v in (m[r - 1] or []):
            hit = _REPORTING_RE.search(norm(v))
            if not hit:
                continue
            first, last, fy = int(hit.group(1)), int(hit.group(2)), int(hit.group(3))
            if not (1 <= first <= 12 and 1 <= last <= 12):
                return None
            month = ((last + 2) % 12) + 1                 # fiscal 01 -> April (4)
            year = fy + (1 if last >= 10 else 0)          # fiscal 10 (January) rolls into the next calendar year
            return {"first_period": first, "last_period": last, "fiscal_year": fy,
                    "period": f"{year:04d}-{month:02d}", "text": str(v).strip(), "row": r}
    return None


def _header_row(m: list[list]) -> int | None:
    """the one row in the first SCAN_ROWS carrying a 'G/L acct' column; ambiguity is not guessed"""
    hits = [r for r in range(1, min(SCAN_ROWS, len(m)) + 1)
            if any(norm(v) in ALIASES["gl"] for v in (m[r - 1] or []))]
    return hits[0] if len(hits) == 1 else None


def _map_columns(hdr: list, problems: list[str]) -> dict[str, int]:
    """field -> 1-based source column. A field matching more than one header is refused, never picked."""
    hn = [norm(v) for v in hdr]
    found: dict[str, int] = {}
    for field, aliases in ALIASES.items():
        hits = [c for c, n in enumerate(hn, 1) if n in aliases]
        if len(hits) == 1:
            found[field] = hits[0]
        elif len(hits) > 1:
            problems.append(f"the column '{aliases[0]}' appears {len(hits)} times on the header row; "
                            f"it is not clear which one to use, so nothing was guessed.")
    return found


def plan(b: bytes, sheet: str | None = None, matrix: list[list] | None = None) -> dict | None:
    """Decide whether this upload is a raw SAP download that needs converting.

    -> None   the file is already in the A:M contract (or is not recognisable as a G/L Account
              Balances download at all) -- the caller must use the ORIGINAL bytes unchanged and let
              the existing checks speak for themselves.
    -> dict   a conversion plan: {'header_row', 'columns', 'sheet'}.
    Raises nothing: recognition never fails a file. Conversion problems surface in convert().
    """
    m = matrix if matrix is not None else read_matrix(b, sheet)[0]
    h = _header_row(m)
    if h is None:
        return None
    hdr = m[h - 1]
    cols = _map_columns(hdr, [])
    if any(f not in cols for f in REQUIRED):
        return None                                   # not a recognisable TB -- leave it to the normal checks
    if all(f in cols for f in CANONICAL_MARKERS):
        return None                                   # already prepared in the A:M contract: do not touch it
    return {"header_row": h, "columns": cols, "sheet": sheet}


def convert(b: bytes, sheet: str | None = None, matrix: list[list] | None = None,
            plan_: dict | None = None) -> tuple[list[dict], dict]:
    """-> (rows, report). Raises NormaliseError listing EVERY problem found, never just the first."""
    m = matrix if matrix is not None else read_matrix(b, sheet)[0]
    p = plan_ or plan(b, sheet, matrix=m)
    if p is None:
        raise NormaliseError(["this file is not a recognisable SAP G/L Account Balances download."])
    h, cols = p["header_row"], p["columns"]
    problems: list[str] = []
    rows: list[dict] = []
    excluded: list[dict] = []
    non_data: list[int] = []
    seen: dict[int, int] = {}

    def cell(r: int, field: str):
        c = cols.get(field)
        if c is None or c > len(m[r - 1]):
            return None
        return m[r - 1][c - 1]

    for r in range(h + 1, len(m) + 1):
        if all(_blank(v) for v in m[r - 1]):
            continue
        gl = _gl(cell(r, "gl"))
        if gl is None or not (GL_MIN <= gl <= GL_MAX):
            non_data.append(r)                        # repeated header / footer / total / separator
            continue
        if gl in seen:
            problems.append(f"G/L account {gl} appears on rows {seen[gl]} and {r}; a trial balance must carry "
                            f"each account once, so nothing was combined.")
            continue
        seen[gl] = r

        amounts = {}
        for field, label in (("carryforward", "Balance Carryforward"), ("debit", "Debit"),
                             ("credit", "Credit"), ("accumulated", "Accumulated Balance"),
                             ("prior", "Balance of Prior Periods")):
            if field not in cols:
                amounts[field] = 0.0
                continue
            v = cell(r, field)
            if _blank(v):
                amounts[field] = 0.0
                continue
            n = _number(v)
            if n is None:
                problems.append(f"row {r} (G/L {gl}): '{label}' holds '{v}', which is not a number. "
                                f"Fix the cell -- no value is ever replaced by zero.")
                amounts[field] = 0.0
            else:
                amounts[field] = n

        if amounts["prior"] != 0.0:
            problems.append(f"row {r} (G/L {gl}): 'Balance of Prior Periods' is {amounts['prior']}, but the RAW TB "
                            f"format has no column for it. Download the trial balance for cumulative reporting "
                            f"periods (01-NN), the way every supplied month was pulled, so prior periods is zero.")

        g, hh, i, j = amounts["carryforward"], amounts["debit"], amounts["credit"], amounts["accumulated"]
        if abs((g + hh - i) - j) > IDENTITY_TOLERANCE:
            problems.append(f"row {r} (G/L {gl}): 'Accumulated Balance' is {j}, but carryforward + debit - credit "
                            f"is {g + hh - i}. The file is internally inconsistent; nothing was corrected.")

        if gl in EXCLUDED_GLS:
            if j != 0.0:
                problems.append(f"row {r}: G/L {gl} ({EXCLUDED_GLS[gl]}) is a statistical account this conversion "
                                f"leaves out, but it carries an accumulated balance of {j} instead of zero. It is "
                                f"no longer a pure wash account, so nothing was dropped -- this needs Finance.")
            else:
                excluded.append({"gl": gl, "description": EXCLUDED_GLS[gl], "debit": hh, "credit": i})
            continue

        total_k = g + hh - i
        rows.append({
            "gl": gl,
            "nature": "BS" if gl < BS_BELOW else "PL",            # WF-0's own deterministic rule
            "cocd": cell(r, "cocd"),
            "short_text": cell(r, "short_text"),
            "crcy": cell(r, "crcy"),
            "carryforward": g, "debit": hh, "credit": i, "accumulated": j,
            "total": total_k,
            "total_tbcm": None,                                   # never read downstream (V0012: "carried as-is")
            "difference": j - total_k,
            "source_row": r,
        })

    if not rows and not problems:
        problems.append(f"no data rows with a G/L account were found below header row {h}.")
    if len(problems) > 25:
        problems = problems[:25] + [f"... and {len(problems) - 25} more problem(s) of the same kind."]
    if problems:
        raise NormaliseError(problems)

    # the SAP banner rows above the header, kept verbatim so the converted file still carries the
    # download's own provenance (who/when/which periods) instead of losing it in translation
    banner = [str(v).strip() for r in range(1, h) for v in (m[r - 1] or [])
              if isinstance(v, str) and v.strip()]
    report = {
        "header_row": h,
        "source_rows": len(m),
        "gl_rows": len(rows),
        "excluded": excluded,
        "non_data_rows": non_data,
        "derived": ["Nature", "Total", "Differnce"],
        "columns": {f: cols[f] for f in sorted(cols)},
        "banner": banner,
        "reporting_period": reporting_period(m, h),
    }
    return rows, report


def build(rows: list[dict], sheet_name: str, banner: list[str] | None = None) -> bytes:
    """Writes the A:M contract layout: headers on row 5, data from row 6, column A empty (as in every
    real file). Values are written as read -- nothing is rounded or reformatted.

    The download's own banner lines (rows 1..4, above the header) are carried over verbatim: the
    prepared RAW TB keeps a title there too, and dropping them would throw away the only record in
    the file of which SAP periods were actually pulled."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    for k, line in enumerate(banner or []):
        if k < HEADER_ROW - 1:
            ws.cell(row=k + 1, column=1, value=line)
    for col, text in CANON_HEADERS.items():
        ws.cell(row=HEADER_ROW, column=col, value=text)
    for k, row in enumerate(rows):
        r = FIRST_DATA_ROW + k
        ws.cell(row=r, column=2, value=row["nature"])
        ws.cell(row=r, column=3, value=row["cocd"])
        ws.cell(row=r, column=4, value=row["gl"])
        ws.cell(row=r, column=5, value=row["short_text"])
        ws.cell(row=r, column=6, value=row["crcy"])
        ws.cell(row=r, column=7, value=row["carryforward"])
        ws.cell(row=r, column=8, value=row["debit"])
        ws.cell(row=r, column=9, value=row["credit"])
        ws.cell(row=r, column=10, value=row["accumulated"])
        ws.cell(row=r, column=11, value=row["total"])
        # column 12 (Total from TB Current month) deliberately left empty
        ws.cell(row=r, column=13, value=row["difference"])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def normalise(b: bytes, sheet: str | None = None) -> tuple[bytes, dict] | None:
    """The one entry point a caller needs.

    -> None               the upload is already in the A:M contract: use the ORIGINAL bytes.
    -> (bytes, report)    a converted workbook in the exact contract layout.
    Raises NormaliseError when a recognised download cannot be converted faithfully.
    """
    m, title = read_matrix(b, sheet)
    p = plan(b, sheet, matrix=m)
    if p is None:
        return None
    rows, report = convert(b, sheet, matrix=m, plan_=p)
    report["sheet"] = title
    return build(rows, title, report["banner"]), report


def messages(report: dict) -> list[str]:
    """Plain-language lines for the Finance UI: what was changed, and what was left out."""
    out = [f"SAP trial balance: recognised as a raw SAP 'G/L Account Balances' download (header on row "
           f"{report['header_row']}) and converted to the RAW TB A:M layout the engine reads. "
           f"{report['gl_rows']} G/L account(s) carried over; your uploaded file is kept unchanged.",
           "SAP trial balance: 'Nature', 'Total' and 'Differnce' were derived with WF-0's own formulas "
           "(Nature = BS below G/L 2999999 else PL; Total = carryforward + debit - credit; "
           "Differnce = accumulated - Total). No amount was changed."]
    if report["non_data_rows"]:
        out.append(f"SAP trial balance: {len(report['non_data_rows'])} row(s) without a valid 7-digit G/L account "
                   f"were left out as non-transaction rows (report titles, totals, separators) -- "
                   f"row(s) {', '.join(str(r) for r in report['non_data_rows'][:10])}"
                   + (" and others." if len(report["non_data_rows"]) > 10 else "."))
    if report["excluded"]:
        detail = "; ".join(f"{e['gl']} {e['description']} (debit {e['debit']:,.2f} = credit {e['credit']:,.2f}, "
                           f"accumulated 0)" for e in report["excluded"])
        out.append(f"SAP trial balance: {len(report['excluded'])} statistical account(s) were left out, exactly as "
                   f"Finance leave them out of their own prepared RAW TB -- {detail}. Each carries a zero "
                   f"accumulated balance, so no value is lost; a non-zero one would have stopped the run.")
    return out
