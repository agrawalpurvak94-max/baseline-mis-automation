"""Synthetic WF-0.1 parity cases (no client data). Each case = FBL3N rows + KE5Z rows (row 0 = header) + run context.
Deterministic: running this module twice produces byte-identical output. Used by the oracle runner AND the SQL harness."""
import random

PERIOD = {"label": "FY27-M5", "fy_start": "2026-04-01", "period_end": "2026-08-31", "ke5z_period_from": 1, "ke5z_period_to": 5}
H_FBL = ["G/L Acct", "Profit Ctr", "Amount in Local Crcy", "Pstng Date", "Document No"]
H_KE = ["Account", "Profit Ctr", "       In PCLC", "Name"]


def fbl(gl, pc, amt, date="15.05.2026", doc="1900000001"):
    return [gl, pc, amt, date, doc]


def ke(acct, pc, amt, name="x"):
    return [acct, pc, amt, name]


def _base_rows():
    f = [H_FBL,
         fbl(3101100, 1410, -1000.50), fbl(3101100, 1410, -250.25), fbl(3101100, 1130, 75.10),
         [None] * 5,
         fbl(3102000, 1700, 1200.00, "01.04.2026"), fbl(3102000, 1700, 300.00, "31.08.2026"), fbl(4101100, 1000, 55.55),
         ["Result", None, "***", None, None],
         fbl("3105000", "1170", "2,500.75"), fbl(3105000, "1170", 0.25), fbl(3106000, 1180, -0.10), fbl(3106000, 1180, -0.20),
         [None, None, None, None, None]]
    k = [H_KE,
         ke(7101100, 1410, 5000.00), ke(7101100, 1130, 2500.50), ke(7102100, 1700, 800.00),
         [None] * 4,
         ke(7109500, 1000, -10.10), ke("7409000", "1900", "1,000.00"), ke("Total", None, 9999.99)]
    return f, k


def build_cases():
    cases = []

    def add(name, f, k, company="1000", period=PERIOD, note=""):
        cases.append({"name": name, "note": note, "company_code": company, "period": period, "fbl3n": f, "ke5z": k})

    f, k = _base_rows()
    add("c01_clean_basic", f, k, note="duplicates summed, blank/footer rows excluded, period present")
    rnd = random.Random(20261023)
    f2 = [f[0]] + rnd.sample(f[1:], len(f) - 1)
    k2 = [k[0]] + rnd.sample(k[1:], len(k) - 1)
    add("c02_clean_basic_shuffled", f2, k2, note="same rows, shuffled order: result must equal c01 apart from row refs of exclusions")

    add("c03_validation_failures",
        [H_FBL, fbl(3101100, 9999, 10.0), fbl(3101100, 1410, None), fbl(3101100, 1410, "abc"), fbl(3101100, 1410, 5.0, "31.02.2026"),
         fbl(3101100, 1410, 5.0, "2026-04-05"), fbl(3101100, 1410, 5.0, "15.03.2026"), fbl(3101100, 1410, 5.0, None), fbl(3101100, 1410, 7.5)],
        [H_KE, ke(7101100, 7777, 1.0), ke(7101100, 1410, None), ke(7101100, 1410, "1.2.3"), ke(7101100, 1410, 4.0)],
        note="invalid PC / blank / non-numeric amount / bad dates / out-of-period; KE5Z likewise")
    f4 = [["G/L Acct", "Profit Ctr", "Amount in Local Crcy", "Document No"], [3101100, 1410, 5.0, "1"]]
    add("c04_fbl3n_missing_date_column", f4, [H_KE, ke(7101100, 1410, 3.0)], note="required column missing in FBL3N")
    add("c05_ke5z_missing_columns", [H_FBL, fbl(3101100, 1410, 5.0)], [["Name", "Other"], ["a", "b"], ["c", "d"]], note="KE5Z lacks every required column")
    add("c06_empty_sources", [], [], note="no rows at all in either source")
    add("c07_source_selection",
        [H_FBL, fbl(7101100, 1410, 100.0), fbl(3101100, 1410, 10.0), fbl(3101100, 1130, 20.0), fbl(3107000, 1700, 5.0)],
        [H_KE, ke(7102100, 1700, 200.0), ke(7102100, 1130, 50.0), ke(3101100, 1410, 999.0), ke(3105000, 1180, 77.0), ke(7109500, 1000, -3.0)],
        note="7101100 only in FBL3N (pending exception); 7102100 KE5Z only authoritative; 3101100 both (FBL3N wins); 3105000 non-master in KE5Z only (pending)")
    add("c08_company_code_columns",
        [H_FBL + ["CoCd"], fbl(3101100, 1410, 1.0) + ["1000"], fbl(3101100, 1410, 2.0) + ["2000"], fbl(3101100, 1410, 3.0) + [None]],
        [H_KE + ["Company Code"], ke(7101100, 1410, 1.0) + ["1000"], ke(7101100, 1410, 2.0) + ["3000"]],
        note="per-row company code column: match, mismatch, blank")
    add("c09_run_context_invalid", [H_FBL, fbl(3101100, 1410, 1.0)], [H_KE, ke(7101100, 1410, 1.0)], company="2000",
        period={"label": "BAD", "fy_start": "2026-09-01", "period_end": "2026-04-01", "ke5z_period_from": 0, "ke5z_period_to": -1},
        note="declared company != 1000; fy_start after period_end; ke5z period bounds invalid")
    add("c10_pc_and_amount_formats",
        [H_FBL, fbl(3101100, 1410.0, "1,234.50"), fbl(3101100, " 1410 ", -250.125), fbl(3101100, "1410", 0.1), fbl(3101100, 1410, 0.2), fbl(3101100, 1410, "1e3"),
         fbl(3102000, 1130, 123456789012.34), fbl(3102000, 1130, 1.23449), fbl(3102000, 1130, 1.23451), fbl(3103000, 1700, 0), fbl(3103000, 1700, "0.00")],
        [H_KE, ke(7101100, 1410.0, "2,000.00"), ke(7101100, " 1410", -0.5), ke(7101200, "1000", 0.333333)],
        note="profit centre as float/space/text; thousands commas; exponent; floats; 3 dp rounding; zeros")
    add("c11_header_variants",
        [["  g/l   acct ", "PROFIT CTR", " Amount in Local Crcy", "pstng date"], [3101100, 1410, 5.0, "01.05.2026"], [3101100, 1410, 6.0, "02.05.2026"]],
        [["ACCOUNT", "profit ctr", "       In PCLC"], [7101100, 1410, 9.0]], note="case / whitespace tolerant header location")
    add("c12_no_period", [H_FBL, fbl(3101100, 1410, 5.0, "15.01.1999"), fbl(3101100, 1410, 6.0, "99.99.9999")], [H_KE, ke(7101100, 1410, 1.0)], period=None,
        note="no reporting period: dates only checked for well-formedness; limitations recorded")
    add("c13_non_data_rows",
        [H_FBL, ["", None, None, None, None], ["Total", 1410, 5.0, "01.05.2026", None], ["G/L Acct", "Profit Ctr", "Amount in Local Crcy", "Pstng Date", None],
         fbl(999999, 1410, 1.0), fbl(10000000, 1410, 1.0), fbl(3101100.5, 1410, 1.0), fbl("3,101,100", 1410, 2.0), fbl(1000000, 1410, 3.0), fbl(9999999, 1410, 4.0),
         ["   ", None, "  ", None, None]],
        [H_KE, ["***", None, 5.0, None], ke(7101100, 1410, 1.0), [None] * 4],
        note="non-transaction rows excluded by content; GL bounds are inclusive; thousands commas in the key are accepted")
    add("c14_zero_negative_and_exception_only",
        [H_FBL, fbl(7101100, 1410, 0), fbl(7101100, 1130, "-0.00"), fbl(3101100, 1410, -5.5)],
        [H_KE, ke(7102100, 1700, 0), ke(7102100, 1700, "0.00")], note="zero/negative amounts; KE5Z-master GL present only in FBL3N")
    # a larger synthetic population for the set-based path (still deterministic)
    rnd2 = random.Random(7)
    pcs = [1410, 1120, 1130, 1150, 1460, 1700, 1715, 1799, 1000, 1010, 1900, 1910, 1170, 1180, 1510]
    fl = [H_FBL] + [fbl(rnd2.choice([3101100, 3102000, 3103000, 3104250, 3105000, 4101100, 5101100, 6101100, 7401000]), rnd2.choice(pcs),
                        round(rnd2.uniform(-50000, 50000), 2), "%02d.%02d.2026" % (rnd2.randint(1, 28), rnd2.randint(4, 8))) for _ in range(600)]
    kl = [H_KE] + [ke(rnd2.choice([7101100, 7101200, 7102100, 7102400, 7103100, 7409000]), rnd2.choice(pcs), round(rnd2.uniform(-9000, 9000), 2)) for _ in range(120)]
    add("c15_larger_population", fl, kl, note="600 FBL3N + 120 KE5Z synthetic lines across all 15 profit centres")
    return cases


def stage_cell(v):
    """Text form handed to SQL staging: None -> None; int -> str; float -> repr (round-trips); str unchanged."""
    if v is None:
        return None
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    return str(v)
