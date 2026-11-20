"""Expected pivot contracts for the synthetic Spike 0 workbook (baseline: 299 source rows, 20 leaf groupings)."""
SRC = "'Current month PL'!R5C1:R304C26"
UNITS = ["1410", "1120", "1130", "1150", "1460", "1700", "1715", "1799", "1000", "1010", "1900", "1910", "1170", "1180", "1510"]

CONTRACT = {
    "PT_Mapping_Func": dict(sheet="Mapping ", source=SRC, record_count=299, row_fields=["Main grouping ", "Grouping "],
                            data_fields=["Sum of SGNA ", "Sum of Manfacturing ", "Sum of R & D", "Sum of TBL  "], page_fields=[],
                            range1="A4:F26", range2="A4:F26"),
    "PT_Mapping_TBL": dict(sheet="Mapping ", source=SRC, record_count=299, row_fields=["Main grouping ", "Grouping "],
                           data_fields=["Sum of TBL  "], page_fields=[], range1="H2:J24", range2="H2:J24"),
    "PT_Plant_Units": dict(sheet="Plant wise income and exp pivot", source=SRC, record_count=299, row_fields=["Grouping "],
                           data_fields=[f"Sum of {u}" for u in UNITS], page_fields=["Main grouping "], range1="A3:P25", range2="A1:P25"),
}


def facts_by_name(job_result, which="pivots_after"):
    return {p["name"]: p for p in job_result["steps"][which]}


def as_list(dump_entry):
    """PowerShell serialises a single-cell dump as an object, not a list."""
    return [dump_entry] if isinstance(dump_entry, dict) else dump_entry
