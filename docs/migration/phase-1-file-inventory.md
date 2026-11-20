# Phase 1 — File and Dependency Inventory

**Date:** 2026-10-25
**Scope:** every input and dependency required to build WF-1 … WF-6 on-premises
**Method:** direct inspection on this machine. Every row was opened or hashed; nothing is inferred from earlier documents.
**Status legend:** `VERIFIED` opened and content confirmed · `PRESENT` exists, content not yet fully parsed · `RECOVERED` restored from git history · `MISSING` not on this machine · `AMBIGUOUS` present but authority unclear

---

## 0. Authoritative locations established

| Role | Path | Note |
|---|---|---|
| **Runnable code + tests** | `C:\Medreich-MIS-Dev\repo` | restored 2026-10-25; the only location where the suite passes |
| **Mirror / OneDrive copy** | `C:\Users\suruc\OneDrive\Documents\Medreich AI\On-Prem MIS` | kept in sync at phase gates |
| **Evidence root** | `C:\Medreich-MIS-Dev\test-output` | `ROOT`-relative; all 18 provenance pins resolve here |
| **Spike 0 artefacts** | `C:\Medreich-MIS-Dev\jobs\out` | 121 files; supplies 14 of the 18 pins |
| **Customer exchange** | `C:\Medreich-MIS-Dev\Input`, `…\Output` | `Input\` currently holds only `README.md` |
| **Secrets (SQL)** | `C:\Medreich-MIS-Dev\repo\secrets\mis_dev_app.connection.txt` | default path expected by `MisSqlClient.psm1` |
| **Secrets (API keys)** | `C:\Medreich-Replica\secrets\` | 6 files; values never read into any report |
| **Google source of record** | `C:\Users\suruc\OneDrive\Documents\Medreich AI\MIS Google` | read-only reference |

A redundant third copy of the code exists at `C:\Medreich-MIS-Dev\Project Files` (created by the 2026-10-25 reorganisation). It is **stale** as of this session and is **not** deleted — see `open-questions.md` OQ-P1-07.

---

## 1. Business input files

| # | Logical name | Path | Status | Consumed by | Mandatory for |
|---|---|---|---|---|---|
| B-1 | Chart of Accounts | `…\Medreich AI\Chart of Accounts.xlsx` | **VERIFIED** | WF-2 | impl + test + prod |
| B-2 | COA mapping rules | `…\Medreich AI\Chart_of_Accounts_Mapping_Rules.md` | **PRESENT** | WF-2 | impl |
| B-3 | BS/PL mapping workbook | `…\On-Prem MIS\Medreich India - BS_PL.xlsx` | **VERIFIED** | WF-3 | impl + test + prod |
| B-4 | Reference MIS output | `…\On-Prem MIS\Trial MIS\Medreich India - Trial - 2.xlsx` | **VERIFIED** | WF-4/5/6 acceptance | test |
| B-5 | Reference MIS (alt) | `…\Trial MIS\Medreich India - Trial - 3.xlsx` | **VERIFIED** | comparison | test |
| B-6 | Reference MIS (alt) | `…\Trial MIS\Medreich India - Trial - 4.xlsx` | **VERIFIED** | comparison | test |
| B-7 | RAW TB source workbook | `…\On-Prem MIS\RAW TB Creation\Creating RAW TB from Plant wise PL.xls.xlsx` | **VERIFIED** | WF-0/WF-1 | impl + test |
| B-8 | RAW TB SOP | `…\On-Prem MIS\RAW TB Creation\RAW TB Plant Wise PL SOP.docx` | **PRESENT** | WF-1 rules | impl |
| B-9 | **SOP for MIS** | *was* repo root — **absent from working tree** | **RECOVERED** from commit `70be3a5` | WF-1…WF-6 rules | impl |
| B-10 | **Company wise plant mapping** | *was* repo root — **absent from working tree** | **RECOVERED** from commit `70be3a5` | WF-5 | impl + prod |
| B-11 | MIS & Inventory Emails.pdf | referenced by parent `CLAUDE.md` | **MISSING** | — | not required |

### 1.1 Verified detail

**B-1 Chart of Accounts.xlsx** — 20,850 bytes, 1 sheet `Sheet1`, 0 formulas.
Header: `CoCd | GL | Short Text | Main grouping | Grouping`. **299 data rows** (300 incl. header).

**B-3 Medreich India - BS_PL.xlsx** — 134,701 bytes, 2 sheets, 38 formulas, **0 pivot objects**.
- Tab `PL` — header at row 1, **299 data rows**, header identical to B-1.
- Tab `BS` — header at row 4: `CoCd | G/L acct | Responsible | Schedule | Short Text | MIS format | Mapping`, **553 data rows**, 18 distinct `MIS format` values.

**B-4 Medreich India - Trial - 2.xlsx** — 7,085,665 bytes, **37 sheets**, **29,055 formulas**, **16 pivotTables over 5 pivotCaches**.

**B-7 RAW TB source workbook** — 3,145,071 bytes, 5 sheets, 1,972 formulas, 2 pivots.
Sheets: `RAW TBL`, `PIVOT`, `FBL3N- SAP download-Depreciatio`, `KE5Z-SAP download-Depreciation`, `Pivot- Dep`.
SHA-256 `3541b151018653fa1a648d29ec92f60420d866dbee5132ae7df7c0c4b67e6656`.

**B-9 / B-10 recovery** — both were tracked, then deleted from the working tree. Recovered read-only from commit `70be3a5` and byte-validated:

| File | Bytes | Magic | Container |
|---|---|---|---|
| `Company wise plant mapping.doc` | 139,264 | `d0cf11e0` | OLE2 — valid |
| `SOP for MIS.docx` | 17,636 | `504b0304` | ZIP/OOXML — valid |

> An earlier PowerShell extraction produced corrupted files (180,118 bytes, text-mode redirection). Those were discarded; only the byte-exact Bash extraction is used.

---

## 2. Mapping data dependency (mandate §3.2)

The Google source sheet `1r-krMI02stux76cIP05MmXmvql30YIYFHcdKHO_IgYY` is **not reachable** from this machine. It is **not needed**: the approved mapping exists locally as **B-3**.

### 2.1 Mandatory reconciliation — `Chart of Accounts.xlsx` vs `Medreich India - BS_PL.xlsx [PL]`

| Check | Result |
|---|---|
| COA data rows | **299** |
| BS_PL `[PL]` data rows | **299** |
| Duplicate GLs in COA | **0** |
| Duplicate GLs in BS_PL | **0** |
| GLs only in COA | **0** |
| GLs only in BS_PL | **0** |
| GLs in both | **299** |
| Value conflicts on shared GLs (`cocd`, `short_text`, `main`, `grouping`) | **0** |

**Resolution: the two sources are identical.** No owner adjudication is required, and neither source has to be preferred. Either may seed `mis.pl_bs_mapping`; B-3 is nominated because it also carries the `BS` side.

### 2.2 `[PL]` grouping structure (authoritative, 7 main groupings)

| Main grouping | GLs | Distinct sub-groupings |
|---|---:|---:|
| `Expenses` | 152 | 13 |
| `Cogs` | 70 | 17 |
| `Sales` | 36 | 7 |
| `Finance` | 19 | 3 |
| `Depreciation` | 15 | 2 |
| `Non Operational Income` | 4 | 1 |
| `Tax` | 3 | 1 |
| **Total** | **299** | |

> **Source strings must be preserved verbatim, typos included:** `'Sales Promotlon'` (not *Promotion*), `'lnterest'` (leading lower-case L, not *Interest*), `'Manfacturing '` (not *Manufacturing*, and with a trailing space). Downstream lookups match on these exact literals. Correcting them would break parity.

### 2.3 `[BS]` structure — 18 `MIS format` buckets

`Other Current Assets` 259 · `Trade Creditors` 101 · `Cash and Bank Balances` 78 · `Gross Block` 14 · `Less : Depreciation` 13 · `Inventories` 13 · `Loan from Banks - ECB` 12 · `Provisions` 12 · `Trade Debtors` 11 · `Loan from Banks - PCFC` 11 · `Loans & Advances` 9 · `Investments` 8 · `Reserves & Surplus` 4 · `Cap WIP ( Including Advances to Capex Vendors )` 3 · `Loan from Banks` 2 · `Equity Share Capital` 1 · `Share Premium Account` 1 · `Deferred Tax Liability` 1 → **553**

---

## 3. Authoritative process rules recovered from `SOP for MIS.docx` (B-9)

15 numbered steps. Rules that bind the implementation:

| SOP step | Rule | Binds |
|---|---|---|
| 1 | SAP Trial Balance via **T-code F.08** | WF-1 input provenance |
| 2 | Paste TB into `RAW TB` **columns C…K** | WF-1 layout |
| 3 | GL bifurcation in **column B**: **BS if GL < 2999999**, **PL if GL ≥ 3000000** | WF-1/WF-2 |
| 4 | Unit-wise PL via **T-code FBL3N** → `RAW TB` **columns N…AB** | WF-1 |
| 5 | Reconcile Σ(N:AB) vs accumulated PL TB; variance in **column AC**; **all differences must resolve to zero** | WF-1 gate |
| 6 | `TB Current month` via **VLOOKUP** from `RAW TB`; scan `#N/A`; **new GLs must be added manually** | WF-2 |
| 7 | Function split — **SG&A:** 1000, 1010, 1900, 1910 · **Manufacturing:** 1410, 1130, 1700, 1170, 1180 · **R&D:** 1510 | WF-2/WF-4 |
| 8 | `Mapping` tab: **three** pivots — Expenses (by nature × function), Income & COGS, Balance Sheet | **WF-4 pivots** |
| 9 | `PL INR` column **AT** links YTD from the Mapping pivots, **converted to lakhs**; **MTD = YTD − prior-month YTD** | WF-4 |
| 10 | Budget linked, time-phased MTD/YTD, variance in absolute **and** % | WF-4 |
| 11 | `PL USD`: YTD at **SBI average rate**, in USD '000s; **MTD USD = USD YTD − prior USD YTD** (never converted directly) | WF-4 |
| 12 | `BSPL format`: **dual-rate FX** — PL at **average** rate, BS at **closing** rate | WF-4 |
| 12b | `Plant wise income and exp pivot`: **fourth** pivot, from `TB Current month`, by nature × function × plant | **WF-5 pivot** |
| 13–15 | `Plant wise` ← pivot; `Plant wise P & L` ← `Plant wise`; `Plant wise expenses` ← `Plant wise` | WF-5 |

**Consequence:** the SOP mandates **four** pivot tables minimum (three in `Mapping`, one plant-wise). This independently confirms design decision **D3** (genuine Excel pivots, no `SUMIFS` substitute).

> **Rule conflict to record:** SOP step 5 requires variance **= 0**; the approved tolerance decision (D1) is **INR 100**, and the Google code compares `0.01` in lakhs (= INR 1,000). Three different thresholds. Carried as **OQ-P1-01**; not resolved here.

---

## 4. Source code and test inventory

### 4.1 Google oracles (read-only reference) — `…\MIS Google\phase1\`
`wf0_logic.py` · `wf2_logic.py` · `wf3_logic.py` · `wf3_fx_logic.py` · `wf3_mapping_logic.py` · `wf4_logic.py` · `wf5_logic.py` · `wf6_logic.py` · plus `validate.py`, `adapters.py`, `integrity.py`, `config.py`, `sheetio.py`, `run.py`, `build_output.py` — **all PRESENT**.

Resolved by `tests/parent_layout.py::google_root()`, which accepts either the pre- or post-reorganisation layout. Marker `phase1/wf0_logic.py` found under `MIS Google/` → `GOOGLE_ROOT` = `…\Medreich AI\MIS Google`. **VERIFIED.**

### 4.2 Google workflow exports — `…\MIS Google\docs\n8n\`
`WF-1-Inputs (Medreich MIS Phase 1).json` · `WF-2-TBCM (Final Medreich MIS Phase 2).json` · `WF-3 - Mapping + Currency + Budget Ingestion…json` · `WF-4 - Consolidated MIS Reporting Engine…json` · `WF-5.json` · `WF-6 Master Orchestrator…json` · `WF-0.1`, `WF-0.2` · `WF-Main.json`, `WF-Error.json` — **PRESENT**, plus `_backup_pre_d067/` and `_backup_pre_d074/`.

### 4.3 Live n8n captures — `On-Prem MIS\M0-Baseline\snapshots\20261021T152346Z\definitions\`
Deployed definitions **with** real execution payloads — higher authority than the hand exports:

| Workflow | Definition | Execution payload |
|---|---|---|
| WF-1 | `WF-1__1ztywnj2bwbRLtUb.json` | `execution_10111__WF-1.json` |
| WF-2 | `WF-2__yxTzu1rsR0jIvKXk.json` | `execution_10112__WF-2.json` |
| WF-3 | `WF-3__Q8RyFZgmpwcUPJHe.json` | `execution_10113__WF-3.json` |
| WF-4 | `WF-4__883K93gKSxLiyOLe.json` | `execution_10114__WF-4.json` |
| WF-5 | `WF-5__ygBkKMIQE7ioyLUj.json` | `execution_10115__WF-5.json` |
| WF-6 | `WF-6__uFfe6CNEK7r39KNS.json` | `execution_10110__WF-6.json` |

**PRESENT**, `MANIFEST.sha256` alongside. These are the preferred behavioural source where the hand exports disagree (doc 00 finding DX-03/04: hand exports predate D-074/079/081/082).

### 4.4 Configuration — `…\MIS Google\config\`
`project-config.json` · `wf0-raw-tb-config.json` · `wf4-report-config.json` · `wf5-config.json` · `wf6-config.json` — **PRESENT**.
On-prem: `repo\config\validated_excel_environment.json` — **VERIFIED** (see §5).

### 4.5 Repairs applied to path resolution

The 2026-10-25 reorganisation broke `ROOT`-relative resolution. Repaired this session:

| File | Change |
|---|---|
| `tests/parent_layout.py` | added `_RAW_TB_MARK` + `raw_tb_root()` + `RAW_TB_ROOT`, mirroring the existing `google_root()` tolerance |
| `tests/conftest.py` | exposed `RAW_TB` |
| `tests/test_raw_tb_offline_real_data.py` | `WORKBOOK` now resolves via `RAW_TB`, not `PARENT` |
| `tests/fixtures/raw_tb_offline_evidence.json` | repointed to the new evidence directory |

No business file was relocated to satisfy a test (mandate §3.3).

---

## 5. Toolchain and environment

| Component | Fact | Status |
|---|---|---|
| openpyxl | **3.1.5** | VERIFIED |
| xlsxwriter | **3.2.9** | VERIFIED |
| lxml | **6.1.3** | VERIFIED |
| `win32com.client` | **NOT INSTALLED** | **blocks Excel COM** |
| pandas | NOT INSTALLED | not required |
| pyodbc / pymssql | **NOT INSTALLED** | SQL reached via `MisSqlClient.psm1` instead |
| ODBC Driver 18 for SQL Server | present on host | VERIFIED |
| `SqlServer` PS module | absent | not required |
| sqlcmd (host) | absent; present in container at `/opt/mssql-tools18/bin/sqlcmd` | VERIFIED |

**Validated Excel environment** (`config/validated_excel_environment.json`) — exactly one entry:
`SPIKE0-WIN11-RETAIL-16.0.20430-INTERACTIVE` — Windows 11, **interactive desktop**, Excel 16.0 build 20430, retail C2R, `container: false`.
Explicitly **NOT_VALIDATED**: unattended · windows service / session 0 · scheduled task without logon · remote/virtual desktop · server or volume-licensed Excel.
Explicitly **UNSUPPORTED**: `linux_or_container` — *"desktop Excel is not available there"*.

> **Binding consequence:** the Workbook Builder runs in Docker (`medreich-workbook-builder:mis-v3`). Excel COM inside it is both uninstalled **and** unsupported. Genuine pivots must therefore come from the **template** mechanism, and any Excel recalculation must happen on the validated interactive host. See `phase-1-readiness.md` §3.

---

## 6. Services and database

| Component | Container / endpoint | State |
|---|---|---|
| MIS Workbook Builder | `medreich-mis-workbook-builder` (`:mis-v3`) | **Up 6 h** |
| MIS File Service | `medreich-mis-file-service` | **Up 6 h** |
| SQL Server | `medreich-sqlserver` (`mssql/server:2022-latest`) | **Up 18 h** |
| n8n | `n8n` (`n8nio/n8n`) | **Up 18 h** |
| `https://127.0.0.1:18443/health` | — | **401** → up, key-protected |
| `https://127.0.0.1:18444/health` | — | **404** → up, different health path |
| plain HTTP on both ports | — | connection closed → **HTTPS-only** |

**Not MIS — must not be touched:** `medreich-workbook-builder-ih` (Inventory holding), `medreich-workbook-builder`, `medreich-file-service-v3/-v2/-`, `cc-parser-api`, `gmail-parser`, `gifted_vaughan`.

**Database** — `MedreichMIS_Dev`, login `mis_dev_app` (not `sa`), SQL Server 2022 RTM-CU27-GDR 16.0.
Data file 576 MB allocated / **205 MB used**; log 256 MB / 7.19 MB used.
Schemas: `calc`(4) `ctl`(3) `dbo`(0) `mis`(0 tables, 32 procs) `out`(1) `ref`(7) `run`(6) `stg`(4) — **25 tables, 32 procedures**.

Migrations **V0001 … V0010 all present on disk and all journalled** in `ctl.schema_migration` (32 rows incl. repeatables); no journalled file missing from disk. Compression **is** in effect — `stg.sap_fbl3n_line` ROW, `stg.sap_ke5z_line` ROW, `stg.sap_export_row` PAGE, `calc.*` and `stg.raw_tb_line` PAGE — matching V0009/V0010.

**Absent, confirming the WF-1…WF-6 gap:** no `mis.pl_bs_mapping`, no `mis.coa`, no budget/crosswalk/plant-model/TBCM/PL-INR tables, and no `usp_*` procedure beyond the WF-0.1/WF-0.2 and run-infrastructure set.

---

## 7. Missing or unresolved

| ID | Item | Impact | Action |
|---|---|---|---|
| M-1 | `SOP for MIS.docx` absent from working tree | WF-1…WF-6 rule authority | **RECOVERED** from `70be3a5`; owner to confirm restoration to its authoritative location |
| M-2 | `Company wise plant mapping.doc` absent from working tree | **WF-5 blocked** for plant reporting | **RECOVERED** from `70be3a5`; content parse pending (OLE2) |
| M-3 | `MIS & Inventory Emails.pdf` | none | not required; drop from the reference list |
| M-4 | `C:\Medreich-MIS-Dev\Input\` holds no SAP export | no real-data WF-1 run yet | owner to stage an F.08 + FBL3N export |
| M-5 | `win32com` / Excel COM | cannot author pivots natively, cannot recalc in-container | use template mechanism + validated host |
| M-6 | Google mapping sheet unreachable | **none** | superseded by B-3 (identical to B-1) |

---

## 8. Inventory summary

| Status | Count | Items |
|---|---:|---|
| VERIFIED | 8 | B-1, B-3, B-4, B-5, B-6, B-7, oracles, validated-Excel config |
| PRESENT | 4 | B-2, B-8, workflow exports, M0 captures |
| RECOVERED | 2 | B-9, B-10 |
| MISSING (immaterial) | 1 | B-11 |
| MISSING (material) | 2 | M-4 real SAP input, M-5 Excel COM |

**No mandatory *mapping* input is missing.** The two previously-missing rule documents were recovered and byte-validated. The outstanding material gaps are a staged real SAP export (M-4) and the Excel automation route (M-5), both addressed in `phase-1-readiness.md`.
