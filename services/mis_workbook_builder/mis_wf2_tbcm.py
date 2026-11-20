"""WF-2 (TB Current month) business logic for the On-Prem MIS -- OFFLINE ORACLE ONLY.

NOT a builder HTTP phase. Unlike mis_wf0_raw_tb.py / mis_wf1_inputs.py, this module is never
registered in mis_app.py and has no route. WF-2 reuses the existing, stateless
`POST /v1/phases/mis_wf1_inputs/validate` route to parse the RAW TB workbook (the same RAW_TB
structural contract WF-1 already validates); it needs no workbook parsing of its own, so no new
permanent builder service is created for it.

This module exists so the business rules below can be specified and unit-tested BEFORE the SQL
procedures are written (sql/repeatable/R__12_mis_wf2_procs.sql), per the project's OFFLINE FIRST
rule. SQL is the actual runtime engine; this is the oracle the SQL is checked against.

AUTHORITY
    The source of truth is the EXECUTED Google WF-2 ("WF-2-TBCM (Final Medreich MIS Phase 2)",
    tested + LOCKED 2026-08-31 -- see `MIS Google/docs/n8n/02-wf2-design.md` AS-BUILT section) for
    the shape of the work: per-GL nature, COA-style classification (Main grouping / Grouping),
    mapping status, the INR-100 per-GL reconciliation, and the PASS/WARN/FAIL status contract.

    WF-2 ON-PREM DIFFERS FROM GOOGLE WF-2 IN ONE DELIBERATE, DOCUMENTED WAY: OQ-P2-01 (which source
    is the PL classification authority -- the reference workbook's 'PL ' tab, or the BS_PL
    workbook / COA) is UNRESOLVED (docs/migration/phase-2-reference-foundation.md Sec.5). The
    executed Google WF-2 used COA (= the BS_PL-workbook family) exclusively, because the 80-GL
    conflict with the reference 'PL ' tab was not yet discovered when it was tested. Carrying that
    single-authority choice forward here would silently pick a side of an open business question.
    Instead, BOTH authorities are carried side by side per GL (mirroring how Phase 2 already
    carries both in ref.pl_bs_mapping) and a GL is MAPPED if EITHER authority has it; the two
    authorities' text is compared and a disagreement is a non-blocking, logged WARN -- never a
    silent pick. See docs/migration/phase-4-wf2-offline.md Sec.2 for the full decision writeup.
    This dual-carry is reuse of an existing, already-accepted pattern (ref.pl_bs_mapping,
    WF-3's own documented "authority_disagreement: logged, NON-blocking" rule in
    `MIS Google/docs/n8n/03-wf3-design.md`), not an invented one.

WHAT WF-2 DOES (RAW_TB_DRIVEN universe, matching the executed workflow)
    1. independently re-derive one row per DISTINCT GL from the same RAW TB cells WF-1 validates
       (first occurrence wins; every later occurrence of the same GL is a non-blocking duplicate)
    2. nature/gl_class: the same executed rule as WF-1 (gl < 2999999 -> BS, else PL)
    3. per-GL reconciliation: company_total = balance_carryforward + debit - credit;
       unit_total = SUM(the 15 profit-centre columns); variance = unit_total - company_total for PL
       rows (0 for BS rows, matching the workbook's own IF($B="BS",0,...) formula); judged against
       the central INR 100 tolerance (mis.fn_within_tolerance in SQL; TOLERANCE_INR here)
    4. classification: BOTH pl_bs_mapping authorities looked up by GL; mapping_status + an explicit
       authority-agreement flag; never a silent merge
    5. GL 3104000: explicit acceptance check (Sales / Other Operational Income Toll), confirmed by
       AT LEAST ONE authority (never requiring the still-disputed pair to agree to pass this one
       named, uncontested GL)
    6. overall status: FAIL on any unmapped PL GL, any reconciliation breach, any fractional GL, or
       GL 3104000 present-but-wrong; WARN on duplicate GLs or an authority disagreement with no FAIL
       condition; else PASS

WHAT WF-2 DOES NOT DO (unchanged from the executed Google WF-2's stated scope)
    `Current month PL` function split, `Mapping` pivots, `PL`/`BS`/`PL INR`/`PL USD`, FX, budget
    variance, plant-wise anything, HO manpower allocation, LLM classification. No LLM arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

BS_BELOW = 2_999_999          # strict: gl < BS_BELOW -> BS, else PL (same executed rule as WF-1)
TOLERANCE_INR = Decimal("100")
GL_3104000 = 3104000
GL_3104000_MAIN = "Sales"
GL_3104000_GROUP = "Other Operational Income Toll"

HEADER_ROW = 5
FIRST_DATA_ROW = 6
UNIT_FIRST_COL = 14            # N
UNIT_LAST_COL = 28             # AB
GL_COL = 4                     # D
SHORT_TEXT_COL = 5             # E
CRCY_COL = 6                   # F
BAL_CARRYFORWARD_COL = 7       # G
DEBIT_COL = 8                  # H
CREDIT_COL = 9                 # I


def gl_class(gl: int) -> str:
    """The executed rule: gl < 2999999 -> BS, else PL (GL 2999999 itself is PL)."""
    return "BS" if gl < BS_BELOW else "PL"


def _to_decimal(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


@dataclass
class RawRow:
    row_no: int
    gl_raw: str                 # the original cell text, so a fractional/text value is preserved
    short_text: str | None
    crcy: str | None
    bal_carryforward: Decimal
    debit: Decimal
    credit: Decimal
    units: dict[int, Decimal]    # 1-based position (1..15) -> amount


@dataclass
class Line:
    row_no: int
    gl: int
    gl_class: str
    short_text: str | None
    crcy: str | None
    company_total: Decimal
    unit_sum: Decimal
    variance: Decimal
    within_tolerance: bool


@dataclass
class MappingEntry:
    main_grouping: str | None
    grouping_name: str | None


@dataclass
class ClassifiedLine:
    line: Line
    ref_mapping: MappingEntry | None      # REFERENCE_WORKBOOK_PL_TAB, PL side, this GL
    bspl_mapping: MappingEntry | None     # BS_PL_WORKBOOK, PL side, this GL
    mapping_status: str                   # MAPPED | REVIEW_UNMAPPED_PL_GL | BS_NOT_IN_COA
    authority_agree: bool | None          # None when fewer than 2 authorities present


@dataclass
class Wf2Result:
    lines: list[ClassifiedLine] = field(default_factory=list)
    duplicate_gls: list[int] = field(default_factory=list)       # one entry per EXTRA occurrence
    fractional_gls: list[int] = field(default_factory=list)       # GL numbers with a fractional part
    blank_gl_rows: list[int] = field(default_factory=list)        # row numbers skipped (blank GL)

    @property
    def bs_count(self) -> int:
        return sum(1 for c in self.lines if c.line.gl_class == "BS")

    @property
    def pl_count(self) -> int:
        return sum(1 for c in self.lines if c.line.gl_class == "PL")

    @property
    def unmapped_pl_gls(self) -> list[int]:
        return [c.line.gl for c in self.lines if c.mapping_status == "REVIEW_UNMAPPED_PL_GL"]

    @property
    def recon_breaches(self) -> list[int]:
        return [c.line.gl for c in self.lines if not c.line.within_tolerance]

    @property
    def authority_disagreements(self) -> list[int]:
        return [c.line.gl for c in self.lines if c.authority_agree is False]

    def gl_3104000_status(self) -> tuple[bool, bool | None]:
        """(present, ok). ok is None when the GL is absent this period (informational, not FAIL)."""
        hit = next((c for c in self.lines if c.line.gl == GL_3104000), None)
        if hit is None:
            return False, None
        agrees = []
        for m in (hit.ref_mapping, hit.bspl_mapping):
            if m is not None:
                agrees.append(m.main_grouping == GL_3104000_MAIN and m.grouping_name == GL_3104000_GROUP)
        ok = hit.line.gl_class == "PL" and any(agrees)
        return True, ok

    def status(self) -> str:
        present, ok = self.gl_3104000_status()
        fail = bool(
            self.unmapped_pl_gls or self.recon_breaches or self.fractional_gls
            or (present and ok is False)
        )
        if fail:
            return "FAIL"
        warn = bool(self.duplicate_gls or self.authority_disagreements)
        return "WARN" if warn else "PASS"


def parse_raw_rows(matrix: list[list[Any]], first_data_row: int = FIRST_DATA_ROW) -> list[RawRow]:
    """Extract candidate rows from the RAW_TB matrix (1-indexed, row-major, as returned by the
    shared builder's `cells` array once reassembled, or directly from an openpyxl read). A row with
    a blank GL cell is skipped entirely (WF-1's own structural gate already fails the run on a blank
    GL on a non-empty data row, so WF-2 never has to reach one in the live gated path; this function
    tolerates it anyway for direct, WF-1-independent unit testing)."""
    rows: list[RawRow] = []
    for row_no in range(first_data_row, len(matrix) + 1):
        raw = matrix[row_no - 1] if row_no - 1 < len(matrix) else []

        def cell(col: int) -> Any:
            return raw[col - 1] if col - 1 < len(raw) else None

        gl_cell = cell(GL_COL)
        if gl_cell is None or str(gl_cell).strip() == "":
            continue
        units = {}
        for i in range(UNIT_FIRST_COL, UNIT_LAST_COL + 1):
            v = _to_decimal(cell(i))
            if v is not None:
                units[i - UNIT_FIRST_COL + 1] = v
        rows.append(RawRow(
            row_no=row_no,
            gl_raw=str(gl_cell).strip(),
            short_text=(str(cell(SHORT_TEXT_COL)).strip() if cell(SHORT_TEXT_COL) is not None else None),
            crcy=(str(cell(CRCY_COL)).strip() if cell(CRCY_COL) is not None else None),
            bal_carryforward=_to_decimal(cell(BAL_CARRYFORWARD_COL)) or Decimal(0),
            debit=_to_decimal(cell(DEBIT_COL)) or Decimal(0),
            credit=_to_decimal(cell(CREDIT_COL)) or Decimal(0),
            units=units,
        ))
    return rows


def build_lines(raw_rows: list[RawRow]) -> tuple[list[Line], list[int], list[int]]:
    """First-occurrence-wins dedup by GL. Returns (lines, duplicate_gls, fractional_gls).

    A fractional GL (e.g. 3101100.5) is flagged and EXCLUDED from the typed lines -- it cannot be
    cast to a GL number without silently discarding information, and the executed Google WF-2
    treats it as a hard FAIL anomaly (table 9, row AD), not a value to truncate and proceed with."""
    seen: set[int] = set()
    lines: list[Line] = []
    duplicates: list[int] = []
    fractional: list[int] = []
    for r in raw_rows:
        dec = _to_decimal(r.gl_raw)
        if dec is None:
            continue                                             # non-numeric GL: WF-1's gate already fails the run
        if dec != dec.to_integral_value():
            fractional.append(r.row_no)
            continue
        gl = int(dec)
        if gl in seen:
            duplicates.append(gl)
            continue
        seen.add(gl)
        company_total = r.bal_carryforward + r.debit - r.credit
        unit_sum = sum(r.units.values(), Decimal(0))
        cls = gl_class(gl)
        variance = Decimal(0) if cls == "BS" else (unit_sum - company_total)
        lines.append(Line(
            row_no=r.row_no, gl=gl, gl_class=cls, short_text=r.short_text, crcy=r.crcy,
            company_total=company_total, unit_sum=unit_sum, variance=variance,
            within_tolerance=abs(variance) <= TOLERANCE_INR,
        ))
    return lines, duplicates, fractional


def classify_line(line: Line, ref_entry: MappingEntry | None, bspl_entry: MappingEntry | None) -> ClassifiedLine:
    """Dual-authority classification. A GL is MAPPED if EITHER authority has a PL-side row for it
    (Phase 2's ref.pl_bs_mapping, side='PL'); BS rows are always BS_NOT_IN_COA (the PL-only COA
    family was never consulted for BS rows by the executed Google WF-2 either). Disagreement
    between two PRESENT authorities is recorded, never resolved -- the same posture Phase 2 already
    took for ref.pl_bs_mapping and WF-3's own documented 'authority_disagreement: non-blocking'."""
    if line.gl_class == "BS":
        return ClassifiedLine(line, ref_entry, bspl_entry, "BS_NOT_IN_COA", None)
    if ref_entry is None and bspl_entry is None:
        return ClassifiedLine(line, None, None, "REVIEW_UNMAPPED_PL_GL", None)
    agree: bool | None = None
    if ref_entry is not None and bspl_entry is not None:
        agree = (ref_entry.main_grouping == bspl_entry.main_grouping
                 and ref_entry.grouping_name == bspl_entry.grouping_name)
    return ClassifiedLine(line, ref_entry, bspl_entry, "MAPPED", agree)


def build_and_classify(
    raw_rows: list[RawRow],
    ref_lookup: dict[int, MappingEntry],
    bspl_lookup: dict[int, MappingEntry],
) -> Wf2Result:
    lines, duplicates, fractional = build_lines(raw_rows)
    classified = [
        classify_line(l, ref_lookup.get(l.gl), bspl_lookup.get(l.gl))
        for l in lines
    ]
    return Wf2Result(lines=classified, duplicate_gls=duplicates, fractional_gls=fractional)
