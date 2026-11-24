"""WF-5 `BS PL Format` worksheet builder -- new, built from scratch (added 2026-11-05,
board-workbook enhancement). Does NOT exist in any prior WF-4/WF-5/WF-6 output.

SOURCE (traced from the real reference workbook, `Medreich India - June 26.xlsx`, not invented):
the `BS PL format` tab there is a GROUP-LEVEL consolidation across ~14 Medreich legal entities
(Medreich India, Medreich PLC, Torlan Spain, France, Australia, Far East, Pharmazen, South
Africa, Inopharma, Primoris Cyprus, and the "Within India" entities Medreich Ltd/Adcock/Cephtech/
Saimirra/Genovo) -- for every entity OTHER than Medreich India (the only one this project's SQL
pipeline has any data for), every row is a real, confirmed-zero business fact in the reference
file itself (no inter-company bookings to those partners exist in Medreich India's own TB), not
a missing-data gap. Despite its name suggesting a stale template (its own column headers run
April'18 through Feb'21 before jumping to April'26), the 2026 columns are LIVE: every current-
period P&L row is a plain cross-sheet formula into `PL INR `'s own already-computed cells
(confirmed directly, e.g. `='PL INR '!AT10` for "In-market Sales"), and every Balance Sheet row
is a `VLOOKUP` into the Mapping sheet's own BS-balance pivot (`'Mapping '!$A$63:$B$81` in the
reference; THIS build uses `mis_wf6a_mapping.pt_mapping6_range` instead, since this project's own
pivots are laid out at a dynamic, not fixed, anchor -- see that function's own docstring).

Scope (REVISED 2026-11-05, owner direction, same session as the original build: "BS PL Format
Sheet ... values for each month & Quarterly ... we should be able to replicate that"): the
reference's own layout carries a USD'K/INR'lakh column PAIR per entity per month, for 14 entities
across many months. This build reproduces the full ROW/SECTION structure and every row's real
SOURCE verbatim, for Medreich India only (every OTHER entity is a confirmed real zero -- see
above) -- but now ACROSS every period in the fiscal year through the current one (reusing the
SAME `monthly_history`/`fiscal_year_periods`/`current_period` inputs `PL INR `/`PL USD` already
use), one INR'lakh + USD'K column pair per period, matching the reference's own per-month column
PAIR shape exactly (never a Budget column here -- the reference's own BS PL format tab has none;
it is Actual-only, unlike `PL INR `/`PL USD`). The USD column is a live cross-sheet formula into
`PL USD`'s OWN per-period rate cell (never a duplicate, independently-edited rate) -- changing a
month's rate on `PL USD` recalculates that SAME month here too. When the three history inputs are
omitted (pre-2026-11-05 callers), this module falls back to its original ONE-column, current-
period-only behaviour unchanged.

Row-to-source mapping (every P&L row traced against the reference's real formula, label-matched
against `ref.wf4_pl_inr_line` by LABEL TEXT -- the reference's own row numbers do NOT line up
1:1 with this project's `row_of`, since its sheet carries extra spacer rows this project's line
defs don't model; several of the reference's own row LABELS do not literally match the PL INR
line they pull from -- e.g. "Miscellaneous Exp." pulls from `sga_admin`, "CIF Costs" from
`sga_forwarding`, "Minority Interest" from `interim_dividend` -- these are the CLIENT'S OWN
established mappings, reproduced faithfully, not corrected, matching this project's standing
"preserve business logic exactly, typos included" convention):

| BS PL Format row | label | PL INR source |
|---|---|---|
| 8 | In-market Sales | total_income |
| 29 | Material Consumption | cogs_subtotal |
| 55-61 | Manufacturing Expenses | mfg_manpower..mfg_conversion+mfg_conversion_ic |
| 65-75 | SGNA | sga_manpower..sga_rd_expenses (73 Direct Selling cost = literal 0, no source line) |
| 78 | Finance Charges | fin_subtotal |
| 80 | Depreciation | depreciation + amortisation |
| 86-88 | Extra Ordinary Expenses / Other Income / Tax | extraordinary_expenses / other_non_op_income+dividend_income+total_operational_income / tax |
| 92 | Minority Interest | interim_dividend |

Every other P&L row (26, 49, 51, 52, 62, 76, 83, 85, 90, 94) is a same-sheet SUM/subtraction
formula, over the EXACT row ranges the reference itself uses (now pointed at this sheet's own
single value column instead of its 14-entity column). Every Balance Sheet row is a VLOOKUP into
the Mapping BS pivot by the SAME `mis_format` label vocabulary that pivot already carries
(confirmed against it directly: "Equity Share Capital", "Cash and Bank Balances", etc.);
"Preference Share Capital"/"Minority Interest"(BS)/"Goodwill on consolidation" have no match in
that vocabulary (single-entity India has none of these) and correctly resolve to 0 via IFERROR,
exactly as the reference's own real file does for the SAME reason.
"""
from __future__ import annotations

import re

import mis_wf4_workbook as wf4mod

SHEET_NAME = "BS PL Format"
VALUE_COL = 2   # column C, 0-indexed -- single-period fallback only (no history supplied)
LABEL_COL = 1   # column B
SECTION_COL = 0  # column A
USD_SHEET_REF = wf4mod.USD_SHEET

PHASE = "mis_wf5_bs_pl_format"


def describe() -> dict:
    return {
        "phase": PHASE,
        "notes": "New WF-5 worksheet (added 2026-11-05): reproduces the reference workbook's own "
                "'BS PL format' row/section structure for Medreich India, one period, INR lakh. "
                "Every P&L row is a live cross-sheet formula into 'PL INR ''s own cells; every "
                "Balance Sheet row is a live VLOOKUP into the Mapping sheet's own BS pivot "
                "(dynamic range from mis_wf6a_mapping.pt_mapping6_range). No new SQL facts.",
    }


# (row, kind, section_label, line_label, source) -- source is one of:
#   ("pl_inr", line_key)                  -- '=\'PL INR \'!$C${row_of[line_key]}'
#   ("pl_inr_sum", [line_key, ...])        -- sum of several PL INR cells
#   ("zero",)                              -- literal 0 (a real, confirmed business fact for
#                                              every non-Medreich-India entity row)
#   ("sum", first_row, last_row)           -- '=SUM(C{first}:C{last})' on THIS sheet
#   ("formula", "=+C51-C83")               -- a literal same-sheet formula (already using the
#                                              correct column C; copied from the reference's own
#                                              formula shape, re-pointed from its CB column)
#   ("bs_vlookup_neg", mis_format_label)   -- '=IFERROR(-VLOOKUP(...)/100000,0)'
#   ("bs_vlookup_pos", mis_format_label)   -- '=IFERROR(VLOOKUP(...)/100000,0)'
#   ("bs_vlookup_neg_plus_netpat", mis_format_label)  -- Reserves & Surplus's own extra +C94 term
#   None                                    -- a pure label/section row, no value
ROWS = [
    (1, "title", None, "MEDREICH LIMITED", None),
    (5, "section", "OPERATING STATEMENT", None, None),
    (7, "section", "Sales", None, None),
    (8, None, None, "In-market Sales ", ("pl_inr", "total_income")),
    (9, None, None, "Inter-Company Sales", None),
    (10, None, None, "Out of India", None),
    (11, None, None, "Medreich PLC", ("zero",)),
    (12, None, None, "Torlan Spain", ("zero",)),
    (13, None, None, "France", ("zero",)),
    (14, None, None, "Australia", ("zero",)),
    (15, None, None, "Far East", ("zero",)),
    (16, None, None, "Pharmazen", ("zero",)),
    (17, None, None, "South Africa", ("zero",)),
    (18, None, None, "Inopharma ", ("zero",)),
    (19, None, None, "Within India", None),
    (20, None, None, "Medreich Ltd", ("zero",)),
    (21, None, None, "Adcock", ("zero",)),
    (22, None, None, "Cephtech", ("zero",)),
    (23, None, None, "Saimirra", ("zero",)),
    (24, None, None, "Genovo", ("zero",)),
    (26, None, None, None, ("sum", 8, 25)),
    (28, "section", "COGS", None, None),
    (29, None, None, "Material Consumption ( For manufacturing Locations Only )", ("pl_inr", "cogs_subtotal")),
    (30, None, None, "Purchases from Other than Inter-Company ", ("zero",)),
    (32, None, None, "Inter-Company Purchases", None),
    (33, None, None, "Out of India", None),
    (34, None, None, "Medreich PLC", ("zero",)),
    (35, None, None, "Torlan Spain", ("zero",)),
    (36, None, None, "France", ("zero",)),
    (37, None, None, "Australia", ("zero",)),
    (38, None, None, "Far East", ("zero",)),
    (39, None, None, "Pharmazen", ("zero",)),
    (40, None, None, "South Africa", ("zero",)),
    (41, None, None, "Primoris Cyprus", ("zero",)),
    (42, None, None, "Within India", None),
    (43, None, None, "Medreich Ltd", ("zero",)),
    (44, None, None, "Adcock", ("zero",)),
    (45, None, None, "Cephtech", ("zero",)),
    (46, None, None, "Saimirra", ("zero",)),
    (47, None, None, "Genovo", ("zero",)),
    (49, None, None, None, ("sum", 29, 48)),
    (51, "section", "Gross Margin", None, ("formula", "=+C26-C49")),
    (52, None, None, None, ("pct", 51, 26)),
    (54, "section", "Manufacturing Expenses ( For manufacturing Locations Only ):", None, None),
    (55, None, None, "Man power Cost", ("pl_inr", "mfg_manpower")),
    (56, None, None, "Energy Cost", ("pl_inr", "mfg_energy")),
    (57, None, None, "Facility Maintenance", ("pl_inr", "mfg_facility")),
    (58, None, None, "Laboratory expenses", ("pl_inr", "mfg_lab")),
    (59, None, None, "Other Expenses", ("pl_inr", "mfg_consumables")),
    (60, None, None, "Admin Overheads", ("pl_inr", "mfg_admin")),
    (61, None, None, "Conversion Charges", ("pl_inr_sum", ["mfg_conversion", "mfg_conversion_ic"])),
    (62, None, None, "Sub-total", ("sum", 55, 61)),
    (64, "section", "SGNA", None, None),
    (65, None, None, "Manpower Cost", ("pl_inr", "sga_manpower")),
    (66, None, None, "Communication", ("pl_inr", "sga_communication")),
    (67, None, None, "Utilities", ("pl_inr", "sga_utilities")),
    (68, None, None, "Legal & Professional", ("pl_inr", "sga_legal")),
    (69, None, None, "Miscellaneous Exp.", ("pl_inr", "sga_admin")),
    (70, None, None, "Travelling Expenses", ("pl_inr", "sga_travelling")),
    (71, None, None, "Sales Promotion", ("pl_inr", "sga_sales_promo")),
    (72, None, None, "CIF Costs", ("pl_inr", "sga_forwarding")),
    (73, None, None, "Direct Selling cost", ("zero",)),
    (74, None, None, "Rates & Taxes / Rent", ("pl_inr", "sga_sales_promo_ic")),
    (75, None, None, "R & D / Formulation dev", ("pl_inr", "sga_rd_expenses")),
    (76, None, None, "Sub-total", ("sum", 65, 75)),
    (78, "section", "Finance Charges", None, ("pl_inr", "fin_subtotal")),
    (80, "section", "Depreciation", None, ("pl_inr_sum", ["depreciation", "amortisation"])),
    (81, "section", "Amortisation", None, None),
    (83, "section", "Total Expenses", None, ("formula", "=+C81+C80+C78+C76+C62")),
    (85, "section", "Profit before Tax", None, ("formula", "=+C51-C83")),
    (86, None, None, "Extra Ordinary Expenses", ("pl_inr", "extraordinary_expenses")),
    (87, None, None, "Other Income", ("pl_inr_sum", ["other_non_op_income", "dividend_income", "total_operational_income"])),
    (88, None, None, "Tax", ("pl_inr", "tax")),
    (90, "section", "Profit after Tax", None, ("formula", "=+C85-C88+C87-C86")),
    (92, None, None, "Minority Interest", ("pl_inr", "interim_dividend")),
    (94, "section", "Net PAT", None, ("formula", "=+C90-C92")),
    (97, None, None, "MEDREICH LIMITED", None),
    (98, "section", "BALANCE SHEET", None, None),
    (100, "section", "Shareholders' Equity & Liabilities", None, None),
    (102, None, None, "Equity Share Capital", ("bs_vlookup_neg", "Equity Share Capital")),
    (103, None, None, "Preference Share Capital", ("bs_vlookup_neg", "Preference Share Capital")),
    (104, None, None, "Share Premium Account", ("bs_vlookup_neg", "Share Premium Account")),
    (105, None, None, "Reserves & Surplus", ("bs_vlookup_neg_plus_netpat", "Reserves & Surplus")),
    (107, "section", "Loan from Banks - PCFC", None, ("bs_vlookup_neg", "Loan from Banks - PCFC")),
    (108, "section", "Loan from Banks - ECB", None, ("bs_vlookup_neg", "Loan from Banks - ECB")),
    (109, "section", "Deferred Tax Liability", None, ("bs_vlookup_neg", "Deferred Tax Liability")),
    (111, "section", "Minority Interest", None, ("bs_vlookup_neg", "Minority Interest")),
    (113, "section", "T O T A L", None, ("sum", 102, 112)),
    (115, "section", "Assets", None, None),
    (117, "section", "Fixed Assets", None, None),
    (118, None, None, "Gross Block", ("bs_vlookup_pos", "Gross Block")),
    (119, None, None, "Less : Depreciation", ("bs_vlookup_pos", "Less : Depreciation")),
    (120, None, None, "Net Block", ("formula", "=+C118+C119")),
    (121, None, None, "Cap WIP ( Including Advances to Capex Vendors )", ("bs_vlookup_pos", "Cap WIP ( Including Advances to Capex Vendors )")),
    (122, "section", "Investments", None, ("bs_vlookup_pos", "Investments")),
    (124, "section", "Goodwill on consolidation", None, ("zero",)),
    (126, "section", "Current Assets, Loans & Advances:", None, None),
    (127, None, None, "Inventories", ("bs_vlookup_pos", "Inventories")),
    (128, None, None, "Trade Debtors", ("bs_vlookup_pos", "Trade Debtors")),
    (129, None, None, "Cash and Bank Balances", ("bs_vlookup_pos", "Cash and Bank Balances")),
    (130, None, None, "Other Current Assets", ("bs_vlookup_pos", "Other Current Assets")),
    (131, None, None, "Loans & Advances", ("bs_vlookup_pos", "Loans & Advances")),
    (132, None, None, "Sub-Total ( A )", ("sum", 127, 131)),
    (134, "section", "Less :  Current Liabilities & Provisions", None, None),
    (135, None, None, "Trade Creditors", ("bs_vlookup_neg", "Trade Creditors")),
    (136, None, None, "Provisions", ("bs_vlookup_neg", "Provisions")),
    (137, None, None, "Sub-Total ( B )", ("sum", 135, 136)),
    (139, "section", "Net Current Assets ( A - B )", None, ("formula", "=+C132-C137")),
    (142, "section", "T O T A L", None, ("formula", "=+C139+C124+C122+C121+C120")),
]


def _pl_inr_ref(row_of: dict, line_key: str) -> str:
    """'PL INR '!$B$<row> -- column B is PL INR's own ACTUAL (INR lakh) column (A=Line label,
    B=Actual, C=Budget, D=Variance, E=Status). FIXED 2026-11-05: an earlier version of this
    function pointed at column C (Budget) -- every BS PL Format cell built from it carried the
    CORRECT cached value (independently computed from `_pl_inr_value`'s own `actual_lakh` read)
    but the WRONG formula text, so a real Excel recalculation would have silently overwritten
    every one of these cells with PL INR's BUDGET figure instead of its Actual one -- the exact
    "cached value lies, only a real recalculation catches the wrong reference" defect class this
    project has hit (and fixed) multiple times before in WF-4 itself. Caught here by code review,
    not by a live recalculation -- disclosed, not papered over."""
    return f"'PL INR '!$B${row_of[line_key]}"


def _pl_inr_value(by_key: dict, line_key: str) -> float:
    return float((by_key.get(line_key) or {}).get("actual_lakh") or 0)


def _split_cell_ref(ref: str) -> tuple[str, str]:
    m = re.match(r"^([A-Z]+)(\d+)$", ref)
    if not m:
        raise ValueError(f"not a plain cell reference: {ref!r}")
    return m.group(1), m.group(2)


def _bs_vlookup_formula_lit(label: str, mapping_range: str, negate: bool) -> str:
    """Builds the VLOOKUP formula text with the lookup label as a quoted Excel string literal
    (not a cell reference -- the reference workbook looks up by A/B column cell reference, but a
    literal string is equivalent and avoids needing the label ALSO written into an unused cell)."""
    first, last = mapping_range.split(":")
    fc, fr = _split_cell_ref(first)
    lc, lr = _split_cell_ref(last)
    sign = "-" if negate else ""
    esc = label.replace('"', '""')
    return f'=IFERROR({sign}VLOOKUP("{esc}",\'Mapping \'!${fc}${fr}:${lc}${lr},2,FALSE)/100000,0)'


def _bs_value(bs_by_mis_format: dict, label: str, negate: bool) -> float:
    v = bs_by_mis_format.get(label)
    if v is None:
        return 0.0
    return round((-float(v) if negate else float(v)) / 100000.0, 4)


def _additive_terms(formula: str) -> list[tuple[int, int]]:
    """'=+C118+C119' -> [(1, 118), (1, 119)]; '=+C90-C92' -> [(1, 90), (-1, 92)]. Every
    same-sheet 'formula'-kind row in ROWS is a pure sum/difference of earlier C<row> cells (the
    reference's own formula shape, verified against every entry above) -- this lets the cached
    value be computed EXACTLY the same way the formula text itself will, from `computed[]`,
    rather than risking the two drifting apart."""
    return [(1 if sign != "-" else -1, int(n)) for sign, n in re.findall(r"([+-])C(\d+)", formula)]


def _bs_by_mis_format(bs_rows: list[dict]) -> dict[str, float]:
    out: dict[str, float] = {}
    for r in bs_rows:
        mf = r.get("mis_format")
        if mf:
            out[mf] = out.get(mf, 0.0) + float(r.get("expected_balance") or 0.0)
    return out


def _write_period_column(ws, fmt, line_defs_by_key: dict, row_of: dict, by_key: dict,
                         bs_by_mis_format: dict, mapping_range: str, value_col: int,
                         is_current: bool = True, pl_cell=None) -> dict[int, float]:
    """Writes ONE period's own INR'lakh column at `value_col`, using the SAME row-by-row sourcing
    (`ROWS`) every period shares -- `by_key`/`bs_by_mis_format` are THAT period's own frozen
    figures (current period: live; historical: from `monthly_history`/`bs_monthly_history`).

    is_current=False (a CLOSED, historical period): every `pl_inr`/`pl_inr_sum`/`bs_vlookup_*`
    row is written as a plain FROZEN VALUE, never a formula -- a historical period's `PL INR `
    reference would silently point at the CURRENT month's own B column (there is only one `PL
    INR ` column per line, not one per period), and a historical BS VLOOKUP would silently read
    the Mapping pivot's CURRENT point-in-time balance instead of that period's own -- both would
    be real, wrong formulas that merely happen to carry the right CACHED value, the exact defect
    class `_pl_inr_ref`'s own 2026-11-05 fix already disclosed. Same-sheet aggregation rows
    (`sum`/`pct`/`formula`) stay formulas regardless -- they only ever reference `computed[]`
    cells on THIS SAME column, which is always correct.

    Returns `computed[row]` so a sibling USD column (and this SAME column's own same-sheet
    SUM/formula rows, which only ever reference THIS column by construction) can reuse it."""
    col = wf4mod._col_letter(value_col)
    computed: dict[int, float] = {}
    for row, kind, section_label, line_label, source in ROWS:
        r0 = row - 1
        if source is None:
            continue
        kind0 = source[0]
        if kind0 == "zero":
            ws.write_number(r0, value_col, 0.0, fmt["money"])
            computed[row] = 0.0
        elif kind0 in ("pl_inr", "pl_inr_sum") and pl_cell is not None:
            # 2026-11-18 customer layout: every P&L row (current AND historical month) is a live formula into that
            # month's own PL INR Actual cell (a monthly movement), never a frozen cumulative history value.
            keys = [source[1]] if kind0 == "pl_inr" else list(source[1])
            got = [pl_cell(k) for k in keys]
            got = [g for g in got if g[0] is not None]
            if not got:
                ws.write_string(r0, value_col, "N/A")
                computed[row] = 0.0
            else:
                vals = [g[1] for g in got]
                num = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals)
                value = round(sum(vals), 4) if num else "N/A"
                refs = [g[0] for g in got]
                # A blank source cell (a manual line with no monthly split) must read "N/A", never a silent 0.
                formula = (f'=IF(ISNUMBER({refs[0]}),{refs[0]},"N/A")' if len(refs) == 1
                           else f'=IF(COUNT({",".join(refs)})={len(refs)},SUM({",".join(refs)}),"N/A")')
                ws.write_formula(r0, value_col, formula, fmt["money"], value)
                computed[row] = value if num else 0.0
                if not num:
                    computed.setdefault(-1, set()).add(row)        # rows whose INR value is "N/A" (USD must say so too)
        elif kind0 == "pl_inr":
            # If `line_key` is not in `row_of` (a genuinely incomplete PL INR line set --
            # e.g. a diagnostic build that never carries the full 58-line set), disclose it as
            # N/A rather than raising KeyError -- the same "N/A, never fabricated" discipline
            # the monthly-history grid already uses for an unavailable period.
            line_key = source[1]
            if line_key not in row_of or (line_key not in by_key):
                ws.write_string(r0, value_col, "N/A")
                computed[row] = 0.0
            else:
                value = round(_pl_inr_value(by_key, line_key), 4)
                if is_current:
                    ws.write_formula(r0, value_col, "=" + _pl_inr_ref(row_of, line_key), fmt["money"], value)
                else:
                    ws.write_number(r0, value_col, value, fmt["money"])
                computed[row] = value
        elif kind0 == "pl_inr_sum":
            keys = [k for k in source[1] if k in row_of and k in by_key]
            if not keys:
                ws.write_string(r0, value_col, "N/A")
                computed[row] = 0.0
            else:
                value = round(sum(_pl_inr_value(by_key, k) for k in keys), 4)
                if is_current:
                    formula = "=" + "+".join(_pl_inr_ref(row_of, k) for k in keys)
                    ws.write_formula(r0, value_col, formula, fmt["money"], value)
                else:
                    ws.write_number(r0, value_col, value, fmt["money"])
                computed[row] = value
        elif kind0 == "sum":
            first, last = source[1], source[2]
            value = round(sum(computed.get(r, 0.0) for r in range(first, last + 1)), 4)
            ws.write_formula(r0, value_col, f"=SUM({col}{first}:{col}{last})", fmt["money"], value)
            computed[row] = value
        elif kind0 == "pct":
            num_row, den_row = source[1], source[2]
            den = computed.get(den_row, 0.0)
            value = round(computed.get(num_row, 0.0) / den, 4) if den else 0.0
            ws.write_formula(r0, value_col, f"=IFERROR({col}{num_row}/{col}{den_row},0)", fmt["money"], value)
            computed[row] = value
        elif kind0 == "formula":
            # Re-letter ROWS' own hardcoded "C<row>" references onto THIS period's own column --
            # a plain string .replace("C", col) would be unsafe in general (it could corrupt
            # anything else containing a literal "C"); every formula string in ROWS is checked
            # (by _additive_terms' own identical regex) to consist ONLY of +/-/digits/"C<row>",
            # so a targeted regex substitution is exact, never a blind text replace.
            formula_text = re.sub(r"C(\d+)", lambda m: f"{col}{m.group(1)}", source[1])
            value = round(sum(sign * computed.get(r, 0.0) for sign, r in _additive_terms(source[1])), 4)
            ws.write_formula(r0, value_col, formula_text, fmt["money"], value)
            computed[row] = value
        elif kind0 in ("bs_vlookup_neg", "bs_vlookup_pos"):
            label = source[1]
            negate = kind0 == "bs_vlookup_neg"
            value = _bs_value(bs_by_mis_format, label, negate=negate)
            if is_current:
                ws.write_formula(r0, value_col, _bs_vlookup_formula_lit(label, mapping_range, negate=negate),
                                fmt["money"], value)
            else:
                ws.write_number(r0, value_col, value, fmt["money"])
            computed[row] = value
        elif kind0 == "bs_vlookup_neg_plus_netpat":
            label = source[1]
            base_value = _bs_value(bs_by_mis_format, label, negate=True)
            value = round(base_value + computed.get(94, 0.0), 4)
            if is_current:
                base_formula = _bs_vlookup_formula_lit(label, mapping_range, negate=True)[1:]   # drop leading '='
                ws.write_formula(r0, value_col, f"={base_formula}+{col}94", fmt["money"], value)
            else:
                ws.write_number(r0, value_col, value, fmt["money"])
            computed[row] = value

    return computed


# Client feedback (2026-11-24, items 1/2): the Inter-Company Sales / Inter-Company Purchases
# "Out of India"/"Within India" per-entity breakdown rows (8-14 real entity rows + spacer labels,
# surrounded by the section's own header/blank rows) are all confirmed-real zeros for Medreich
# India (see module docstring) -- the client wants them hidden, not deleted (this project's
# standing hide-not-delete convention: a physical delete renumbers every row below and every
# cross-sheet/ROW_MAP reference keyed off this sheet's own row numbers).
HIDDEN_ROWS_1 = range(9, 25)     # rows 9-24 (Inter-Company Sales breakdown)
HIDDEN_ROWS_2 = range(32, 48)    # rows 32-47 (Inter-Company Purchases breakdown)


def _hide_rows(ws, rows1):
    """Hide these 1-indexed rows. Hidden, not deleted, so no row below moves and no formula or
    cross-sheet reference changes (same convention as `mis_wf6a_plant_sheets._hide_rows` /
    `mis_wf6a_pl_statements.py`'s rows-77/79/81 fix -- each WF-6A phase keeps its own copy of this
    helper, per this project's established convention)."""
    if hasattr(type(ws), "force_hidden_rows"):
        ws.force_hidden_rows(r - 1 for r in rows1)
    else:
        for r in rows1:
            ws.set_row(r - 1, None, None, {"hidden": True})


def _write_section_and_labels(ws, fmt):
    """Writes column A/B (section headers + line labels) once -- shared by every period column,
    independent of single-period vs. multi-period mode."""
    for row, kind, section_label, line_label, _source in ROWS:
        r0 = row - 1
        if section_label:
            ws.write_string(r0, SECTION_COL, section_label, fmt["hdr"] if kind == "section" else fmt["label"])
        if line_label:
            ws.write_string(r0, LABEL_COL, line_label, fmt["label"])


_HEADER_ROW0 = 1   # Excel row 2 -- below the title (row 1), above every ROWS entry (row 5+)


def _usd_value(inr_value: float, rate) -> float | None:
    if rate is None or float(rate) == 0:
        return None
    return round(float(inr_value) / float(rate) * 100.0, 4)


def _pl_cell_for(stm, period):
    """pl_cell hook for `_write_period_column`: (formula ref, cached value) of `line_key` in PL INR's Actual column for
    `period` under the customer layout (mis_wf6a_pl_statements)."""
    import mis_wf6a_pl_statements as st
    acol, letter = st.m_act(st.month_k(period)), st.L(st.m_act(st.month_k(period)))

    def pl_cell(line_key):
        r = stm["row_of"].get(line_key)
        if r is None:
            return None, None
        return f"'{st.PL_INR_SHEET}'!{letter}{r}", stm["inr_value"].get((r, acol))
    return pl_cell


def _write_bs_pl_format(wb, fmt, line_defs_by_key: dict, row_of: dict, pl_inr_lines: list[dict],
                        bs_rows: list[dict], mapping_range: str,
                        monthly_history: dict | None = None, fiscal_year_periods: list[str] | None = None,
                        current_period: str | None = None, bs_monthly_history: dict | None = None,
                        rate_by_period: dict | None = None, stm: dict | None = None):
    """mapping_range: Mapping sheet's own BS-pivot A1 range for THIS build, e.g. 'A57:B60' --
    from `mis_wf6a_mapping.pt_mapping6_range(payload)`. pl_inr_lines/bs_rows: the CURRENT
    period's own live `calc.wf4_pl_inr_result`/BS rows (same shape every pre-existing caller
    already supplies).

    monthly_history/fiscal_year_periods/current_period/bs_monthly_history/rate_by_period (added
    2026-11-05, owner direction -- see module docstring's own dated Scope correction): when all
    five are supplied, writes ONE (INR'lakh, USD'K) column pair PER PERIOD in
    `fiscal_year_periods`, reusing `PL INR `/`PL USD`'s own already-computed history and rate
    cells -- never a second, independently-maintained rate. Historical periods' own P&L-sourced
    rows are FROZEN VALUES (from `monthly_history`, matching the same "a closed month is never
    retroactively recomputed" convention `PL INR `'s own monthly grid already uses); only the
    CURRENT period's column stays a live formula into `PL INR `'s own B column. Absent (the
    pre-2026-11-05 default), this falls back to the original single-column, current-period-only
    behaviour unchanged -- a true no-op for every caller that never supplies these."""
    ws = wb.add_worksheet(SHEET_NAME)
    _write_section_and_labels(ws, fmt)
    by_key_current = {l["line_key"]: l for l in pl_inr_lines}
    bs_current = _bs_by_mis_format(bs_rows)

    if monthly_history is None or not fiscal_year_periods or not current_period:
        _write_period_column(ws, fmt, line_defs_by_key, row_of, by_key_current, bs_current,
                             mapping_range, VALUE_COL,
                             pl_cell=_pl_cell_for(stm, current_period) if (stm and current_period) else None)
        ws.set_column(SECTION_COL, SECTION_COL, 38)
        ws.set_column(LABEL_COL, LABEL_COL, 45)
        ws.set_column(VALUE_COL, VALUE_COL, 18)
        ws.freeze_panes(0, 2)
        _hide_rows(ws, HIDDEN_ROWS_1)
        _hide_rows(ws, HIDDEN_ROWS_2)
        return ws

    bs_monthly_history = bs_monthly_history or {}
    rate_by_period = rate_by_period or {}

    # Customer layout (feedback 2026-11-18 #3, "copy the format which is in the actual sheet"): each month is a block of
    # [USD'K, INR'lakh] starting at column D with one spacer column between blocks (D/E, G/H, J/K, ...); row 2 carries the
    # month title, row 3 the unit captions, row 4 the rate used.
    col = 3
    for period in fiscal_year_periods:
        usd_col, inr_col = col, col + 1
        y, m = period.split("-")
        month_name = ["Jan", "Feb", "March", "April", "May", "June", "July", "Aug", "Sep", "Oct", "Nov", "Dec"][int(m) - 1]
        ws.write_string(_HEADER_ROW0, usd_col, f"{month_name} '{y[2:]}", fmt["hdr"])
        ws.write_string(_HEADER_ROW0 + 1, usd_col, "USD'K", fmt["hdr"])
        ws.write_string(_HEADER_ROW0 + 1, inr_col, "INR'lakh", fmt["hdr"])

        if period == current_period:
            computed = _write_period_column(ws, fmt, line_defs_by_key, row_of, by_key_current,
                                           bs_current, mapping_range, inr_col, is_current=True,
                                           pl_cell=_pl_cell_for(stm, period) if stm else None)
        else:
            hist_lines = monthly_history.get(period) or {}
            by_key_hist = {lk: {"actual_lakh": v.get("actual_lakh")} for lk, v in hist_lines.items()
                          if v.get("available")}
            bs_hist = bs_monthly_history.get(period) or {}
            computed = _write_period_column(ws, fmt, line_defs_by_key, row_of, by_key_hist,
                                           bs_hist, mapping_range, inr_col, is_current=False,
                                           pl_cell=_pl_cell_for(stm, period) if stm else None)

        rate = rate_by_period.get(period)
        rate_ref = stm["rate_cell"](period) if stm else _pl_usd_rate_cell_ref(fiscal_year_periods, period)
        if rate_ref is not None and rate:
            ws.write_formula(_HEADER_ROW0 + 2, usd_col, f"={rate_ref}", fmt["money"], float(rate))   # row 4: the rate used (linked)
        # BUG FIX (client feedback 2026-11-24, items 3/5/6 -- D29/D51/D55.../D102 "formula not coming
        # through"): this used to iterate `data_rows`, built from `row_of` -- PL INR's OWN row
        # numbers for each line_key -- and test `row1 (a PL-INR row number) in computed` where
        # `computed`'s keys are THIS sheet's (BS PL Format's) own ROW numbers (8, 26, 29, 51, 55...).
        # The two numberings are unrelated, so a USD cell was only ever written when a PL-INR row
        # number happened to COINCIDE with a BS PL Format row number that also had a computed value
        # -- pure coincidence, not a real selection rule, and it also could never reach the Balance
        # Sheet section at all (BS rows are never PL INR line_keys, so they were never in `row_of`/
        # `data_rows` in the first place -- hence D102 and every other BS row). Fixed: iterate
        # `computed`'s own BS PL Format row keys directly (the same 'row' numbers `_write_period_column`
        # just wrote the INR column against), exactly matching the already-working rows' own pattern
        # (e.g. D8/D49/D52/D56 before this fix).
        inr_col_letter = wf4mod._col_letter(inr_col)
        for row1 in sorted(k for k in computed if isinstance(k, int) and k > 0):
            r0 = row1 - 1
            value = _usd_value(computed[row1], rate)
            if row1 in computed.get(-1, ()):
                value = None
            if rate_ref is None:
                ws.write_string(r0, usd_col, "N/A")
                continue
            formula = f'=IFERROR({inr_col_letter}{row1}/{rate_ref}*100,"N/A")'
            ws.write_formula(r0, usd_col, formula, fmt["money"], value if value is not None else "N/A")
        col += 3

    ws.write_string(_HEADER_ROW0 + 2, 2, "USD rate", fmt["label"])
    ws.set_column(SECTION_COL, SECTION_COL, 38)
    ws.set_column(LABEL_COL, LABEL_COL, 45)
    ws.set_column(2, col - 1, 16)
    ws.freeze_panes(0, 2)
    # Client feedback 2026-11-23 (item 4): show only the months the engine has processed -- April..<current month> -- and
    # hide the later months' blocks. After an August run: April, May, June, July, August are visible. The style profile
    # (taken from the client's multi-year sheet) hides D:BT, which hid April itself, so visibility is stated explicitly.
    hidden_cols, visible_cols = bs_pl_format_columns(fiscal_year_periods, current_period)
    if hasattr(type(ws), "force_visible"):
        ws.force_visible(visible_cols)
        ws.force_hidden(hidden_cols)
    _hide_rows(ws, HIDDEN_ROWS_1)
    _hide_rows(ws, HIDDEN_ROWS_2)
    return ws


LAST_HIDDEN_COL0 = 120          # the style profile (the client's multi-year sheet) has columns out to ~DE; everything past the processed months is hidden


def bs_pl_format_columns(fiscal_year_periods: list[str], current_period: str) -> tuple[list[int], list[int]]:
    """(hidden, visible) 0-indexed columns. Month block i = USD'K, INR'lakh and a spacer, starting at column D (index 3). A block is
    visible when its month is not after `current_period`; EVERY column after the last visible block (up to LAST_HIDDEN_COL0) is hidden, whether or
    not this build wrote a block there -- the profile has stray columns of its own there (found live: U stayed visible). A current period that
    is not in the list (should not happen) leaves every block visible rather than hiding data."""
    last = fiscal_year_periods.index(current_period) if current_period in fiscal_year_periods else len(fiscal_year_periods) - 1
    visible = [3 + 3 * i + j for i in range(last + 1) for j in range(3)]
    hidden = list(range(max(visible) + 1, LAST_HIDDEN_COL0))
    return hidden, visible


def _pl_usd_rate_cell_ref(fiscal_year_periods: list[str], period: str) -> str:
    """The SAME `'PL USD '!$<col>$1` address `mis_wf4_workbook._write_pl_usd` itself computes
    for this period's own rate cell (via the SAME shared `_period_quarter_layout`, start_col_idx0
    `2`, matching `_write_pl_usd`'s own call) -- never a second, independently-tracked rate."""
    a_col0, _ = wf4mod._period_quarter_layout(fiscal_year_periods, 2)["month_cols"][period]
    return f"'{wf4mod.USD_SHEET}'!${wf4mod._col_letter(a_col0)}${wf4mod.USD_RATE_ROW0 + 1}"


class PayloadError(ValueError):
    pass


_REQUIRED_KEYS = ("pl_inr_line_defs", "pl_inr_results", "bs_rows", "mapping_range")


def build(payload: dict) -> bytes:
    """Standalone entry point (same convention as the other WF-4/WF-5/WF-6A phases): builds a
    workbook containing ONLY this sheet, for offline testing. The WF-6 merge
    (`mis_wf6a_final_workbook.py`) calls `_write_bs_pl_format` directly against the SAME shared
    `wb`/`fmt`, like every other WF-6A tab."""
    import io

    import xlsxwriter

    import mis_format_profile as fmtprofile

    if not isinstance(payload, dict):
        raise PayloadError("payload must be a JSON object")
    missing = [k for k in _REQUIRED_KEYS if k not in payload]
    if missing:
        raise PayloadError(f"payload missing required key(s): {missing}")

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_numbers": False, "strings_to_formulas": False})
    fmt = fmtprofile.base_formats(wb)
    line_defs_by_key = {l["line_key"]: l for l in payload["pl_inr_line_defs"]}
    row_of = {l["line_key"]: 3 + i for i, l in enumerate(payload["pl_inr_line_defs"])}
    _write_bs_pl_format(wb, fmt, line_defs_by_key, row_of, payload["pl_inr_results"],
                        payload["bs_rows"], payload["mapping_range"],
                        monthly_history=payload.get("monthly_history"),
                        fiscal_year_periods=payload.get("fiscal_year_periods"),
                        current_period=payload.get("current_period"),
                        bs_monthly_history=payload.get("bs_monthly_history"),
                        rate_by_period=payload.get("rate_by_period"))
    wb.close()
    return buf.getvalue()
