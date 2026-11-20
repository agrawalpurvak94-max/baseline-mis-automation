"""Excel process lifecycle policy (Spike 0 K-6): terminate ONLY a verified process created by the current job.
Pure decision function + a static scanner for PowerShell supervisor scripts. Neither starts, inspects or kills any process."""
import re

REASONS = ("OK", "PID_INVALID", "PREEXISTING_PROCESS", "UNKNOWN_PROCESS", "NOT_EXCEL", "STARTED_BEFORE_JOB")


def verify_kill_target(*, pid, process_name, start_time, job_start, preexisting_pids, slack_seconds=3.0):
    """(allowed, reason). All times are datetimes in the same zone. Anything unverifiable => refuse."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False, "PID_INVALID"
    if pid in set(preexisting_pids or ()):
        return False, "PREEXISTING_PROCESS"
    if process_name is None or start_time is None or job_start is None:
        return False, "UNKNOWN_PROCESS"
    name = str(process_name).strip().lower()
    if name.endswith(".exe"):
        name = name[:-4]
    if name != "excel":
        return False, "NOT_EXCEL"
    if (start_time - job_start).total_seconds() < -float(slack_seconds):
        return False, "STARTED_BEFORE_JOB"
    return True, "OK"


_BANNED = [
    (r"Stop-Process\s+(?:-Name|-ProcessName)\b", "STOP_PROCESS_BY_NAME"),
    (r"Stop-Process\s+(?!-)(?!\$)\S", "STOP_PROCESS_POSITIONAL_NAME"),
    (r"Get-Process\s+[^|\r\n]*\|\s*(?:ForEach-Object\s*\{[^}]*\}\s*\|\s*)?Stop-Process", "PIPE_GETPROCESS_TO_STOP"),
    (r"taskkill\b[^\r\n]*/IM\b", "TASKKILL_BY_IMAGE_NAME"),
    (r"\b(?:pkill|killall)\b", "KILL_BY_NAME_TOOL"),
]


def strip_comments(ps):
    return "\n".join(re.sub(r"(?<!['\"`])#.*$", "", line) for line in ps.splitlines())


def scan_powershell(text, *, required_tokens=()):
    """Findings (empty = compliant). Comments are ignored. `required_tokens` are verification markers that must be present."""
    code = strip_comments(text)
    f = [tag for pat, tag in _BANNED if re.search(pat, code, flags=re.I)]
    for m in re.finditer(r"taskkill\b[^\r\n]*", code, flags=re.I):
        if "/PID" not in m.group(0).upper():
            f.append("TASKKILL_WITHOUT_PID")
    for m in re.finditer(r"Stop-Process\b[^\r\n]*", code, flags=re.I):
        if not re.search(r"-Id\b", m.group(0)):
            f.append("STOP_PROCESS_WITHOUT_ID")
    for tok in required_tokens:
        if tok not in code:
            f.append(f"MISSING_VERIFICATION_TOKEN:{tok}")
    return sorted(set(f))
