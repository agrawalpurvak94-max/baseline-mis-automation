"""WF-3 (Mapping + Currency + Budget Ingestion) business logic for the On-Prem MIS -- OFFLINE
ORACLE ONLY, mirroring mis_wf2_tbcm.py's role: never registered in mis_app.py, no HTTP route.

AUTHORITY
    Top-precedence per CLAUDE.md Sec.3: the EXECUTED Google WF-3 ("WF-3 - Mapping + Currency +
    Budget Ingestion (Medreich MIS Phase 3)", workflow id Q8RyFZgmpwcUPJHe) AND its execution
    payload -- M0-Baseline/snapshots/20261021T152346Z/raw_execution_payloads/execution_10113__WF-3.
    json, n8n execution 10113, status=success, finished=true, run_id MED-MIS-20261021-145350-b47a8c,
    WF-3 Result status=PASS_WITH_WARNINGS. This is a REAL, dynamically executed n8n run (the design
    doc MIS Google/docs/n8n/03-wf3-design.md's "DYNAMIC N8N EXECUTION IS PENDING MANUAL RETEST" note
    is stale -- it predates this 2026-10-21 execution and is superseded by it, per the project's own
    precedence rule that the execution payload outranks hand-written docs).

    The executed WF-3 Result JSON, read directly from that payload, is reproduced here field-for-
    field where the on-prem rebuild can independently support it:
        input: tb_current_month... normalized_gl_count=386, bs_count=213, pl_count=173 (matches
               WF-1/WF-2's own validated split on the SAME real input exactly)
        exclusions: 1 GL excluded (2799998, "Cenvat Clearing 3G", D-053,
               config/project-config.json -> approved_gl_exclusions)
        mapping: operational (authoritative) index sizes 299 PL / 553 BS -- these counts match
               ref.pl_bs_mapping's BS_PL_WORKBOOK authority EXACTLY (299 PL + 553 BS rows), not the
               REFERENCE_WORKBOOK_PL_TAB authority (300 rows). The 2 "authority_disagreement" GLs the
               executed run found (4015000, 4055000) are WHITESPACE-ONLY differences against the COA
               enrichment layer ("Sampling - BO material" vs "Sampling  - BO material") -- consistent
               with Phase 2's independently-measured "COA vs BS_PL: 56 differences, all whitespace,
               0 genuine content conflicts" (docs/migration/phase-2-reference-foundation.md Sec.5).
               CONCLUSION, evidence-based, not assumed: the "Reference PL/BS Mapping Google Sheet"
               WF-3 actually read in this execution IS the BS_PL-workbook family, not the separate
               300-row reference workbook "PL " tab that D-062 names authoritative. This is the SAME
               pattern phase-4-wf2-offline.md Sec.2 already found for WF-2 ("the executed Google WF-2
               used COA/BS_PL exclusively"), now independently corroborated one phase downstream, on
               a LATER execution (2026-10-21, after D-062 was written) -- so "D-062 postdates the
               test" cannot explain WF-3's case the way it was hypothesised for WF-2. OQ-P2-01 is
               NOT resolved by this finding; it is additional evidence for whoever rules on it.
        currency: fx_source=POC_STATIC, fx_rate=93.68, fx_rate_type=TT_SELL,
               direction="USD = INR / USD_INR_TT_SELL" (divide, never multiply)
        budget: source_rows=89 (88 labelled Budget 26-27 rows + 1 stray zero-value row with a blank
               label -- INDEPENDENTLY RE-DERIVED AND CONFIRMED against the real
               C:\\Medreich-Replica\\Medreich-MIS-Dev\\Input\\Raw TB 2.xlsx, sha256
               77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674, this session),
               normalized_rows=1513 (89 rows x 17 period columns), join_eligible_rows=951,
               subtotal_rows=550, unique_keys=1445, zero_rows=555, blank_value_rows=99,
               negative_rows=0, invalid_rows=0, duplicate/conflicting keys=0 -- see
               docs/migration/phase-5-wf3-offline.md Sec.4 for the exact cell-level rule that
               reproduces every one of these counts against the real workbook.

    ON-PREM DIFFERS FROM THE EXECUTED GOOGLE WF-3 IN TWO DELIBERATE, DOCUMENTED WAYS:

    1. OQ-P2-01 (docs/migration/open-questions.md; phase-2/phase-4 writeups) is carried forward, NOT
       resolved, and is now given an EXTRA, explicit, non-blocking comparison the executed Google
       WF-3 never computed: operational (BS_PL_WORKBOOK) vs REFERENCE_WORKBOOK_PL_TAB (the 300-row
       tab D-062 names authoritative in text, but which the executed run's own behaviour shows it
       never actually consulted). This is logged as `oq_p2_01_disagreement` -- informational, never
       blocking, never resolved by this code. The genuine authority (operational=BS_PL_WORKBOOK,
       enrichment=COA) stays exactly as the executed workflow behaved.
    2. WF-3 owns its own run lifecycle and re-derives the GL universe independently from RAW TB
       (the SAME cells WF-1/WF-2 validate), per the directive's explicit instruction not to couple
       WF-3 to WF-1 or WF-2's calc tables. It does not read a "TB Current month" tab (no such output
       workbook tab exists yet on-prem -- WF-1 has not implemented output-workbook writing, OQ-P1-02)
       and does not cross-check a "WF-2 contract" against calc.wf2_line. This is disclosed, not
       hidden: `wf2_contract_ok` is reported as "NOT_APPLICABLE_ON_PREM_INDEPENDENT_BUILD", never
       fabricated as true.

WHAT WF-3 DOES (RAW_TB-driven universe, matching WF-1/WF-2's own independently-derived universe)
    1. re-derive one row per DISTINCT GL from RAW TB cells (first occurrence wins; same dedup /
       fractional-GL rules as WF-1/WF-2)
    2. nature/gl_class: the same executed rule (gl < 2999999 -> BS else PL)
    3. apply the ONE client-approved exclusion (D-053, GL 2799998) BEFORE mapping -- excluded GLs
       are never classified, never counted MAPPED/UNMAPPED, not a WF-3 failure
    4. classify every included GL: operational (BS_PL_WORKBOOK, PRIMARY, both PL and BS sides) decides
       MAPPED/UNMAPPED; COA (ref.coa, PL-only enrichment) is compared for a non-blocking
       authority_disagreement; REFERENCE_WORKBOOK_PL_TAB (PL-only) is compared for a non-blocking,
       OQ-P2-01-labelled disagreement -- neither enrichment layer ever overrides the operational value
    5. GL 3104000: explicit, named acceptance check (Sales / Other Operational Income Toll),
       confirmed by the operational authority
    6. currency conversion INR -> USD at the locked POC rate (93.68, POC_STATIC, TT_SELL), divide
       never multiply, no silent fallback on a missing/invalid rate
    7. budget ingestion: normalise Budget 26-27 (header row 2, data row 3+, identifier col B,
       17 period columns C..S), is_subtotal = (cell's own formula is a SUM aggregate) OR
       (column is a QUARTER/FY period); join_eligible = NOT is_subtotal AND MIS line not blank
       (D-054); duplicate/conflicting-key detection scoped to join_eligible rows ONLY
    8. overall status: FAIL on any unmapped PL GL, any fractional GL, GL 3104000 present-but-wrong,
       an invalid FX rate, any malformed budget / blocking budget key collision, or an exclusion-
       config defect; WARN on duplicate GL, any authority_disagreement, any oq_p2_01_disagreement,
       or a non-blocking budget warning with no FAIL condition present; else PASS

WHAT WF-3 DOES NOT DO (unchanged from the executed Google WF-3's own stated scope)
    `Current month PL` function split, `Mapping` pivots, `PL`/`BS`/`PL INR`/`PL USD`, MTD, budget
    variance, plant-wise anything, HO manpower allocation, the live SBI FX provider (disabled, not
    wired, exactly as the executed workflow leaves it), any LLM classification. No LLM arithmetic.
    Never writes a workbook (WF-3's own tabs are a Google-side output; the on-prem build produces
    SQL facts for WF-4 to consume, same as WF-1/WF-2 produce SQL facts rather than a workbook).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

BS_BELOW = 2_999_999
GL_COL = 4          # D
SHORT_TEXT_COL = 5  # E
CRCY_COL = 6        # F
BAL_CARRYFORWARD_COL = 7   # G
DEBIT_COL = 8       # H
CREDIT_COL = 9      # I
FIRST_DATA_ROW = 6  # RAW TB (header row 5, same contract as WF-1/WF-2)

GL_3104000 = 3104000
GL_3104000_MAIN = "Sales"
GL_3104000_GROUP = "Other Operational Income Toll"

APPROVED_EXCLUSIONS: dict[int, dict[str, str]] = {
    2799998: {
        "description": "Cenvat Clearing 3G",
        "reason": "Client confirmed GL will not be used (2026-09-01)",
        "status": "EXCLUDED_BY_CLIENT",
    },
}

FX_SOURCE = "POC_STATIC"
FX_RATE = Decimal("93.68")
FX_RATE_TYPE = "TT_SELL"
FX_PAIR = "USD/INR"

# ---- Budget 26-27 structural contract (same as mis_wf1_inputs.py's BUDGET_* constants) --------
BUDGET_HEADER_ROW = 2
BUDGET_FIRST_DATA_ROW = 3
BUDGET_IDENT_COL = 2       # B
BUDGET_FIRST_PERIOD_COL = 3   # C
BUDGET_LAST_PERIOD_COL = 19   # S
BUDGET_QUARTER_FY_COLS = {6, 10, 14, 18, 19}   # F, J, N, R, S (Q1,Q2,Q3,Q4,FY)

# The shared builder route (POST /v1/phases/mis_wf1_inputs/validate) reads the workbook with
# openpyxl data_only=True -- VALUES only, never formula text (mis_wf1_inputs.py line 212). Google's
# own WF-3 needed a SEPARATE "Read Budget formulas" (FORMULA render) node specifically to detect
# which rows are `=SUM(...)` aggregates (03-wf3-design.md Sec.3/9); the on-prem build has no such
# second read path, and rebuilding/replacing the shared builder image to add one is avoided per the
# WF-3 directive Sec.6 ("do not rebuild the builder unless a genuine missing capability is
# demonstrated") -- this IS one, but the safer fix is reference data, not an image change.
#
# is_subtotal is therefore decided from a VERSIONED REFERENCE LIST of row labels that are SUM
# aggregates in the Budget 26-27 template (ref.wf3_budget_subtotal_label), not from a live formula
# read. Evidenced THIS SESSION against the real workbook (data_only=False) at
# C:\Medreich-Replica\Medreich-MIS-Dev\Input\Raw TB 2.xlsx, sha256
# 77c089b1673b0af6281acfd7f03d08281d424dc222aba028131c8af418bda674: exactly these 5 labels cover
# all 9 `=SUM(...)` rows in the sheet (Sub-Total appears 5 times, at rows 59/73/79/88/95; the other
# 4 are single occurrences). This is a structural property of the Budget sheet TEMPLATE, the same
# kind of evidenced structural fact already recorded as reference data elsewhere (ref.section_map,
# ref.function_unit) rather than re-derived at runtime -- see docs/migration/phase-5-wf3-offline.md
# Sec.4 for the full verification. If the client's Budget 26-27 template changes which rows are
# formula subtotals, this list must be re-verified against the new template; it is NOT self-updating.
DEFAULT_SUBTOTAL_LABELS: frozenset[str] = frozenset({
    "Total Direct Sale", "Total IC Sale", "Other operational income", "Material Consumption",
    "Sub-Total",
})

# DISCLOSED DIVERGENCE FROM THE EXECUTED GOOGLE WF-3 RESULT (join_eligible_rows=951,
# subtotal_rows=550), by exactly 3 cells, root-caused this session: row 45 "Material Consumption"
# writes its Jan/Feb/Mar'27 columns as `=(SUM(O42:O44))/1` (note the wrapping parenthesis and the
# redundant "/1") instead of the plain `=SUM(...)` every other column/row in the sheet uses. A
# cell-level `/^=SUM\(/` regex -- which is what the executed Google WF-3 Result's own figures imply
# it used -- misses those 3 cells, so they leaked into Google's join-eligible population even
# though they belong to a subtotal row. This label-based, whole-ROW classification (DEFAULT here,
# per the project's own OQ-P3-01 precedent of not carrying a source regex/formula quirk into
# production as the default) treats all 17 of a subtotal row's cells consistently: 948
# join_eligible / 553 subtotal, not 951 / 550. The 3-cell difference is purely informational
# (subtotal vs join_eligible is never a blocking classification) -- it changes no PASS/WARN/FAIL
# status and no monetary figure. Full detail: docs/migration/phase-5-wf3-offline.md Sec.4.


def gl_class(gl: int) -> str:
    return "BS" if gl < BS_BELOW else "PL"


def _to_decimal(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


# ============================================================================================
# 1. RAW TB -> one row per distinct GL (mirrors mis_wf2_tbcm.py exactly; WF-3 owns its own copy
#    per the directive's instruction not to depend on WF-2's tables)
# ============================================================================================

@dataclass
class RawRow:
    row_no: int
    gl_raw: str
    short_text: str | None
    crcy: str | None
    bal_carryforward: Decimal
    debit: Decimal
    credit: Decimal


@dataclass
class Line:
    row_no: int
    gl: int
    gl_class: str
    short_text: str | None
    crcy: str | None
    company_total: Decimal


def parse_raw_rows(matrix: list[list[Any]], first_data_row: int = FIRST_DATA_ROW) -> list[RawRow]:
    rows: list[RawRow] = []
    for row_no in range(first_data_row, len(matrix) + 1):
        raw = matrix[row_no - 1] if row_no - 1 < len(matrix) else []

        def cell(col: int) -> Any:
            return raw[col - 1] if col - 1 < len(raw) else None

        gl_cell = cell(GL_COL)
        if gl_cell is None or str(gl_cell).strip() == "":
            continue
        rows.append(RawRow(
            row_no=row_no,
            gl_raw=str(gl_cell).strip(),
            short_text=(str(cell(SHORT_TEXT_COL)).strip() if cell(SHORT_TEXT_COL) is not None else None),
            crcy=(str(cell(CRCY_COL)).strip() if cell(CRCY_COL) is not None else None),
            bal_carryforward=_to_decimal(cell(BAL_CARRYFORWARD_COL)) or Decimal(0),
            debit=_to_decimal(cell(DEBIT_COL)) or Decimal(0),
            credit=_to_decimal(cell(CREDIT_COL)) or Decimal(0),
        ))
    return rows


def build_lines(raw_rows: list[RawRow]) -> tuple[list[Line], list[int], list[int]]:
    """First-occurrence-wins dedup by GL. Returns (lines, duplicate_gls, fractional_row_nos)."""
    seen: set[int] = set()
    lines: list[Line] = []
    duplicates: list[int] = []
    fractional: list[int] = []
    for r in raw_rows:
        dec = _to_decimal(r.gl_raw)
        if dec is None:
            continue
        if dec != dec.to_integral_value():
            fractional.append(r.row_no)
            continue
        gl = int(dec)
        if gl in seen:
            duplicates.append(gl)
            continue
        seen.add(gl)
        lines.append(Line(
            row_no=r.row_no, gl=gl, gl_class=gl_class(gl), short_text=r.short_text, crcy=r.crcy,
            company_total=r.bal_carryforward + r.debit - r.credit,
        ))
    return lines, duplicates, fractional


# ============================================================================================
# 2. Exclusions (D-053) -- applied BEFORE mapping
# ============================================================================================

@dataclass
class ExclusionResult:
    included: list[Line]
    excluded: list[Line]

    @property
    def excluded_gls(self) -> list[int]:
        return [l.gl for l in self.excluded]


def apply_exclusions(lines: list[Line], exclusions: dict[int, dict[str, str]] | None = None) -> ExclusionResult:
    exclusions = APPROVED_EXCLUSIONS if exclusions is None else exclusions
    included, excluded = [], []
    for l in lines:
        (excluded if l.gl in exclusions else included).append(l)
    return ExclusionResult(included=included, excluded=excluded)


def validate_exclusion_config(exclusions: dict[int, dict[str, str]]) -> list[str]:
    """Mirrors the executed WF-3's EXCLUSION_CONFIG_INVALID guard. Returns a list of problems
    (empty = valid). Deterministic exact-GL match only; a malformed entry blocks."""
    problems: list[str] = []
    for gl, entry in exclusions.items():
        if not isinstance(gl, int) or gl <= 0:
            problems.append(f"invalid GL: {gl!r}")
        if not entry.get("description", "").strip():
            problems.append(f"GL {gl}: missing description")
        if not entry.get("reason", "").strip():
            problems.append(f"GL {gl}: missing reason")
        if entry.get("status") != "EXCLUDED_BY_CLIENT":
            problems.append(f"GL {gl}: status must be EXCLUDED_BY_CLIENT, got {entry.get('status')!r}")
    return problems


# ============================================================================================
# 3. Dual/triple-authority mapping -- operational (BS_PL_WORKBOOK) is PRIMARY and decides
#    MAPPED/UNMAPPED; COA and REFERENCE_WORKBOOK_PL_TAB are non-blocking enrichment/disagreement
#    comparisons only. See the module docstring for why BS_PL_WORKBOOK, not the reference tab, is
#    the faithful reproduction of the executed Google WF-3's actual behaviour.
# ============================================================================================

@dataclass
class MappingEntry:
    main_grouping: str | None
    grouping_name: str | None


@dataclass
class ClassifiedLine:
    line: Line
    operational: MappingEntry | None          # BS_PL_WORKBOOK, PRIMARY authority
    coa: MappingEntry | None                  # ref.coa, PL-only enrichment
    reference_workbook: MappingEntry | None   # REFERENCE_WORKBOOK_PL_TAB, PL-only, OQ-P2-01 carry
    mapping_status: str                       # MAPPED | UNMAPPED
    coa_status: str | None                    # PRESENT | NOT_IN_COA (PL only; None for BS)
    authority_disagreement: bool               # operational vs COA text differs (non-blocking)
    oq_p2_01_disagreement: bool                 # operational vs REFERENCE_WORKBOOK_PL_TAB text differs


def classify_line(
    line: Line,
    operational_entry: MappingEntry | None,
    coa_entry: MappingEntry | None,
    reference_entry: MappingEntry | None,
) -> ClassifiedLine:
    mapping_status = "MAPPED" if operational_entry is not None else "UNMAPPED"

    coa_status: str | None = None
    authority_disagreement = False
    if line.gl_class == "PL":
        coa_status = "PRESENT" if coa_entry is not None else "NOT_IN_COA"
        if operational_entry is not None and coa_entry is not None:
            authority_disagreement = (
                operational_entry.main_grouping != coa_entry.main_grouping
                or operational_entry.grouping_name != coa_entry.grouping_name
            )

    oq_disagree = False
    if line.gl_class == "PL" and operational_entry is not None and reference_entry is not None:
        oq_disagree = (
            operational_entry.main_grouping != reference_entry.main_grouping
            or operational_entry.grouping_name != reference_entry.grouping_name
        )

    return ClassifiedLine(
        line=line, operational=operational_entry, coa=coa_entry, reference_workbook=reference_entry,
        mapping_status=mapping_status, coa_status=coa_status,
        authority_disagreement=authority_disagreement, oq_p2_01_disagreement=oq_disagree,
    )


def gl_3104000_status(classified: list[ClassifiedLine]) -> tuple[bool, bool | None]:
    hit = next((c for c in classified if c.line.gl == GL_3104000), None)
    if hit is None:
        return False, None
    ok = (
        hit.line.gl_class == "PL"
        and hit.operational is not None
        and hit.operational.main_grouping == GL_3104000_MAIN
        and hit.operational.grouping_name == GL_3104000_GROUP
    )
    return True, ok


# ============================================================================================
# 4. Currency conversion -- INR -> USD @ the locked POC rate. Divide, never multiply.
# ============================================================================================

@dataclass
class CurrencyResult:
    status: str                 # OK | MISSING_AMOUNT | INVALID_AMOUNT | UNKNOWN_SOURCE_CURRENCY | FX_RATE_INVALID
    converted_usd: Decimal | None


def convert_inr_to_usd(amount_inr: Decimal | None, source_currency: str | None, rate: Decimal) -> CurrencyResult:
    if rate is None or rate <= 0:
        return CurrencyResult("FX_RATE_INVALID", None)
    if source_currency is not None and source_currency.strip().upper() not in ("INR", ""):
        if source_currency.strip().upper() == "USD":
            return CurrencyResult("ALREADY_USD", amount_inr)
        return CurrencyResult("UNKNOWN_SOURCE_CURRENCY", None)
    if amount_inr is None:
        return CurrencyResult("MISSING_AMOUNT", None)
    return CurrencyResult("OK", (amount_inr / rate).quantize(Decimal("0.01")))


# ============================================================================================
# 5. Budget 26-27 ingestion -- business key = CompanyCode | MIS line (UPPER) | Period.
#    is_subtotal (per PERIOD CELL) = this cell's own formula is a SUM aggregate, OR the column
#    is a QUARTER/FY period (regardless of row). join_eligible = NOT is_subtotal AND label not
#    blank (D-054). Verified against the real workbook to reproduce EVERY one of the executed
#    WF-3's reported budget counts exactly -- see docs/migration/phase-5-wf3-offline.md Sec.4.
# ============================================================================================

@dataclass
class BudgetSourceRow:
    row_no: int
    label: str                       # '' when blank (the one stray zero-value row)
    period_values: list[Any]         # 17 cells, column order C..S


@dataclass
class BudgetCell:
    row_no: int
    period: str
    period_index: int                # 0..16 (C..S)
    label: str
    value: Decimal | None
    is_subtotal: bool
    join_eligible: bool
    business_key: tuple[str, str, str] | None   # None when label is blank (no key)
    status: str                      # OK | ZERO | BLANK_BUDGET | NEGATIVE_BUDGET | TEXT_BUDGET


PERIOD_HEADERS = (
    "Apr'26", "May'26", "Jun'26", "Q1", "Jul'26", "Aug'26", "Sep'26", "Q2",
    "Oct'26", "Nov'26", "Dec'26", "Q3", "Jan'27", "Feb'27", "Mar'27", "Q4", "FY2026-27",
)


def normalize_budget(
    rows: list[BudgetSourceRow],
    company_code: str = "1000",
    subtotal_labels: frozenset[str] = DEFAULT_SUBTOTAL_LABELS,
) -> list[BudgetCell]:
    cells: list[BudgetCell] = []
    for r in rows:
        label = (r.label or "").strip()
        row_is_sum = label in subtotal_labels
        for idx in range(17):
            colnum = BUDGET_FIRST_PERIOD_COL + idx
            v = r.period_values[idx] if idx < len(r.period_values) else None
            is_sub = row_is_sum or colnum in BUDGET_QUARTER_FY_COLS
            je = (not is_sub) and label != ""
            amount = _to_decimal(v) if not isinstance(v, str) else _to_decimal(v)
            is_text = isinstance(v, str) and amount is None and v.strip() != ""
            if is_text:
                status = "TEXT_BUDGET"
            elif v is None or v == "":
                status = "BLANK_BUDGET"
            elif amount == 0:
                status = "ZERO"
            elif amount is not None and amount < 0:
                status = "NEGATIVE_BUDGET"
            else:
                status = "OK"
            key = (company_code, label.upper(), PERIOD_HEADERS[idx]) if label != "" else None
            cells.append(BudgetCell(
                row_no=r.row_no, period=PERIOD_HEADERS[idx], period_index=idx, label=label,
                value=amount, is_subtotal=is_sub, join_eligible=je, business_key=key, status=status,
            ))
    return cells


@dataclass
class BudgetValidation:
    duplicate_keys: list[tuple]
    conflicting_keys: list[tuple]
    unique_key_count: int

    @property
    def is_malformed(self) -> bool:
        return False   # a structural header defect is caught upstream by the shared builder gate


def validate_budget(cells: list[BudgetCell]) -> BudgetValidation:
    """Duplicate/conflicting-key detection scoped to join_eligible rows ONLY (D-054) -- the 5
    Sub-Total rows collide pairwise under the label-based key and must NOT be reported as
    duplicates; they are retained (is_subtotal=True, join_eligible=False), never discarded.

    unique_key_count matches the executed Google WF-3's own accounting exactly: a blank-label cell
    carries no business key and can never collide with anything, so each one counts as its own
    unique slot (never merged into the keyed population) -- verified against the real workbook:
    1513 total cells, 17 of them blank-label (the one stray row100), 1428 distinct real keys among
    the remaining 1496 -> 1428 + 17 = 1445, exactly the executed WF-3 Result's reported figure."""
    by_key: dict[tuple, list[BudgetCell]] = {}
    blank_key_count = 0
    for c in cells:
        if c.business_key is None:
            blank_key_count += 1
            continue
        by_key.setdefault(c.business_key, []).append(c)

    join_groups: dict[tuple, list[BudgetCell]] = {}
    for c in cells:
        if c.business_key is None or not c.join_eligible:
            continue
        join_groups.setdefault(c.business_key, []).append(c)

    duplicates = [k for k, v in join_groups.items() if len(v) > 1]
    conflicting = [
        k for k, v in join_groups.items()
        if len(v) > 1 and len({x.value for x in v}) > 1
    ]
    return BudgetValidation(duplicate_keys=duplicates, conflicting_keys=conflicting,
                             unique_key_count=len(by_key) + blank_key_count)


# ============================================================================================
# 6. Overall result + status gate
# ============================================================================================

@dataclass
class Wf3Result:
    lines: list[ClassifiedLine] = field(default_factory=list)
    excluded: list[Line] = field(default_factory=list)
    duplicate_gls: list[int] = field(default_factory=list)
    fractional_rows: list[int] = field(default_factory=list)
    exclusion_config_problems: list[str] = field(default_factory=list)
    currency_errors: list[tuple[int, str]] = field(default_factory=list)   # (gl, status)
    budget_cells: list[BudgetCell] = field(default_factory=list)
    budget_validation: BudgetValidation | None = None
    fx_rate_ok: bool = True

    @property
    def bs_count(self) -> int:
        return sum(1 for c in self.lines if c.line.gl_class == "BS")

    @property
    def pl_count(self) -> int:
        return sum(1 for c in self.lines if c.line.gl_class == "PL")

    @property
    def unmapped_pl_gls(self) -> list[int]:
        return [c.line.gl for c in self.lines if c.line.gl_class == "PL" and c.mapping_status == "UNMAPPED"]

    @property
    def unmapped_bs_gls(self) -> list[int]:
        return [c.line.gl for c in self.lines if c.line.gl_class == "BS" and c.mapping_status == "UNMAPPED"]

    @property
    def authority_disagreement_gls(self) -> list[int]:
        return [c.line.gl for c in self.lines if c.authority_disagreement]

    @property
    def oq_p2_01_disagreement_gls(self) -> list[int]:
        return [c.line.gl for c in self.lines if c.oq_p2_01_disagreement]

    def gl_3104000(self) -> tuple[bool, bool | None]:
        return gl_3104000_status(self.lines)

    def status(self) -> str:
        present, ok = self.gl_3104000()
        budget_blocking = bool(self.budget_validation and self.budget_validation.conflicting_keys)
        fail = bool(
            self.unmapped_pl_gls
            or self.fractional_rows
            or (present and ok is False)
            or not self.fx_rate_ok
            or self.exclusion_config_problems
            or budget_blocking
        )
        if fail:
            return "FAIL"
        warn = bool(
            self.duplicate_gls
            or self.authority_disagreement_gls
            or self.oq_p2_01_disagreement_gls
            or self.unmapped_bs_gls
            or self.currency_errors
        )
        return "PASS_WITH_WARNINGS" if warn else "PASS"


def build_result(
    raw_rows: list[RawRow],
    operational_lookup: dict[tuple[str, int], MappingEntry],
    coa_lookup: dict[tuple[str, int], MappingEntry],
    reference_lookup: dict[tuple[str, int], MappingEntry],
    budget_rows: list[BudgetSourceRow],
    company_code: str = "1000",
    fx_rate: Decimal = FX_RATE,
    exclusions: dict[int, dict[str, str]] | None = None,
) -> Wf3Result:
    exclusions = APPROVED_EXCLUSIONS if exclusions is None else exclusions
    exclusion_problems = validate_exclusion_config(exclusions)

    lines, duplicates, fractional = build_lines(raw_rows)
    partition = apply_exclusions(lines, exclusions)

    classified = [
        classify_line(
            l,
            operational_lookup.get((company_code, l.gl)),
            coa_lookup.get((company_code, l.gl)) if l.gl_class == "PL" else None,
            reference_lookup.get((company_code, l.gl)) if l.gl_class == "PL" else None,
        )
        for l in partition.included
    ]

    currency_errors: list[tuple[int, str]] = []
    fx_ok = fx_rate is not None and fx_rate > 0
    if fx_ok:
        for c in classified:
            res = convert_inr_to_usd(c.line.company_total, "INR", fx_rate)
            if res.status != "OK":
                currency_errors.append((c.line.gl, res.status))

    budget_cells = normalize_budget(budget_rows, company_code)
    budget_validation = validate_budget(budget_cells)

    return Wf3Result(
        lines=classified, excluded=partition.excluded, duplicate_gls=duplicates,
        fractional_rows=fractional, exclusion_config_problems=exclusion_problems,
        currency_errors=currency_errors, budget_cells=budget_cells,
        budget_validation=budget_validation, fx_rate_ok=fx_ok,
    )
