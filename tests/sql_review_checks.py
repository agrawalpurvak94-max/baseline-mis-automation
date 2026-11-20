"""Text-only analysis helpers for the review-only SQL drafts (V3). NO SQL parser, NO connection: every function reads text and returns a list
of findings (empty = compliant). A pass proves that the TEXT satisfies the written review rules, not that T-SQL is valid or behaves as intended.
Each check is also exercised against deliberately broken copies (negative controls) in test_sql_v3_review_static.py."""
import re

BLOCK = re.compile(r"/\*.*?\*/", re.S)
LINE = re.compile(r"--[^\n]*")
LITERAL = re.compile(r"N?'(?:[^']|'')*'")
VAR = re.compile(r"\$\(([A-Za-z_][A-Za-z0-9_]*)\)")
THROW = re.compile(r"THROW\s+(\d+)\s*,")
SECRET_VARS = ("MIS_LOGIN_PASSWORD", "MIS_SPIKE_PASSWORD")


def strip_comments(t):
    return LINE.sub("", BLOCK.sub("", t))


def strip_literals(t):
    return LITERAL.sub("''", t)


def norm(t):
    return re.sub(r"\s+", " ", t).strip()


def batches(code):
    """Split comment-stripped code on GO lines (case-insensitive, alone on a line)."""
    return [b for b in re.split(r"(?im)^\s*GO\s*$", code)]


def comment_text(t):
    return " ".join(BLOCK.findall(t)) + " " + " ".join(LINE.findall(BLOCK.sub("", t)))


# ---- generic rules ---------------------------------------------------------------------------------------------------
def check_block_comments(raw):
    f = []
    if raw.count("/*") != raw.count("*/"):
        f.append(f"BLOCK_COMMENT_IMBALANCE:{raw.count('/*')}_{raw.count('*/')}")
    leftover = BLOCK.sub("", raw)
    if "*/" in leftover or "/*" in leftover:
        f.append("STRAY_COMMENT_DELIMITER")
    return f


def check_no_variables_in_comments(raw):
    """sqlcmd expands $(var) inside comments too; a comment mentioning a variable would be substituted (a secret would leak into a batch)."""
    return [f"VARIABLE_IN_COMMENT:{v}" for v in VAR.findall(comment_text(raw))]


def check_secret_variable_single_use(raw, secret_var):
    """The secret variable appears exactly once in the whole file (comments included) and inside a batch that only creates the login."""
    n = len(re.findall(r"\$\(" + re.escape(secret_var) + r"\)", raw))
    f = [] if n == 1 else [f"SECRET_VARIABLE_OCCURRENCES_{n}_NE_1"]
    code = strip_comments(raw)
    exact = re.compile(r"^IF NOT EXISTS \(SELECT 1 FROM sys\.server_principals WHERE name = N'\$\(\w+\)'\) "
                       r"CREATE LOGIN \[\$\(\w+\)\] WITH PASSWORD = N'\$\(" + re.escape(secret_var) + r"\)', "
                       r"DEFAULT_DATABASE = \[\$\(MIS_DB\)\], CHECK_POLICY = ON, CHECK_EXPIRATION = ON;$")
    for b in batches(code):
        if f"$({secret_var})" in b and not exact.match(norm(b)):
            f.append("SECRET_BATCH_NOT_EXACTLY_THE_GUARDED_CREATE_LOGIN")
    return f


def check_throw_codes(raw, lo, hi):
    codes = [int(c) for c in THROW.findall(strip_comments(raw))]
    f = []
    if len(codes) != len(set(codes)):
        f.append("DUPLICATE_THROW_CODE")
    f += [f"THROW_CODE_OUT_OF_RANGE:{c}" for c in codes if not lo <= c <= hi]
    return f


def check_setvar_vs_external(raw, allowed_external):
    """Every $(VAR) used in code is either :setvar-defined in the file or a documented external variable; externals are never :setvar'd."""
    code = strip_comments(raw)
    defined = set(re.findall(r"(?im)^\s*:setvar\s+(\w+)\s", code))
    used = set(VAR.findall(code))
    f = [f"UNDEFINED_VARIABLE:{v}" for v in sorted(used - defined - set(allowed_external))]
    f += [f"EXTERNAL_VARIABLE_SETVAR_OVERRIDES_CLI:{v}" for v in sorted(defined & set(allowed_external))]
    head = raw[: raw.find("*/") + 2]
    f += [f"EXTERNAL_VARIABLE_NOT_DOCUMENTED_IN_HEADER:{v}" for v in sorted(set(allowed_external) & used) if v not in head]
    return f


def positions(code, pattern):
    return [m.start() for m in re.finditer(pattern, code, flags=re.I)]


def check_preflight_before_destructive(raw, destructive_patterns, preflight_throw_range):
    """No destructive statement (matched in comment-stripped text WITH literals, because DDL is often dynamic) may appear before the LAST
    preflight THROW of the given numeric range."""
    code = strip_comments(raw)
    lo, hi = preflight_throw_range
    last_pre = max([m.start() for m in THROW.finditer(code) if lo <= int(m.group(1)) <= hi] or [-1])
    f = []
    if last_pre < 0:
        f.append("NO_PREFLIGHT_THROW_IN_RANGE")
    for pat in destructive_patterns:
        first = min(positions(code, pat) or [10 ** 9])
        if first < last_pre:
            f.append(f"DESTRUCTIVE_BEFORE_PREFLIGHT:{pat}")
    return f


def check_order(raw, sequence):
    """The patterns must first-occur in the given order in comment-stripped text."""
    code = strip_comments(raw)
    f, last = [], -1
    for pat in sequence:
        p = positions(code, pat)
        if not p:
            f.append(f"MISSING:{pat}")
            continue
        if p[0] < last:
            f.append(f"OUT_OF_ORDER:{pat}")
        last = max(last, p[0])
    return f


def check_required_fragments(raw, fragments):
    code = norm(strip_comments(raw))
    return [f"MISSING_FRAGMENT:{x}" for x in fragments if norm(x) not in code]


def check_forbidden_regex(raw, patterns, include_literals=True):
    code = strip_comments(raw)
    if not include_literals:
        code = strip_literals(code)
    return [f"FORBIDDEN:{p}" for p in patterns if re.search(p, code, flags=re.I)]
