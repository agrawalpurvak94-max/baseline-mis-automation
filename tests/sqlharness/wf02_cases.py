"""Synthetic WF-0.2 parity cases (no client data). Each case carries the WF-0.1 inputs (FBL3N / KE5Z), the RAW TB rows and the run context.
RAW TB balances are derived from the WF-0.1 oracle's aggregates (passed in as `agg`) so that reconciliation outcomes are deliberate."""
from wf01_cases import PERIOD, H_FBL, H_KE, fbl, ke, _base_rows

H_RAW = ["Nature", "G/L acct", "Short Text", "Balance Carryforward", "Debit rept.period", "Credit report per.", "Accumulated balance"]
UNIT_ORDER = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]


def raw(gl, g=0, h=0, i=0, j=None, nature="auto", text=None):
    nat = ("BS" if gl < 2999999 else "PL") if nature == "auto" else nature
    return [nat, gl, text if text is not None else "GL %s" % gl, g, h, i, g + h - i if j is None else j]


def totals(agg):
    """GL -> sum of the NON-pending aggregate amounts for the 15 approved profit centres; GL -> pending total."""
    t, p = {}, {}
    for r in agg:
        if r["validation_status"] == "PENDING":
            p[r["gl"]] = p.get(r["gl"], 0.0) + r["amount"]
        elif str(r["profit_centre"]) in UNIT_ORDER:
            t[r["gl"]] = t.get(r["gl"], 0.0) + r["amount"]
    return t, p


def raw_tb(agg, *, offsets=None, extra=(), title_rows=1, header=None, drop_cols=(), nature_col=True, cc=None, skip_gls=()):
    """RAW TB matrix: <title_rows> title rows, a header row, data rows. K is set to the aggregate total + offsets[gl]."""
    offsets = offsets or {}
    t, p = totals(agg)
    gls = sorted((set(t) | set(p)) - set(skip_gls))
    data = []
    for gl in gls:
        amt = (t.get(gl, 0.0) + p.get(gl, 0.0)) + offsets.get(gl, 0.0)
        data.append(raw(gl, g=round(amt, 4)))
    data += list(extra)
    hdr = list(header or H_RAW)
    rows = [["RAW TB export", None, None, None, None, None, None] for _ in range(title_rows)] + [hdr] + data
    if cc is not None:
        rows = [r + ([cc[0]] if idx == title_rows else [cc[1](i)]) for idx, r in enumerate(rows) for i in [idx]]
    out = []
    keep = [i for i in range(len(rows[0])) if i not in drop_cols and (nature_col or i != 0)]
    for r in rows:
        out.append([r[i] for i in keep])
    return out


def build_cases(agg):
    cases = []

    def add(name, f, k, rt, company="1000", period=PERIOD, note=""):
        cases.append({"name": name, "note": note, "company_code": company, "period": period, "fbl3n": f, "ke5z": k, "raw_tb": rt})

    f, k = _base_rows()
    a = agg(f, k, PERIOD, "1000")
    extra_bs = [raw(2100000, 1000, 50, 20), raw(1100000, -500.5, 0, 0, j=-500.5), raw(3199999, 0, 0, 0)]
    add("w01_balanced", f, k, raw_tb(a, extra=extra_bs), note="every PL row reconciles; BS rows not applicable; one PL GL with no aggregates (blank joins)")
    t, _ = totals(a)
    g0 = sorted(t)[0]
    g1 = sorted(t)[1]
    g2 = sorted(t)[2]
    g3 = sorted(t)[3]
    add("w02_tolerance_boundary", f, k, raw_tb(a, offsets={g0: 100.0, g1: -100.0, g2: 100.01, g3: 100.0004}),
        note="difference exactly +100 and -100 pass; 100.01 and 100.0004 fail (full precision, rounding never flips a decision)")
    add("w03_nature_variants", f, k, raw_tb(a, extra=[["BS", 3111300, "historic hard-code", 10, 0, 0, 10], ["pl", 4101101, "lowercase", 0, 0, 0, 0], [None, 4101102, "blank", 0, 0, 0, 0],
                                                  ["PL", 2999999, "threshold", 0, 0, 0, 0], ["BS", 2999998, "below", 0, 0, 0, 0]]),
        note="supplied Nature disagrees (case-sensitive) -> INFO, canonical Nature is the GL rule; 2999999 is PL")
    add("w04_duplicate_and_company_column", f, k, raw_tb(a, extra=[raw(g0, 1, 0, 0)], cc=("CoCd", lambda i: "2000" if i == 3 else "1000")),
        note="duplicate RAW TB GL (blocking) and a company-code column with a mismatching row")
    add("w05_missing_required_column", f, k, raw_tb(a, header=["Nature", "G/L acct", "Short Text", "Balance Carryforward", "Debit rept.period", "Credit report per.", "Acc. bal"]),
        note="header located, 'Accumulated balance' missing")
    add("w06_header_not_found", f, k, [["a", "b"], ["c", "d"], [1, 2]], note="no header row matches any required alias")
    add("w07_header_deeper_and_nondata", f, k, raw_tb(a, title_rows=4, extra=[["", None, None, None, None, None, None], ["Total", "***", 5, 0, 0, 0, 0], [None] * 7, raw(999999, 1, 0, 0)]),
        note="header on row 5; blank / total / out-of-range rows are excluded")
    add("w08_empty_raw_tb", f, k, [], note="no RAW TB rows at all")
    # pending source-location exceptions: master GLs present only in FBL3N
    fp = [H_FBL, fbl(7101100, 1410, 100.0), fbl(7101100, 1130, 50.0), fbl(7102100, 1700, 80.0), fbl(3101100, 1410, 10.0), fbl(3109999, 1410, 7.0)]
    kp = [H_KE, ke(7109500, 1000, -3.0)]
    ap = agg(fp, kp, PERIOD, "1000")
    add("w09_pending_exceptions", fp, kp, raw_tb(ap, offsets={7102100: 500.0}, skip_gls=(3109999,)),
        note="7101100 pending reconciles (accepted); 7102100 pending does not (rejected); aggregate GL 3109999 absent from RAW TB")
    fbad = [H_FBL, fbl(3101100, 9999, 10.0)]
    add("w10_upstream_wf01_failed", fbad, [H_KE, ke(7101100, 1410, 1.0)], raw_tb(agg(fbad, [H_KE, ke(7101100, 1410, 1.0)], PERIOD, "1000")), note="WF-0.1 FAILs; WF-0.2 still runs and is unconditionally blocking")
    add("w11_run_context_invalid", f, k, raw_tb(a), company="2000",
        period={"label": "BAD", "fy_start": "2026-09-01", "period_end": "2026-04-01", "ke5z_period_from": 0, "ke5z_period_to": -1}, note="declared company and period invalid")
    add("w12_balances_text_and_nonnumeric", f, k,
        raw_tb(a, extra=[["PL", 3150000, "text numbers", "1,000.50", "x", "", "n/a"], ["PL", 3150001, "neg", "-5", 0, 0, 0]]),
        note="thousands commas; a non-numeric balance cell is read as 0 (oracle _num0 behaviour, flagged as a hazard)")
    import random
    r2 = random.Random(7)
    pcs = [1410, 1120, 1130, 1150, 1460, 1700, 1715, 1799, 1000, 1010, 1900, 1910, 1170, 1180, 1510]
    fl = [H_FBL] + [fbl(r2.choice([3101100, 3102000, 3103000, 3104250, 3105000, 4101100, 5101100, 6101100, 7401000]), r2.choice(pcs), round(r2.uniform(-50000, 50000), 2),
                        "%02d.%02d.2026" % (r2.randint(1, 28), r2.randint(4, 8))) for _ in range(600)]
    kl = [H_KE] + [ke(r2.choice([7101100, 7101200, 7102100, 7102400, 7103100, 7409000]), r2.choice(pcs), round(r2.uniform(-9000, 9000), 2)) for _ in range(120)]
    al = agg(fl, kl, PERIOD, "1000")
    add("w13_larger_population", fl, kl, raw_tb(al, offsets={3103000: 30.0}), note="600 FBL3N + 120 KE5Z lines, 15 profit centres, balanced RAW TB with one small in-tolerance difference")
    return cases
