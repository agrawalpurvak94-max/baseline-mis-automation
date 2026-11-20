"""Spike 0 shared synthetic model. STRUCTURE ONLY -- no client values. Seeded, deterministic.
All paths are inside the isolated workspace (a folder named 'Medreich-MIS-Dev'; resolved the same
way conftest.py does, so this stays correct at either the pre- or post-2026-10-25-migration
location rather than hardcoding one)."""
import random, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
assert os.path.basename(ROOT) == "Medreich-MIS-Dev", f"unexpected workspace root: {ROOT}"
SYN = os.path.join(ROOT, "test-output", "synthetic")
EVID = os.path.join(ROOT, "test-output", "evidence", "spike0")

# client sheet names, trailing spaces significant
SHEETS = ["PL INR ", "Mapping ", "PL ", "BS ", "Current month PL", "Plant wise P&L", "Plant wise",
          "Plant wise income and exp pivot"]
SRC = "Current month PL"
HEADER_ROW = 5
FIRST_DATA_ROW = 6
UNITS = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]
UNIT_COLS = [chr(ord("L") + i) for i in range(15)]  # L..Z
# function groups (client formulas): F=SUM(T:W) SGNA ; G=SUM(L:S)+SUM(X:Y) Mfg ; H=Z R&D
SGNA_IDX = [8, 9, 10, 11]
MFG_IDX = list(range(0, 8)) + [12, 13]
RD_IDX = [14]
# cache/pivot field names -- trailing spaces replicate the client's cache fields
FIELDS = ["CoCd", "GL", "Short Text", "Main grouping ", "Grouping ", "SGNA ", "Manfacturing ", "R & D", "TBL  ", "diff", "TOTAL "] + UNITS

TAXONOMY = {
    "Sales": ["Domestic ", "Exports"],
    "Expenses": ["Admin Overheads", "Communication", "Conversion Charges", "Energy Cost", "Facility Maintenance",
                 "Forwarding / Distribution", "General Consumables", "Laboratory expenses", "Legal & Professional",
                 "Manpower Cost", "R & D Expenses", "Sales Promotlon", "Travelling Expenses"],
    "Depreciation": ["Depreciation", "Amortisation"],
    "Finance": ["lnterest", "Bank Charges", "FE"],
}
N_ROWS = 299
N_ZERO = 126


def make_dataset(seed=20261021, n=N_ROWS, n_zero=N_ZERO):
    rnd = random.Random(seed)
    leaves = [(m, g) for m, gs in TAXONOMY.items() for g in gs]
    rows = []
    zero_idx = set(rnd.sample(range(n), n_zero))
    for i in range(n):
        m, g = leaves[i % len(leaves)] if i < len(leaves) else rnd.choice(leaves)
        gl = {"Sales": 3100000, "Expenses": 5500000, "Depreciation": 7100000, "Finance": 6500000}[m] + 100 * (i + 1)
        units = [0.0] * 15
        if i not in zero_idx:
            k = rnd.randint(1, 5)
            for u in rnd.sample(range(15), k):
                v = round(rnd.uniform(1000, 900000), 2)
                units[u] = -v if m == "Sales" else v
            if i % 37 == 0:  # dormant-unit balance (idx 3 = 1150)
                units[3] = round(rnd.uniform(-9000, -500), 2)
        rows.append({"cocd": 1000, "gl": gl, "short": f"SYN-{i + 1:03d}", "main": m, "grp": g, "units": units})
    return rows


def derived(row):
    u = row["units"]
    F = sum(u[i] for i in SGNA_IDX)
    G = sum(u[i] for i in range(0, 8)) + sum(u[i] for i in (12, 13))
    H = u[14]
    K = sum(u)
    I = K  # SQL-sourced TBL (Option B: a value); equals K in the synthetic data
    return {"F": F, "G": G, "H": H, "I": I, "J": I - K, "K": K}


def aggregate(rows):
    """expected pivot aggregates: by (main, grp) -> sums of F,G,H,I and each unit"""
    agg = {}
    for r in rows:
        d = derived(r)
        key = (r["main"], r["grp"])
        a = agg.setdefault(key, {"F": 0.0, "G": 0.0, "H": 0.0, "I": 0.0, "units": [0.0] * 15})
        for k in "FGHI":
            a[k] += d[k]
        for i in range(15):
            a["units"][i] += r["units"][i]
    return agg


def save_json(obj, name):
    os.makedirs(EVID, exist_ok=True)
    p = os.path.join(EVID, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    return p
