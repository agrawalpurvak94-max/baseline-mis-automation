"""Checks for runner revision r3 (current-size differences are warnings; every other comparison stays strict).
Two kinds of test live here and are labelled:
  recorded_evidence - assertions over the hash-pinned report produced by RUNNING the runner's own offline -Mode SelfTest, which executes the real
                      PowerShell comparison functions (Compare-Snapshots / Compare-FileRows) on 41 controlled before/after fixtures and structural
                      (AST) flow checks. No SQL connection was involved. The report is bound to the runner by SHA-256: if the runner changes, these
                      tests fail until the evidence is regenerated.
  static            - text checks of the r3 source and notes.
Nothing here runs PowerShell, SQL, Docker or a network call, and nothing here validates T-SQL."""
import hashlib
import json
import pathlib
import re

import pytest

from conftest import REPO, ROOT, resolve_root_path

DIR = REPO / "sql" / "draft" / "create_db"
SQL = DIR / "CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql"
R3 = DIR / "Invoke-CreateMedreichMisDev_r3.ps1"
NOTE = REPO / "docs" / "sql" / "CREATE_MEDREICHMIS_DEV_RUNNER_R3_SIZE_WARNING_REVISION.md"
SQL_SHA = "18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9"
POINTER = REPO / "tests" / "fixtures" / "create_db_r3_offline_evidence.json"


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8-sig")             # PowerShell writes evidence files with a UTF-8 BOM


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


def strip_ps(text):
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    return re.sub(r"(?m)(^|\s)#.*$", "", text)


def as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


@pytest.fixture(scope="module")
def pointer():
    return json.loads(read(POINTER))


@pytest.fixture(scope="module")
def report(pointer):
    key = [k for k in pointer["files"] if k.endswith("selftest_report.json")]
    assert len(key) == 1
    return json.loads(read(resolve_root_path(key[0])))


@pytest.fixture(scope="module")
def scenarios(report):
    return {s["name"]: s for s in report["scenarios"]}


# ---- protected items ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_r3_protected_files_are_unchanged():
    assert sha(SQL) == SQL_SHA
    for pins in ("create_db_pins.json", "create_db_pins_r2.json"):
        data = json.loads(read(REPO / "tests" / "fixtures" / pins))["files"]
        assert [k for k, v in data.items() if sha(REPO / k) != v["sha256"]] == [], pins


@pytest.mark.static
def test_r3_is_a_new_pinned_file_and_ascii():
    pin = json.loads(read(REPO / "tests" / "fixtures" / "create_db_pins_r3.json"))["files"]
    key = "sql/draft/create_db/Invoke-CreateMedreichMisDev_r3.ps1"
    assert list(pin) == [key] and sha(R3) == pin[key]["sha256"]
    assert all(b < 128 for b in R3.read_bytes())
    assert R3.read_bytes() != (DIR / "Invoke-CreateMedreichMisDev_r2.ps1").read_bytes()


# ---- recorded evidence: the evidence is bound to this runner and is intact -----------------------------------------------------------------
@pytest.mark.recorded_evidence
def test_r3_offline_evidence_files_are_intact_and_bound_to_the_current_runner(pointer, report):
    assert pointer["runner_sha256"] == sha(R3) == report["runner_sha256"]
    for rel, want in pointer["files"].items():
        assert sha(resolve_root_path(rel)) == want, rel
    assert report["script_sha256_expected"] == report["script_sha256_actual"] == SQL_SHA
    assert report["overall_pass"] is True and as_list(report["failures"]) == []


# ---- recorded evidence: size growth is a warning, everything else fails --------------------------------------------------------------------
@pytest.mark.recorded_evidence
def test_r3_no_size_change_passes_with_no_warnings(scenarios):
    s = scenarios["S01_no_change"]
    assert s["actual_fail"] is False and s["actual_warnings"] == 0 and s["pass"] is True


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("name,prefix,delta", [("S02_inventory_data_file_grows", "C05", "delta=+8192"), ("S03_inventory_log_file_grows", "C05", "delta=+8192"),
                                               ("S04_tempdb_file_grows", "C02w", "delta=+1024"), ("S05_master_file_grows", "C02w", "delta=+256"),
                                               ("S06_msdb_log_file_grows", "C02w", "delta=+64"), ("S08_inventory_file_shrinks_signed_delta", "C05", "delta=-1000")])
def test_r3_size_change_alone_is_a_recorded_warning_not_a_failure(scenarios, name, prefix, delta):
    s = scenarios[name]
    assert s["actual_fail"] is False and as_list(s["failing_checks"]) == []
    assert s["actual_warnings"] == 1 and s["pass"] is True
    details = as_list(s["warning_details"])
    assert len(details) == 1 and details[0].startswith(prefix) and delta in details[0] and "before=" in details[0] and "after=" in details[0]


@pytest.mark.recorded_evidence
def test_r3_several_simultaneous_size_changes_are_all_recorded(scenarios):
    s = scenarios["S07_inventory_data_log_and_tempdb_all_grow"]
    assert s["actual_fail"] is False and s["actual_warnings"] == 3
    assert sorted(d.split(" ")[0] for d in as_list(s["warning_details"])) == ["C02w_current_size_warning", "C05_inventory_file_current_size", "C05_inventory_file_current_size"]


FAIL_SCENARIOS = {
    "S10_inventory_file_path_changes": ("C03", "C02"), "S11_tempdb_file_path_changes": ("C02",),
    "S12_inventory_max_size_changes": ("C04", "C02"), "S15_other_database_max_size_changes": ("C02",),
    "S13_inventory_growth_setting_changes": ("C04", "C02"), "S14_inventory_percent_growth_changes": ("C04", "C02"),
    "S16_inventory_file_type_changes": ("C02",), "S17_inventory_file_state_changes": ("C02",), "S18_tempdb_file_state_changes": ("C02",),
    "S19_inventory_database_state_changes": ("C06", "C01"), "S20_inventory_recovery_model_changes": ("C07", "C01"),
    "S21_inventory_access_mode_changes": ("C01",), "S22_inventory_becomes_read_only": ("C01",), "S23_other_database_recovery_changes": ("C01",),
    "S24_inventory_compatibility_level_changes": ("C01",),
    "S25_server_configuration_value_changes": ("C08",), "S26_server_configuration_row_added": ("C08",),
    "S27_login_added": ("C09",), "S28_login_disabled_flag_changes": ("C09",), "S29_login_removed": ("C09",),
    "S30_unexpected_additional_database": ("C01", "C10"), "S31_existing_database_missing": ("C01", "C10"), "S32_inventory_database_missing": ("C06", "C07", "C01"),
    "S33_unexpected_additional_inventory_file": ("C02",), "S34_inventory_file_missing": ("C02", "C03", "C05"),
    "S35_unexpected_additional_tempdb_file": ("C02",), "S36_tempdb_file_missing": ("C02",), "S37_file_identity_changes_logical_name": ("C02",),
    "S38_size_property_missing_cannot_be_verified": ("C02",), "S39_size_value_not_numeric": ("C02",), "S40_new_database_not_created": ("C10",),
}


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("name", sorted(FAIL_SCENARIOS))
def test_r3_every_non_size_difference_still_fails_the_comparison(scenarios, name):
    s = scenarios[name]
    assert s["actual_fail"] is True and s["pass"] is True
    failing = as_list(s["failing_checks"])
    for prefix in FAIL_SCENARIOS[name]:
        assert any(f.startswith(prefix) for f in failing), (name, prefix, failing)


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("name,prefix", [("S09_size_warning_does_not_conceal_a_failed_check", "C02"), ("S41_inventory_size_grows_and_login_added_still_fails", "C09")])
def test_r3_a_size_warning_never_conceals_a_failed_check(scenarios, name, prefix):
    s = scenarios[name]
    assert s["actual_fail"] is True and s["actual_warnings"] == 1                              # both the failure AND the warning are recorded
    assert any(f.startswith(prefix) for f in as_list(s["failing_checks"]))


@pytest.mark.recorded_evidence
def test_r3_the_scenario_matrix_covers_every_required_case(scenarios):
    required = ["S01", "S02", "S03", "S04", "S10", "S12", "S13", "S16", "S17", "S19", "S20", "S21", "S22", "S25", "S27", "S30", "S31", "S33", "S34", "S35", "S36"]
    names = sorted(scenarios)
    for r in required:
        assert any(n.startswith(r + "_") for n in names), r
    assert len(names) >= 41 and all(s["pass"] is True for s in scenarios.values())


@pytest.mark.recorded_evidence
def test_r3_flow_checks_prove_the_gates_precede_create(report):
    flow = {f["name"]: f["pass"] for f in report["flow_checks"]}
    for key in ("F00_", "F01_", "F02_", "F03_script_hash", "F04_ram_safety_floor", "F05_syntax", "F06_failed_preflight", "F07_instance_identity", "F08_typed_confirmation",
                "F09_final_ram_floor", "F10_PreflightOnly", "F11_script_hash_gate_precedes", "F12_ram_safety_floor_precedes", "F13_no_command"):
        hits = [n for n in flow if n.startswith(key)]
        assert len(hits) == 1 and flow[hits[0]] is True, key
    assert len(flow) == 14


@pytest.mark.recorded_evidence
def test_r3_negative_controls_detected_broken_copies(pointer):
    key = [k for k in pointer["files"] if k.endswith("negative_controls.txt")][0]
    text = read(resolve_root_path(key))
    assert text.count("detected=True") == 6 and "detected=False" not in text
    for nc in ("NC1_size_property_name_changed_so_size_fails_again", "NC2_C02_stops_comparing_non_size_properties", "NC3_confirmation_reverted_to_case_insensitive_ne",
               "NC4_confirmation_plain_cne_only", "NC5_confirmation_ordinal_ignore_case", "NC6_confirmation_trims_input"):
        assert nc in text, nc


# ---- recorded evidence: the typed confirmation is exact (the SelfTest evaluates the runner's own condition) ----------------------------------
@pytest.mark.recorded_evidence
def test_r3_exact_confirmation_phrase_is_accepted(report):
    kc = {k["name"]: k for k in report["confirmation_cases"]}
    exact = kc["K02_exact phrase"]
    assert exact["expect_accept"] is True and exact["accepted"] is True and exact["pass"] is True
    assert exact["input"] == " ".join(f"{ord(c):04X}" for c in "CREATE MedreichMIS_Dev")
    assert [k for k in kc.values() if k["accepted"] is True and k["expect_accept"] is not None] == [exact]          # nothing else is accepted
    assert kc["K00_exactly_one_typed_confirmation_condition_found"]["pass"] is True and kc["K01_configured_phrase_is_exactly_the_required_phrase"]["pass"] is True


@pytest.mark.recorded_evidence
@pytest.mark.parametrize("fragment", ["all lowercase", "all uppercase", "title case", "lowercase verb only", "lowercase name only", "one letter case-flipped",
                                      "leading space", "trailing space", "leading and trailing spaces", "leading tab", "trailing tab", "trailing line feed",
                                      "trailing carriage return + line feed", "double space between words", "no space between words", "underscore instead of space",
                                      "underscore missing in name", "extra trailing word", "extra trailing character", "wrapped in single quotes", "verb only",
                                      "database name only", "truncated name", "yes", "y", "empty string", "null (no input)", "whitespace only",
                                      "non-breaking space instead of space", "zero-width space inserted", "soft hyphen inserted", "zero-width joiner inserted",
                                      "NUL character appended", "byte-order mark prefixed", "combining accent appended", "Greek capital iota in MIS",
                                      "Turkish dotted capital I in MIS", "Cyrillic capital E in CREATE"])
def test_r3_every_altered_confirmation_phrase_is_rejected(report, fragment):
    hits = [k for k in report["confirmation_cases"] if k["name"].split("_", 1)[1] == fragment]
    assert len(hits) == 1, fragment
    assert hits[0]["expect_accept"] is False and hits[0]["accepted"] is False and hits[0]["pass"] is True


@pytest.mark.recorded_evidence
def test_r3_confirmation_evidence_shows_why_plain_cne_was_not_enough(report):
    weak = sorted(k["name"].split("_", 1)[1] for k in report["confirmation_cases"] if k.get("plain_cne_would_reject") is False and k["expect_accept"] is False)
    assert weak == ["NUL character appended", "byte-order mark prefixed", "soft hyphen inserted", "zero-width joiner inserted"]
    assert len(report["confirmation_cases"]) == 41 and all(k["pass"] is True for k in report["confirmation_cases"])


@pytest.mark.recorded_evidence
def test_r3_wrong_script_hash_stops_before_any_sample_prompt_or_connection(pointer):
    rep = [k for k in pointer["files"] if k.endswith("report.md")][0]
    log = [k for k in pointer["files"] if k.endswith("run_log.txt")][0]
    r = read(resolve_root_path(rep))
    lg = read(resolve_root_path(log))
    assert "Status: **STOPPED_ERROR**" in r and "The run stopped BEFORE the secret prompt" in r and "no SQL connection was made" in r
    assert "Stopping before any connection" in lg and "Collecting" not in lg and "RAM" not in lg and "SQL password" not in lg and "PREFLIGHT" not in lg
    assert f"Runner (r3) SHA-256: {sha(R3)}" in r.replace("﻿", "")


# ---- static: r3 source ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_r3_only_the_current_size_property_is_excluded_from_the_file_comparison():
    t = read(R3)
    code = strip_ps(t)
    assert "Compare-FileRows $Before['FILES'] $After['FILES'] $NewDb 'size_pages'" in code
    assert code.count("-eq $SizeProperty") == 1                                          # one special case, nothing else is skipped
    assert "[string]$pb.Value -cne [string]$pa.Value" in code                           # every other property: case-sensitive inequality is a failure
    for strict in ("missing after", "new after", "present only", "duplicate key"):
        assert strict in code


@pytest.mark.static
def test_r3_comparison_check_names_and_levels_are_present():
    code = strip_ps(read(R3))
    for name in ("C01_other_databases_unchanged", "C02_all_other_database_files_unchanged_except_current_size", "C02w_current_size_warning", "C03_inventory_file_path", "C04_inventory_file_max_and_growth",
                 "C05_inventory_file_current_size", "C06_inventory_state_online_and_unchanged", "C07_inventory_recovery_full_and_unchanged", "C08_server_configuration_unchanged",
                 "C09_no_login_created_or_changed", "C10_exactly_one_new_database"):
        assert name in code, name
    assert "$level = 'WARN'" in code and "'WARN'" in code
    assert "if ($created -and $verOk -and $cmpOk) { $status = 'VERIFIED'; $exitCode = 0 }" in code          # status logic unchanged: any FAIL still blocks VERIFIED
    assert "$cmpOk = (@($compare | Where-Object { -not $_.ok }).Count -eq 0)" in code


@pytest.mark.static
def test_r3_warnings_are_logged_and_reported_explicitly():
    code = strip_ps(read(R3))
    assert "Write-Log ('SIZE WARNING: ' + $wm)" in code and "$warnings += $wm" in code
    assert "Comparison summary: {0} FAIL, {1} WARN" in code and "A warning never hides a FAIL" in code
    assert "elseif ($c.level -eq 'WARN') { 'WARN' }" in code and "foreach ($w in $warnings)" in code


@pytest.mark.static
def test_r3_keeps_every_r2_and_original_safety_control():
    t = read(R3)
    code = strip_ps(t)
    assert "[ValidateRange(700, 1000000)][int]$RamHardFloorMb = 700" in t and "[ValidateRange(700, 1000000)][int]$RamWarnBelowMb = 2300" in t
    assert "[ValidateRange(6, 100)][int]$RamSamples = 7" in t and "Test-RamGate $ram $RamHardFloorMb $RamWarnBelowMb 6 60" in code
    assert "STOPPED_RAM_FLOOR_BEFORE_CREATE" in code and "Get-QuickRamMb" in code
    assert "$actualHash -ne $ExpectedScriptSha256.ToLowerInvariant()" in code and "SET PARSEONLY ON" in code
    assert "if (-not [string]::Equals($answer, $script:ConfirmPhrase, [System.StringComparison]::Ordinal)) { $status = 'ABORTED_BY_OWNER'; throw 'Confirmation text did not match; aborted without changes.' }" in code
    assert "$script:ConfirmPhrase = 'CREATE MedreichMIS_Dev'" in code and "$answer -ne $script:ConfirmPhrase" not in code
    assert "Type exactly '{0}' to proceed (anything else aborts without changes)" in code           # prompt text preserved
    assert sorted(set(re.findall(r"\$sqlOf\['([A-Z_]+)'\]", code))) == ["CREATE", "PREFLIGHT", "SNAPSHOT", "VERIFY"] and code.count("$sqlOf['CREATE']") == 1
    assert "Evidence directory already exists (never overwritten)" in code and "Read-Host -Prompt" in code and "-AsSecureString" in code and ".MakeReadOnly()" in code
    banned = [r"-AsPlainText", r"ConvertFrom-SecureString", r"SecureStringToBSTR", r"NetworkCredential", r"\$env:", r"Start-Transcript", r"Out-File", r"Invoke-Expression", r"Remove-Item", r"-Force",
              r"\bdocker\s+(ps|inspect|exec|run|stop|start|restart|logs|rm|cp|compose|volume|network)\b", r"\bDROP\s+DATABASE\b|\bDETACH\b|\bALTER\s+DATABASE\b|\bDELETE\s+FROM\b"]
    scanned = code.replace("$forbiddenWords = 'DROP|DETACH|RENAME|ALTER DATABASE'", "")        # the offline flow check's own word list is not a command
    assert [p for p in banned if re.search(p, scanned, flags=re.I)] == []


@pytest.mark.static
def test_r3_selftest_report_is_never_overwritten_and_is_optional():
    code = strip_ps(read(R3))
    assert "SelfTest report already exists (never overwritten)" in code and "[string]$SelfTestReportPath = ''" in code


# ---- static: documentation ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.static
def test_r3_revision_note_states_hash_changes_unchanged_controls_limitations():
    t = read(NOTE)
    assert sha(R3) in t and SQL_SHA in t and "not executed" in t.lower()
    for needle in ("Unchanged safety controls", "Remaining limitations", "C02", "C05", "warning", "size_pages", "Exact typed confirmation", "ordinal", "d3d5f08c62725757acf99dd04ee8667889cbe9e2dc53871951baee41c053a7f8", "Invoke-CreateMedreichMisDev_r3.ps1"):
        assert needle in t, needle
    assert not re.search("(?i)(?:pass" + "word|p" + "wd)" + r"\s*=\s*['\"][^'\"]+['\"]", t)


@pytest.mark.static
def test_r3_decision_log_entry_exists_and_changes_no_gate():
    dl = read(REPO / "docs" / "decision-log.md")
    row = dl.split("| DL-025 |")[1].split("\n")[0]
    assert "r3" in row and "size" in row.lower()
    assert "not executed" in row.lower() and "Gate 1" in row
    row26 = dl.split("| DL-026 |")[1].split("\n")[0]
    assert sha(R3) in row26 and "Ordinal" in row26 and "not executed" in row26.lower() and "Gate 1" in row26
