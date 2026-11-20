"""Four synthetic LIVE cases for the n8n end-to-end validation of OPMIS-WF-0.1 / OPMIS-WF-0.2. Hand-checkable numbers; no client data.
Expected results are declared here (EXPECTED_MANUAL) BEFORE any execution and are independently re-derived by the Python oracle (live_oracle.py);
the pair is hash-pinned in expected.json before the workflows run."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sqlharness"))
from wf01_cases import PERIOD, H_FBL, H_KE, fbl, ke                     # noqa: E402
from wf02_cases import H_RAW, raw                                        # noqa: E402

# --- shared synthetic SAP data -----------------------------------------------------------------------------------------------------
FBL_OK = [H_FBL,
          fbl(3101100, 1410, -1000.50), fbl(3101100, 1410, -250.25), fbl(3101100, 1130, 75.10),
          [None] * 5,                                                     # blank spacer row
          fbl(3102000, 1700, 1200.00),
          ["Result", None, "***", None, None],                            # SAP footer row
          fbl(7102100, 1700, 80.00)]                                      # KE5Z-master GL present only in FBL3N -> pending source-location exception
KE_OK = [H_KE, ke(7101100, 1410, 5000.00), ke(7101100, 1130, 2500.50)]

# --- RAW TB (header on row 2, title on row 1) --------------------------------------------------------------------------------------
def raw_tb(k3102000=1200.0, k3101100=-1175.65):
    return [["RAW TB export (synthetic)", None, None, None, None, None, None], H_RAW,
            raw(2100000, 1000, 50, 20),                    # BS: reconciliation not applicable
            raw(3101100, g=k3101100), raw(3102000, g=k3102000), raw(7101100, g=7500.5), raw(7102100, g=80.0)]


CASES = [
    {"id": "LIVE-A", "workflow": "WF-0.1", "kind": "valid", "company_code": "1000", "period": PERIOD, "fbl3n": FBL_OK, "ke5z": KE_OK, "raw_tb": [],
     "note": "valid SAP exports: blank + footer rows excluded, duplicates summed, one pending source-location exception"},
    {"id": "LIVE-B", "workflow": "WF-0.1", "kind": "invalid", "company_code": "1000", "period": PERIOD,
     "fbl3n": [H_FBL, fbl(3101100, 9999, 10.0), fbl(3101100, 1410, None), fbl(3101100, 1410, 5.0)], "ke5z": KE_OK, "raw_tb": [],
     "note": "invalid profit centre 9999 (row 2) and blank amount (row 3): two blocking findings, no release"},
    {"id": "LIVE-C", "workflow": "WF-0.2", "kind": "balanced", "company_code": "1000", "period": PERIOD, "fbl3n": FBL_OK, "ke5z": KE_OK, "raw_tb": raw_tb(),
     "note": "WF-0.1 then WF-0.2; every PL row reconciles (K = plant total), pending exception 7102100 reconciles to K=80 and is accepted"},
    {"id": "LIVE-D", "workflow": "WF-0.2", "kind": "unbalanced", "company_code": "1000", "period": PERIOD, "fbl3n": FBL_OK, "ke5z": KE_OK,
     "raw_tb": raw_tb(k3102000=1450.0, k3101100=-1075.65),
     "note": "WF-0.1 then WF-0.2; GL 3102000 differs by -250 (> INR 100 -> FAIL); GL 3101100 differs by exactly -100 (boundary -> PASS)"},
]

# --- expectations written BEFORE execution (hand-calculated) --------------------------------------------------------------------------
EXPECTED_MANUAL = {
    "LIVE-A": {"wf01": {"status": "PASS", "proceed": True, "blocking": 0, "aggregated_records": 6, "fbl3n_aggregated": 4, "ke5z_aggregated": 2,
                        "source_location_exception_count": 1, "fbl3n_cleaned_rows": 5, "fbl3n_blank_rows": 1, "fbl3n_non_data_rows": 1, "ke5z_cleaned_rows": 2,
                        "amounts": {"3101100|1410|FBL3N": "-1250.750", "3101100|1130|FBL3N": "75.100", "3102000|1700|FBL3N": "1200.000",
                                    "7101100|1410|KE5Z": "5000.000", "7101100|1130|KE5Z": "2500.500", "7102100|1700|FBL3N": "80.000"}}},
    "LIVE-B": {"wf01": {"status": "FAIL", "proceed": False, "blocking": 2, "blocking_codes": ["WF0_INVALID_AMOUNT", "WF0_INVALID_PROFIT_CENTRE"],
                        "blocking_rows": {"WF0_INVALID_PROFIT_CENTRE": 2, "WF0_INVALID_AMOUNT": 3}}},
    "LIVE-C": {"wf01": {"status": "PASS", "proceed": True},
               "wf02": {"status": "PASS", "proceed": True, "blocking": 0, "pl_rows": 4, "bs_rows": 1, "recon_pass": 4, "recon_fail": 0, "tolerance_inr": "100",
                        "accepted_exception_gl": 7102100,
                        "ac": {"3101100": "0.000", "3102000": "0.000", "7101100": "0.000", "7102100": "0.000"}}},
    "LIVE-D": {"wf01": {"status": "PASS", "proceed": True},
               "wf02": {"status": "FAIL", "proceed": False, "blocking": 1, "blocking_codes": ["WF0_RECON_FAIL"], "pl_rows": 4, "bs_rows": 1, "recon_pass": 3, "recon_fail": 1,
                        "failed_gl": 3102000, "ac": {"3101100": "-100.000", "3102000": "-250.000", "7101100": "0.000", "7102100": "0.000"}}},
}
