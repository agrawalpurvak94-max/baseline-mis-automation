"""Static (TEXT-ONLY) checks for runner revision r2 (RAM policy change). Nothing here runs PowerShell or SQL or contacts a server.
The SQL script and the original runner are pinned and must stay byte-identical; r2 is a NEW file with its own pin."""
import hashlib
import json
import pathlib
import re

import pytest

from conftest import REPO

DIR = REPO / "sql" / "draft" / "create_db"
SQL = DIR / "CREATE_MedreichMIS_Dev_empty_database_REVIEW.sql"
OLD = DIR / "Invoke-CreateMedreichMisDev.ps1"
R2 = DIR / "Invoke-CreateMedreichMisDev_r2.ps1"
NOTE = REPO / "docs" / "sql" / "CREATE_MEDREICHMIS_DEV_RAM_POLICY_REVISION.md"
SQL_SHA = "18cf7cebae314a1f3345aa8853cf5715887a2267946b87e69d233abe15c40af9"


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8")


def strip_ps(text):
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    return re.sub(r"(?m)(^|\s)#.*$", "", text)


@pytest.mark.static
def test_r2_sql_script_and_original_runner_are_unchanged():
    assert hashlib.sha256(SQL.read_bytes()).hexdigest() == SQL_SHA
    pins = json.loads(read(REPO / "tests" / "fixtures" / "create_db_pins.json"))["files"]
    assert [k for k, v in pins.items() if hashlib.sha256((REPO / k).read_bytes()).hexdigest() != v["sha256"]] == []


@pytest.mark.static
def test_r2_is_a_new_file_with_its_own_pin():
    pin = json.loads(read(REPO / "tests" / "fixtures" / "create_db_pins_r2.json"))["files"]
    key = "sql/draft/create_db/Invoke-CreateMedreichMisDev_r2.ps1"
    assert list(pin) == [key] and hashlib.sha256(R2.read_bytes()).hexdigest() == pin[key]["sha256"]
    assert R2.read_bytes() != OLD.read_bytes() and all(b < 128 for b in R2.read_bytes())


@pytest.mark.static
def test_r2_replaces_the_fixed_3000_gate_with_a_floor_plus_advisory_policy():
    t = read(R2)
    code = strip_ps(t)
    assert "[ValidateRange(700, 1000000)][int]$RamHardFloorMb = 700" in t and "[ValidateRange(700, 1000000)][int]$RamWarnBelowMb = 2300" in t
    assert "RamMinimumMb" not in code and "3000" not in code                           # the old fixed gate is gone from the executable text
    assert "Test-RamGate $ram $RamHardFloorMb $RamWarnBelowMb 6 60" in t
    assert "level = $level" in t and "$level = 'WARN'" in t and "$level = 'FAIL'" in t
    assert "minimum {0} MB is below the hard safety floor of {1} MB" in t and "advisory level" in t


@pytest.mark.static
def test_r2_still_requires_six_samples_over_sixty_seconds_and_records_them():
    t = read(R2)
    assert "[ValidateRange(6, 100)][int]$RamSamples = 7" in t and "[ValidateRange(10, 600)][int]$RamIntervalSeconds = 10" in t
    assert "fewer than {0} samples" in t and "samples span {0:N1} s, below {1} s" in t
    assert "ram_samples.csv" in t and "ram_gate.json" in t


@pytest.mark.static
def test_r2_stops_only_below_the_floor_and_takes_a_final_sample_before_create():
    t = read(R2)
    body = t[t.index("$startUtc = (Get-Date)"):]
    assert "if (-not $gate.ok) { $status = 'STOPPED_RAM_GATE'" in body
    order = ["Test-RamGate $ram", "Read-Host -Prompt ('SQL password", "Read-Host -Prompt (\"Type exactly", "Get-QuickRamMb", "STOPPED_RAM_FLOOR_BEFORE_CREATE", "$sqlOf['CREATE']"]
    pos = [body.index(o) for o in order]
    assert pos == sorted(pos), list(zip(order, pos))
    assert body.index("if ($answer -ne $script:ConfirmPhrase)") < body.index("Get-QuickRamMb")


@pytest.mark.static
def test_r2_selftest_covers_the_busy_host_cases():
    t = read(R2)
    for needle in ("did not WARN-and-proceed at 1337 MB", "still treats 2999 MB as a problem", "rejected exactly the hard floor", "accepted a sample below the hard floor", "accepted fewer than six samples", "accepted a 30 s span"):
        assert needle in t, needle


@pytest.mark.static
def test_r2_report_is_accurate_about_the_secret_and_records_hash_and_policy():
    t = read(R2)
    assert "$secretEntered = $true" in t and "if ($secretEntered)" in t and "The run stopped BEFORE the secret prompt" in t
    assert "Runner (r2) SHA-256" in t and "$runnerHash" in t and "RAM policy: level" in t
    assert "$ErrorActionPreference = 'Continue'     # function-local" in t


@pytest.mark.static
def test_r2_keeps_every_safety_property_of_the_original():
    t = read(R2)
    code = strip_ps(t)
    assert "Read-Host -Prompt" in t and "-AsSecureString" in t and "SqlCredential" in t and ".MakeReadOnly()" in t
    banned = [r"-AsPlainText", r"ConvertFrom-SecureString", r"SecureStringToBSTR", r"PtrToString", r"NetworkCredential", r"\$env:", r"Start-Transcript", r"Out-File",
              r"Invoke-Expression", r"\biex\b", r"Remove-Item", r"-Force", r"\bdocker\s+(ps|inspect|exec|run|stop|start|restart|logs|rm|cp|compose|volume|network)\b", r"Invoke-WebRequest", r"Add-Type",
              r"DROP\s+DATABASE|DETACH|RENAME|ALTER\s+DATABASE|DELETE\s+FROM"]
    assert [p for p in banned if re.search(p, code, flags=re.I)] == []
    assert sorted(set(re.findall(r"\$sqlOf\['([A-Z_]+)'\]", t))) == ["CREATE", "PREFLIGHT", "SNAPSHOT", "VERIFY"] and t.count("$sqlOf['CREATE']") == 1
    assert "Evidence directory already exists (never overwritten)" in t and "if ($created -and $verOk -and $cmpOk) { $status = 'VERIFIED'; $exitCode = 0 }" in t
    assert "$actualHash -ne $ExpectedScriptSha256.ToLowerInvariant()" in t and "SET PARSEONLY ON" in t


@pytest.mark.static
def test_r2_revision_note_records_evidence_policy_and_unchanged_sql_hash():
    t = read(NOTE)
    assert SQL_SHA in t and "2,472" in t and "1,337" in t and "1,756" in t                # the three blocked Create runs
    assert "hard floor" in t.lower() and "700" in t and "2,300" in t and "advisory" in t.lower()
    assert "Gate 1" in t and "not executed" in t.lower()
    assert hashlib.sha256(R2.read_bytes()).hexdigest() in t
    assert not re.search("(?i)(?:pass" + "word|p" + "wd)" + r"\s*=\s*['\"][^'\"]+['\"]", t)


@pytest.mark.static
def test_r2_decision_log_and_open_questions_updated():
    dl, oq = read(REPO / "docs" / "decision-log.md"), read(REPO / "docs" / "open-questions.md")
    assert "| DL-024 |" in dl and "3,000 MB" in dl.split("| DL-024 |")[1]
    q12 = [l for l in oq.splitlines() if l.startswith("| **Q-012** |")][0]
    assert "2026-10-23" in q12 and "hard floor" in q12
