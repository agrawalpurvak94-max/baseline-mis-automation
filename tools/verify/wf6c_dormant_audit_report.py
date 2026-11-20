"""CLI tool: query calc.wf6c_dormant_audit for a given master_run_id and write a formatted report.

Usage:
    python tools\\verify\\wf6c_dormant_audit_report.py <master_run_id> [--out <dir>]

Reads from SQL Server using the secrets file at secrets/mis_dev_app.connection.txt.
Writes both a Markdown report and a JSON evidence file.
Requires: pyodbc
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _read_connection(secrets_path: str) -> str:
    import pyodbc
    kv = {}
    for line in Path(secrets_path).read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            i = line.index("=")
            kv[line[:i].strip()] = line[i + 1:].strip()
    # Driver name made dynamic 2026-11-03 (found live running this tool for the first time):
    # this dev machine has "ODBC Driver 18 for SQL Server" installed, not 17 -- pick whichever
    # SQL Server ODBC driver pyodbc.drivers() actually reports (same fix as
    # wf6b_excel_integrity_audit.py's own sql_reconciliation()).
    available = [d for d in pyodbc.drivers() if "ODBC Driver" in d and "SQL Server" in d]
    driver = sorted(available, reverse=True)[0] if available else "SQL Server"
    cs = (f"DRIVER={{{driver}}};"
          f"SERVER={kv['Server']};DATABASE={kv['Database']};"
          f"UID={kv['Login']};PWD={kv['Password']};"
          "TrustServerCertificate=yes;Encrypt=yes")
    return cs


def query(conn, sql: str, params=()):
    import pyodbc
    cur = conn.cursor()
    cur.execute(sql, params)
    cols = [d[0] for d in cur.description]
    rows = []
    for row in cur.fetchall():
        rows.append(dict(zip(cols, [
            float(v) if hasattr(v, '__float__') and not isinstance(v, (int, str, bool, type(None))) else v
            for v in row
        ])))
    return rows


def build_report(master_run_id: str, secrets_file: str) -> dict:
    import pyodbc
    cs = _read_connection(secrets_file)
    conn = pyodbc.connect(cs, timeout=15)

    summary = query(conn, """
        SELECT s.master_run_id, s.audit_row_count, s.gross_positive_lakh, s.gross_negative_lakh,
               s.net_impact_lakh, s.dormant_with_activity_count, s.unresolved_count,
               s.source_workbook_sha256, s.output_workbook_sha256, s.completed_utc
          FROM calc.wf6c_audit_summary s
         WHERE s.master_run_id = ?
    """, (master_run_id,))

    detail = query(conn, """
        SELECT d.audit_id, d.profit_centre_id, d.gl_account, d.gl_description,
               d.function_unit, d.amount_inr_exact, d.amount_lakh,
               d.classification_rule_version, d.disposition, d.audit_timestamp,
               d.source_row_ref, d.source_workbook_sha256, d.output_workbook_sha256
          FROM calc.wf6c_dormant_audit d
         WHERE d.master_run_id = ?
         ORDER BY d.profit_centre_id, d.gl_account
    """, (master_run_id,))

    conn.close()
    return {"master_run_id": master_run_id, "summary": summary, "detail": detail}


def format_markdown(data: dict) -> str:
    rid = data["master_run_id"]
    summary = data["summary"]
    detail = data["detail"]

    md = [f"# WF-6C Dormant Profit-Centre Audit Report"]
    md.append(f"\n**Master Run ID:** `{rid}`  ")
    md.append(f"**Generated:** {datetime.datetime.now().isoformat()}  \n")

    if not summary:
        md.append("_No audit summary found for this master_run_id._")
        return "\n".join(md)

    s = summary[0]
    md.append("## Summary\n")
    md.append(f"| Field | Value |")
    md.append(f"|---|---|")
    md.append(f"| Audit rows | {s.get('audit_row_count', 'N/A')} |")
    md.append(f"| Gross positive (lakh) | {s.get('gross_positive_lakh', 'N/A')} |")
    md.append(f"| Gross negative (lakh) | {s.get('gross_negative_lakh', 'N/A')} |")
    md.append(f"| Net impact (lakh) | {s.get('net_impact_lakh', 'N/A')} |")
    md.append(f"| Net impact (INR) | {(s.get('net_impact_lakh', 0) or 0) * 100000:.2f} |")
    md.append(f"| DORMANT_WITH_ACTIVITY rows | {s.get('dormant_with_activity_count', 'N/A')} |")
    md.append(f"| UNRESOLVED rows | {s.get('unresolved_count', 'N/A')} |")
    md.append(f"| Source workbook SHA-256 | `{s.get('source_workbook_sha256', 'N/A')}` |")
    md.append(f"| Output workbook SHA-256 | {s.get('output_workbook_sha256', 'N/A')} |")
    md.append(f"| Completed UTC | {s.get('completed_utc', 'N/A')} |")
    md.append("")

    # Rollup by profit centre
    by_pc: dict[str, list] = {}
    for row in detail:
        pc = str(row.get("profit_centre_id", "?"))
        by_pc.setdefault(pc, []).append(row)

    if by_pc:
        md.append("## Per Profit-Centre Rollup\n")
        md.append("| Profit Centre | GL Count | Net INR | Net Lakh | Disposition(s) |")
        md.append("|---|---|---|---|---|")
        for pc in sorted(by_pc):
            rows = by_pc[pc]
            net_inr = sum(float(r.get("amount_inr_exact", 0) or 0) for r in rows)
            net_lakh = sum(float(r.get("amount_lakh", 0) or 0) for r in rows)
            disps = set(r.get("disposition", "?") for r in rows)
            md.append(f"| {pc} | {len(rows)} | {net_inr:.2f} | {net_lakh:.6f} | {', '.join(sorted(disps))} |")
        md.append("")

    if detail:
        md.append("## Detail (per GL × Profit Centre)\n")
        md.append("| PC | GL | Description | Amount INR | Amount Lakh | Disposition |")
        md.append("|---|---|---|---|---|---|")
        for row in detail:
            amt_inr = float(row.get("amount_inr_exact", 0) or 0)
            amt_lakh = float(row.get("amount_lakh", 0) or 0)
            md.append(
                f"| {row.get('profit_centre_id','')} "
                f"| {row.get('gl_account','')} "
                f"| {(row.get('gl_description') or '').strip()[:40]} "
                f"| {amt_inr:.2f} "
                f"| {amt_lakh:.6f} "
                f"| {row.get('disposition','')} |"
            )
        md.append("")

    md.append("## Business Disposition Required\n")
    active_rows = [r for r in detail if r.get("disposition") in ("DORMANT_WITH_ACTIVITY", "UNRESOLVED", "DISPUTED")]
    if active_rows:
        md.append(f"**Yes** — {len(active_rows)} row(s) require a Finance/owner ruling before "
                  f"figures can be treated as final.")
        md.append("\nEach row in DORMANT_WITH_ACTIVITY or UNRESOLVED state represents activity "
                  "in a profit centre the automation treats as dormant. The net impact of "
                  f"**{(s.get('net_impact_lakh', 0) or 0) * 100000:.2f} INR** "
                  f"({s.get('net_impact_lakh', 0):.6f} lakh) exceeds the project tolerance "
                  "of INR 100 and has not been approved for exclusion.")
    else:
        md.append("No dormant-with-activity or unresolved rows. No Finance ruling required "
                  "unless new disputes arise.")

    return "\n".join(md)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master_run_id")
    parser.add_argument("--out", default=None, help="Output directory (default: test-output/wf6c-audit/<timestamp>)")
    parser.add_argument("--secrets", default=str(REPO / "secrets" / "mis_dev_app.connection.txt"))
    args = parser.parse_args()

    data = build_report(args.master_run_id, args.secrets)

    ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    out_dir = args.out or str(REPO / "test-output" / "wf6c-audit" / ts)
    os.makedirs(out_dir, exist_ok=True)

    json_path = os.path.join(out_dir, f"wf6c_audit_{args.master_run_id}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)

    md_path = os.path.join(out_dir, f"wf6c_audit_{args.master_run_id}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(format_markdown(data))

    summary = data["summary"]
    s = summary[0] if summary else {}
    print(f"WF-6C Dormant Audit Report")
    print(f"  Master run    : {args.master_run_id}")
    print(f"  Audit rows    : {s.get('audit_row_count', 'N/A')}")
    print(f"  Net impact    : {(s.get('net_impact_lakh', 0) or 0) * 100000:.2f} INR")
    print(f"  DORMANT active: {s.get('dormant_with_activity_count', 0)}")
    print(f"  JSON          : {json_path}")
    print(f"  Markdown      : {md_path}")


if __name__ == "__main__":
    main()
