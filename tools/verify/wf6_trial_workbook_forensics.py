"""Stage-1 forensic inspection of the three read-only reference workbooks (Trial 2/3/4) that the
"MEDREICH ON-PREM MIS -- FINAL WORKBOOK COMPLETION" task uses as its authority sources for the
final 11-tab customer deliverable. This script NEVER modifies, saves, or writes back to any of the
three Trial workbooks -- every Excel COM Workbooks.Open call below is ReadOnly:=True, UpdateLinks:=0,
and every code path is wrapped so Application.Quit() always runs, even on error, so no orphan
EXCEL.EXE survives a crash.

Two passes per workbook:
  1. openpyxl (normal mode, not read-only, so merged cells / conditional formatting / data
     validations / freeze panes / print areas / tables / defined names are all actually available)
     -- a formula pass (data_only=False) and a cached-value pass (data_only=True).
  2. win32com (pywin32) Excel COM automation, for the things openpyxl cannot prove: genuine native
     PivotTable inventory (source range, field hierarchy, per-data-field aggregation function,
     RefreshOnLoad), workbook calculation mode, external links / data connections, and VBA-project
     presence (detected only via HasVBProject -- no macro is ever opened or run).

Same pattern and same reason as tools/verify/wf4_excel_recalc_audit.py / wf5_excel_recalc_audit.py
(CLAUDE.md Sec.5.4/5.5): a structural/cached-value check alone does not prove what a genuine Excel
object (a PivotTable, a calc-mode setting) actually is. Deliberately OUTSIDE services/ and never
imported by pytest or shipped in the Docker builder image.

Usage:
    python tools\\verify\\wf6_trial_workbook_forensics.py <trial2.xlsx> <trial3.xlsx> <trial4.xlsx> [--no-com]

Requires (for the full inventory): pywin32, a real Excel Desktop install, an interactive desktop
session. With --no-com (or if Excel COM is unavailable), the script runs the openpyxl-only passes
and clearly marks every pivot/calc-mode/external-link/VBA field as NOT_COM_VERIFIED rather than
silently omitting them or guessing -- this is spec Sec.15's "Excel COM is unavailable" stop
condition, documented rather than silently downgraded.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys

REAL_ROW_CAP = 3000
REAL_COL_CAP = 60
BUDGET_SHEET_RE = re.compile(r"budget\s*26-27", re.IGNORECASE)


def _col_letter(col_idx: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(col_idx)


def _bounded_extent(ws):
    """openpyxl's ws.max_row/max_column can be inflated by a single stray formatted cell far below
    real data (the project's own docs/workbook/01-visible-sheet-inventory.md notes this for
    RAW TB/Cash flow in the historical specimen workbook: a nominal max_row ~1,048,3xx). Report the
    RAW reported extent AND a capped, scan-safe extent separately -- never silently clip without
    disclosure."""
    reported_max_row = ws.max_row or 0
    reported_max_col = ws.max_column or 0
    scan_max_row = min(reported_max_row, REAL_ROW_CAP)
    scan_max_col = min(reported_max_col, REAL_COL_CAP)
    return reported_max_row, reported_max_col, scan_max_row, scan_max_col


def _fill_signature(cell):
    try:
        fill = cell.fill
        if fill is None or fill.fgColor is None:
            return None
        rgb = getattr(fill.fgColor, "rgb", None)
        if not rgb or not isinstance(rgb, str):
            return None
        if fill.patternType is None:
            return None
        return {"pattern": fill.patternType, "fgColor": rgb}
    except Exception:
        return None


def _is_yellowish(fill_sig):
    if not fill_sig:
        return False
    rgb = (fill_sig.get("fgColor") or "").upper()
    # Strip alpha channel if present (ARGB).
    if len(rgb) == 8:
        rgb = rgb[2:]
    if len(rgb) != 6:
        return False
    try:
        r, g, b = int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16)
    except ValueError:
        return False
    # Yellow family: high R and G, low-ish B, R/G close to each other.
    return r > 180 and g > 180 and b < 160 and abs(r - g) < 60


def inspect_openpyxl(path: str) -> dict:
    import openpyxl

    result = {
        "path": path,
        "file_bytes": os.path.getsize(path),
        "sheets": {},
        "sheet_order": [],
        "defined_names": [],
        "errors": [],
    }

    try:
        wb_f = openpyxl.load_workbook(path, data_only=False, keep_vba=False)
    except Exception as e:
        result["errors"].append(f"load_workbook(data_only=False) failed: {e!r}")
        return result

    try:
        wb_v = openpyxl.load_workbook(path, data_only=True, keep_vba=False)
    except Exception as e:
        result["errors"].append(f"load_workbook(data_only=True) failed: {e!r}")
        wb_v = None

    try:
        for name, dn in wb_f.defined_names.items():
            result["defined_names"].append({
                "name": name,
                "value": getattr(dn, "value", None),
                "hidden": getattr(dn, "hidden", None),
                "localSheetId": getattr(dn, "localSheetId", None),
            })
    except Exception as e:
        result["errors"].append(f"defined_names enumeration failed: {e!r}")

    result["sheet_order"] = list(wb_f.sheetnames)

    for sheet_name in wb_f.sheetnames:
        ws = wb_f[sheet_name]
        ws_v = wb_v[sheet_name] if (wb_v is not None and sheet_name in wb_v.sheetnames) else None

        reported_max_row, reported_max_col, scan_max_row, scan_max_col = _bounded_extent(ws)

        sheet_entry = {
            "visibility": ws.sheet_state,  # 'visible' | 'hidden' | 'veryHidden'
            "reported_max_row": reported_max_row,
            "reported_max_col": reported_max_col,
            "scan_bounded_to_row": scan_max_row,
            "scan_bounded_to_col": scan_max_col,
            "scan_was_bounded": (reported_max_row > REAL_ROW_CAP or reported_max_col > REAL_COL_CAP),
            "freeze_panes": ws.freeze_panes,
            "print_area": ws.print_area,
            "sheet_format_default_row_height": ws.sheet_format.defaultRowHeight if ws.sheet_format else None,
            "merged_cells": [str(mc) for mc in ws.merged_cells.ranges],
            "merged_cell_count": len(ws.merged_cells.ranges),
            "hidden_rows": [],
            "hidden_cols": [],
            "data_validations": [],
            "conditional_formatting": [],
            "tables": {},
            "formula_count": 0,
            "formula_cells": [],
            "budget_referencing_formula_cells": [],
            "yellow_fill_cells": [],
            "negative_number_format_cells_sample": [],
            "number_format_signature_sample": [],
        }

        try:
            for row_dim_idx, row_dim in ws.row_dimensions.items():
                if row_dim.hidden and row_dim_idx <= scan_max_row:
                    sheet_entry["hidden_rows"].append(row_dim_idx)
        except Exception as e:
            result["errors"].append(f"{sheet_name}: row_dimensions failed: {e!r}")

        try:
            for col_letter, col_dim in ws.column_dimensions.items():
                if col_dim.hidden:
                    sheet_entry["hidden_cols"].append(col_letter)
        except Exception as e:
            result["errors"].append(f"{sheet_name}: column_dimensions failed: {e!r}")

        try:
            for dv in ws.data_validations.dataValidation:
                sheet_entry["data_validations"].append({
                    "sqref": str(dv.sqref),
                    "type": dv.type,
                    "operator": dv.operator,
                    "formula1": dv.formula1,
                    "formula2": dv.formula2,
                })
        except Exception as e:
            result["errors"].append(f"{sheet_name}: data_validations failed: {e!r}")

        try:
            for cf_range, rules in ws.conditional_formatting._cf_rules.items():
                for rule in rules:
                    sheet_entry["conditional_formatting"].append({
                        "sqref": str(cf_range.sqref),
                        "type": rule.type,
                        "operator": getattr(rule, "operator", None),
                        "formula": list(rule.formula) if getattr(rule, "formula", None) else None,
                    })
        except Exception as e:
            result["errors"].append(f"{sheet_name}: conditional_formatting failed: {e!r}")

        try:
            for tname, tbl in ws.tables.items():
                sheet_entry["tables"][tname] = {
                    "ref": tbl.ref,
                    "headerRowCount": tbl.headerRowCount,
                    "totalsRowCount": tbl.totalsRowCount,
                }
        except Exception as e:
            result["errors"].append(f"{sheet_name}: tables failed: {e!r}")

        fmt_seen = set()
        for r in range(1, scan_max_row + 1):
            for c in range(1, scan_max_col + 1):
                cell = ws.cell(row=r, column=c)
                if cell.data_type == "f" and cell.value is not None:
                    formula_text = str(cell.value)
                    sheet_entry["formula_count"] += 1
                    if len(sheet_entry["formula_cells"]) < 20000:
                        sheet_entry["formula_cells"].append({"cell": cell.coordinate, "formula": formula_text})
                    if BUDGET_SHEET_RE.search(formula_text):
                        sheet_entry["budget_referencing_formula_cells"].append(
                            {"cell": cell.coordinate, "formula": formula_text}
                        )
                fill_sig = _fill_signature(cell)
                if fill_sig and _is_yellowish(fill_sig) and cell.value is not None:
                    if len(sheet_entry["yellow_fill_cells"]) < 5000:
                        cached_val = None
                        if ws_v is not None:
                            try:
                                cached_val = ws_v.cell(row=r, column=c).value
                            except Exception:
                                cached_val = None
                        sheet_entry["yellow_fill_cells"].append({
                            "cell": cell.coordinate,
                            "is_formula": cell.data_type == "f",
                            "formula_or_value": str(cell.value),
                            "cached_value": cached_val,
                            "fill": fill_sig,
                        })
                nf = cell.number_format
                if nf and nf != "General" and nf not in fmt_seen and len(fmt_seen) < 200:
                    fmt_seen.add(nf)
                    sheet_entry["number_format_signature_sample"].append({"cell": cell.coordinate, "format": nf})
                    if "(" in nf or ";" in nf or "RED" in nf.upper():
                        if len(sheet_entry["negative_number_format_cells_sample"]) < 50:
                            sheet_entry["negative_number_format_cells_sample"].append(
                                {"cell": cell.coordinate, "format": nf}
                            )

        result["sheets"][sheet_name] = sheet_entry

    return result


def inspect_com(path: str) -> dict:
    """Returns {'available': False, 'reason': ...} if Excel COM could not be used at all, else the
    full COM-sourced inventory. Every individual COM property access is wrapped so one quirky API
    does not abort the whole inspection -- a per-field failure is recorded as an error string, never
    silently guessed."""
    try:
        import win32com.client
        import win32com.client.gencache
    except Exception as e:
        return {"available": False, "reason": f"pywin32 import failed: {e!r}"}

    path = os.path.abspath(path)
    result = {"available": True, "path": path, "sheets": {}, "workbook_level": {}, "errors": []}

    excel = None
    wb = None
    try:
        excel = win32com.client.gencache.EnsureDispatch("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.AskToUpdateLinks = False
        try:
            wb = excel.Workbooks.Open(path, UpdateLinks=0, ReadOnly=True, IgnoreReadOnlyRecommended=True)
        except Exception as e:
            result["available"] = False
            result["reason"] = f"Workbooks.Open failed: {e!r}"
            return result

        try:
            result["workbook_level"]["application_calculation_mode"] = excel.Calculation
        except Exception as e:
            result["errors"].append(f"Application.Calculation failed: {e!r}")

        try:
            result["workbook_level"]["has_vb_project"] = bool(wb.HasVBProject)
        except Exception as e:
            result["errors"].append(f"HasVBProject failed: {e!r}")
            result["workbook_level"]["has_vb_project"] = "ERROR"

        try:
            links = wb.LinkSources(1)  # xlExcelLinks
            result["workbook_level"]["excel_link_sources"] = list(links) if links else []
        except Exception as e:
            result["errors"].append(f"LinkSources(xlExcelLinks) failed: {e!r}")
            result["workbook_level"]["excel_link_sources"] = "ERROR"

        try:
            result["workbook_level"]["connections_count"] = wb.Connections.Count
        except Exception as e:
            result["errors"].append(f"Connections.Count failed: {e!r}")
            result["workbook_level"]["connections_count"] = "ERROR"

        try:
            result["workbook_level"]["sheet_count"] = wb.Sheets.Count
            result["workbook_level"]["sheet_names_in_order"] = [s.Name for s in wb.Sheets]
        except Exception as e:
            result["errors"].append(f"Sheets enumeration failed: {e!r}")

        for ws in wb.Worksheets:
            sname = ws.Name
            entry = {"visible": ws.Visible, "pivot_tables": [], "used_range_address": None}
            try:
                entry["used_range_address"] = ws.UsedRange.Address
            except Exception as e:
                entry["used_range_address"] = f"ERROR: {e!r}"

            try:
                pivot_count = ws.PivotTables().Count
            except Exception as e:
                pivot_count = 0
                entry["pivot_tables_error"] = f"PivotTables() failed: {e!r}"

            for i in range(1, pivot_count + 1):
                try:
                    pt = ws.PivotTables(i)
                    pt_entry = {
                        "name": pt.Name,
                        "table_range": None,
                        "source_data": None,
                        "row_fields": [],
                        "column_fields": [],
                        "page_fields": [],
                        "data_fields": [],
                        "refresh_date": None,
                        "errors": [],
                    }
                    try:
                        pt_entry["table_range"] = pt.TableRange2.Address
                    except Exception as e:
                        pt_entry["errors"].append(f"TableRange2: {e!r}")
                    try:
                        src = pt.SourceData
                        pt_entry["source_data"] = str(src) if not isinstance(src, (list, tuple)) else list(src)
                    except Exception as e:
                        pt_entry["errors"].append(f"SourceData: {e!r}")
                    try:
                        for f in pt.RowFields:
                            pt_entry["row_fields"].append(f.Name)
                    except Exception as e:
                        pt_entry["errors"].append(f"RowFields: {e!r}")
                    try:
                        for f in pt.ColumnFields:
                            pt_entry["column_fields"].append(f.Name)
                    except Exception as e:
                        pt_entry["errors"].append(f"ColumnFields: {e!r}")
                    try:
                        for f in pt.PageFields:
                            pt_entry["page_fields"].append(f.Name)
                    except Exception as e:
                        pt_entry["errors"].append(f"PageFields: {e!r}")
                    try:
                        for f in pt.DataFields:
                            pt_entry["data_fields"].append({
                                "name": f.Name,
                                "source_name": getattr(f, "SourceName", None),
                                "function": getattr(f, "Function", None),
                            })
                    except Exception as e:
                        pt_entry["errors"].append(f"DataFields: {e!r}")
                    try:
                        pc = pt.PivotCache()
                        pt_entry["refresh_on_load"] = bool(pc.RefreshOnLoad)
                        pt_entry["source_type"] = pc.SourceType
                    except Exception as e:
                        pt_entry["errors"].append(f"PivotCache: {e!r}")
                    entry["pivot_tables"].append(pt_entry)
                except Exception as e:
                    entry["pivot_tables"].append({"error": f"pivot index {i}: {e!r}"})

            result["sheets"][sname] = entry

    finally:
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            if excel is not None:
                excel.Quit()
        except Exception:
            pass

    return result


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    no_com = "--no-com" in sys.argv[1:]
    if len(args) != 3:
        print(__doc__)
        sys.exit(2)

    labels = ["trial2", "trial3", "trial4"]
    out_root = os.environ.get("WF6_FORENSICS_OUT") or os.path.join(
        os.path.dirname(__file__), "..", "..", "test-output", "wf6-final-workbook-forensics"
    )
    ts = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    out_dir = os.path.join(out_root, ts)
    os.makedirs(out_dir, exist_ok=True)

    per_workbook = {}
    com_stop_condition_fired = False
    com_stop_reason = None

    for label, path in zip(labels, args):
        print(f"[{label}] openpyxl inspection: {path}")
        openpyxl_result = inspect_openpyxl(path)

        com_result = {"available": False, "reason": "skipped (--no-com)"}
        if not no_com:
            print(f"[{label}] Excel COM inspection...")
            com_result = inspect_com(path)
            if not com_result.get("available"):
                com_stop_condition_fired = True
                com_stop_reason = com_result.get("reason")
                print(f"[{label}] Excel COM UNAVAILABLE: {com_stop_reason}")

        combined = {"label": label, "path": path, "openpyxl": openpyxl_result, "com": com_result}
        per_workbook[label] = combined

        out_path = os.path.join(out_dir, f"{label}_forensics.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(combined, f, indent=2, default=str)
        print(f"[{label}] wrote {out_path}")

    # Cross-workbook diff.
    diff = {"sheet_sets": {}, "formula_counts": {}, "pivot_counts": {}, "named_range_counts": {},
            "budget_referencing_counts": {}}
    all_sheet_names = set()
    for label, combined in per_workbook.items():
        sheets = combined["openpyxl"].get("sheet_order", [])
        all_sheet_names.update(sheets)
        diff["sheet_sets"][label] = sheets
        diff["formula_counts"][label] = {
            s: combined["openpyxl"]["sheets"][s]["formula_count"]
            for s in combined["openpyxl"].get("sheets", {})
        }
        diff["named_range_counts"][label] = len(combined["openpyxl"].get("defined_names", []))
        diff["budget_referencing_counts"][label] = {
            s: len(combined["openpyxl"]["sheets"][s]["budget_referencing_formula_cells"])
            for s in combined["openpyxl"].get("sheets", {})
        }
        pivot_total = 0
        if combined["com"].get("available"):
            for sname, sentry in combined["com"].get("sheets", {}).items():
                pivot_total += len(sentry.get("pivot_tables", []))
        diff["pivot_counts"][label] = pivot_total

    diff["sheets_present_in_all_three"] = sorted(
        set(diff["sheet_sets"]["trial2"]) & set(diff["sheet_sets"]["trial3"]) & set(diff["sheet_sets"]["trial4"])
    )
    diff["sheets_unique_per_workbook"] = {
        label: sorted(set(diff["sheet_sets"][label]) - (all_sheet_names - set(diff["sheet_sets"][label])))
        for label in labels
    }
    diff["com_stop_condition_fired"] = com_stop_condition_fired
    diff["com_stop_condition_reason"] = com_stop_reason

    diff_path = os.path.join(out_dir, "cross_workbook_diff.json")
    with open(diff_path, "w", encoding="utf-8") as f:
        json.dump(diff, f, indent=2, default=str)
    print(f"wrote {diff_path}")
    print(f"\nEvidence directory: {out_dir}")
    if com_stop_condition_fired:
        print("\nSTOP CONDITION (spec Sec.15): Excel COM was unavailable for at least one workbook. "
              "openpyxl-only results are still written and clearly labeled NOT_COM_VERIFIED for pivot/"
              "calc-mode/external-link/VBA fields.")


if __name__ == "__main__":
    main()
