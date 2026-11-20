"""Where the PARENT repository keeps the Google-Sheets MIS project that this project reads as a REFERENCE (oracles `phase1/*.py`, `config/*.json`, the original n8n exports in `docs/n8n`).
Read-only: nothing here (or anywhere in this repo) writes to the parent. On 2026-10-25 the parent was reorganised and that project moved from the parent root into `MIS Google/`;
the resolver accepts either layout, so a later move back (or a copy elsewhere) needs no change here. The real working workbook (`RAW TB Creation/`) stays at the parent root.
Stdlib only, so it is importable from standalone harness scripts: sys.path.insert(0, <repo>/tests); from parent_layout import GOOGLE_ROOT
PARENT_ROOT defaults to this developer's own laptop layout; set MIS_DEV_PARENT_ROOT to override on another machine. With neither set
nor a matching marker file present, google_root()/raw_tb_root() fall back to returning the configured parent path unchanged (no crash)."""
import os

PARENT_ROOT = os.environ.get("MIS_DEV_PARENT_ROOT", r"C:\Users\suruc\OneDrive\Documents\Medreich AI")
_MARK = os.path.join("phase1", "wf0_logic.py")
_RAW_TB_MARK = os.path.join("RAW TB Creation", "Creating RAW TB from Plant wise PL.xls.xlsx")


def google_root(parent=PARENT_ROOT):
    for cand in (os.path.join(parent, "MIS Google"), parent):
        if os.path.exists(os.path.join(cand, _MARK)):
            return cand
    return parent


def raw_tb_root(parent=PARENT_ROOT):
    for cand in (parent, os.path.join(parent, "On-Prem MIS"), os.path.join(parent, "MIS Google")):
        if os.path.exists(os.path.join(cand, _RAW_TB_MARK)):
            return cand
    return parent


GOOGLE_ROOT = google_root()
RAW_TB_ROOT = raw_tb_root()
