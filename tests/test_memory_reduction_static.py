"""DL-035 memory reduction, static guards: the builder image runs ONE gunicorn worker with a bounded allocator; the deployment script records the container limits
(builder 1 GiB / file service 128 MiB, no swap) and mounts secrets from files only; the staging tables use the measured compression (export dump PAGE, typed lines ROW,
small tables PAGE) and V0009 / V0010 contain no logic."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rd = lambda *p: open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_builder_image_one_worker_and_bounded_allocator():
    d = rd("services", "mis_workbook_builder", "Dockerfile.mis")
    assert "--workers 1" in d and "--workers 2" not in d and "MALLOC_ARENA_MAX=2" in d and "mis_app:app" in d


def test_deploy_script_limits_and_no_secret_values():
    s = rd("deploy", "Start-MisServices.ps1")
    assert "--memory 1g --memory-swap 1g" in s and "--memory 128m --memory-swap 128m" in s and "--max-old-space-size=48" in s
    code = re.sub(r"<#.*?#>", "", s, flags=re.S)
    assert "medreich-workbook-builder:mis-v3" in s and "docker network" not in code
    for m in re.findall(r"-v \"([^\"]+)\"", s):
        assert not m.startswith("${Secrets}") or m.endswith(":ro"), m
    assert "mis_fas_api_key.txt" in s and "mis_wbb_api_key.txt" in s and "fas_api_key.txt" not in s.replace("mis_fas_api_key.txt", "")
    for forbidden in ("medreich-file-service-v3", "medreich-workbook-builder-ih", "medreich-sqlserver", "docker rm -f n8n", "docker stop"):
        assert forbidden not in code, forbidden
    assert sorted(re.findall(r"--name (\S+)", code)) == ["medreich-mis-file-service", "medreich-mis-workbook-builder"]      # only the two MIS containers are created
    assert "foreach ($n in 'medreich-mis-file-service', 'medreich-mis-workbook-builder') { docker rm -f $n" in code        # ... and only those are removed


def _compression(sql):
    return dict((m.group(1), m.group(2)) for m in re.finditer(r"ALTER TABLE ([\w.]+) REBUILD PARTITION = ALL WITH \(DATA_COMPRESSION = (\w+)\)", sql))


def test_final_compression_settings():
    final = {}
    for f in ("V0009__page_compression_staging_and_calc.sql", "V0010__compression_refinement_row_for_typed_lines.sql"):
        final.update(_compression(rd("sql", "migrations", f)))
    assert final["stg.sap_export_row"] == "PAGE" and final["stg.sap_fbl3n_line"] == "ROW" and final["stg.sap_ke5z_line"] == "ROW"
    for t in ("stg.raw_tb_line", "calc.sap_aggregate", "calc.sap_source_selection", "calc.raw_tb_enriched", "calc.raw_tb_enriched_pc"):
        assert final[t] == "PAGE", t


def test_compression_migrations_are_pure_storage_changes():
    for f in ("V0009__page_compression_staging_and_calc.sql", "V0010__compression_refinement_row_for_typed_lines.sql"):
        code = re.sub(r"--[^\n]*", "", rd("sql", "migrations", f))
        stmts = [s.strip() for s in re.split(r"(?im)^\s*GO\s*$", code) if s.strip()]
        assert stmts and all(re.fullmatch(r"ALTER TABLE [\w.]+ REBUILD PARTITION = ALL WITH \(DATA_COMPRESSION = (PAGE|ROW)\);", s) for s in stmts), f
        assert len(stmts) == len(re.findall(r"(?i)\bALTER TABLE\b", code))                   # one table per batch (capped log)
