"""Classification of the Excel execution environment against the ACTUALLY validated envelope (Spike 0 closure item 9).
Pure data comparison -- it never probes the machine. A caller supplies the facts."""
import json
import pathlib

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "config" / "validated_excel_environment.json"

VALIDATED = "VALIDATED_INTERACTIVE_DESKTOP"
UNVALIDATED_BUILD = "UNVALIDATED_DIFFERENT_BUILD_OR_EDITION"
UNVALIDATED_UNATTENDED = "UNVALIDATED_UNATTENDED_OR_NON_INTERACTIVE"
UNSUPPORTED = "UNSUPPORTED_NO_DESKTOP_EXCEL"
UNKNOWN = "UNKNOWN_INSUFFICIENT_FACTS"

_NON_INTERACTIVE = {"service_session0", "scheduled_no_logon", "remote_session", "unattended", "headless"}


def load_envelope(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def classify_excel_environment(facts, envelope=None):
    """facts: os_family, os_major, session, container, excel_version, excel_build, excel_edition."""
    env = envelope or load_envelope()
    req = ("os_family", "session", "container", "excel_version", "excel_build", "excel_edition")
    if not isinstance(facts, dict) or any(facts.get(k) is None for k in req):
        return UNKNOWN
    if facts["os_family"] != "windows" or facts["container"]:
        return UNSUPPORTED
    if facts["session"] != "interactive_desktop":
        return UNVALIDATED_UNATTENDED      # any session other than the exercised interactive desktop (known non-interactive kinds or unknown ones)
    for v in env["validated"]:
        if (v["os_family"] == facts["os_family"] and v["session"] == facts["session"] and v["container"] == facts["container"]
                and v["excel_version"] == facts["excel_version"] and str(v["excel_build"]) == str(facts["excel_build"])
                and v["excel_edition"] == facts["excel_edition"] and v["os_major"] == str(facts.get("os_major"))):
            return VALIDATED
    return UNVALIDATED_BUILD


def may_run_excel(classification, *, allow_unvalidated=False):
    """The builder starts Excel only in the validated envelope; any override must be explicit and is reported as unvalidated."""
    if classification == VALIDATED:
        return True, "validated"
    if classification in (UNSUPPORTED, UNKNOWN):
        return False, classification
    return (True, "UNVALIDATED_OVERRIDE") if allow_unvalidated else (False, classification)
