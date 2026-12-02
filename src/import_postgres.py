#!/usr/bin/env python3
"""Import the generated handbook dataset into PostgreSQL/Supabase."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path



from structure_coverage import build_explicit_conditions
from structure_batch_four import build_batch_four_cultivation, build_batch_four_fertilizer
from structure_batch_three import build_batch_three_cultivation, build_batch_three_fertilizer
from structure_batch_two import build_batch_two_cultivation, build_batch_two_fertilizer

ROOT = Path(__file__).resolve().parents[1]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


from structure_recommendations import validate_recommendation_values


def validate_local_inputs(entries, source_tables, preferred_tables, issues, recommendations, cultivation) -> None:
    if len(entries) != 127:
        raise RuntimeError(f"Expected 127 entries, found {len(entries)}")
    if len({entry["web_id"] for entry in entries}) != 127:
        raise RuntimeError("Duplicate web_id found")
    if any(
        not entry[field]
        for entry in entries
        for field in ("cultivation_notes", "soil_adaptation", "fertilization_notes")
    ):
        raise RuntimeError("At least one preferred entry has an incomplete core section")
    if len(source_tables) != 158 or len(preferred_tables) != 159 or len(issues) != 6:
        raise RuntimeError("Generated source counts do not match the validated package")
    validate_recommendation_values(recommendations)
    entry_by_id = {entry["web_id"]: entry for entry in entries}
    table_by_key = {(table["web_id"], table["ordinal"]): table for table in preferred_tables}
    for row in recommendations:
        table = table_by_key.get((row["web_id"], row["source_table_ordinal"]))
        grid = table["grid"] if table else []
        i, j = row["source_row_index"], row["source_column_index"]
        if not (0 <= i < len(grid) and 0 <= j < len(grid[i])
                and grid[i][j].strip() == row["value_raw"].strip()):
            raise RuntimeError(f"Unresolved fertilizer citation: {row['recommendation_id']}")
    for row in cultivation:
        field = row["source_field"]
        if field == "preferred_tables":
            table = table_by_key.get((row["web_id"], row["rule"]["source_table_ordinal"]))
            matches = (table and row["source_excerpt"] == table["caption"]
                       and row["rule"]["grid"] == table["grid"])
        else:
            matches = (field in {"cultivation_notes", "soil_adaptation", "fertilization_notes"}
                       and row["source_excerpt"] in entry_by_id[row["web_id"]][field])
        if not matches:
            raise RuntimeError(f"Unresolved cultivation citation: {row['rule_id']}")

    from collections import Counter

    fertilizer_counts = Counter({1: 124, 3: 26, 132: 20, 137: 16, 138: 16, 156: 12, 34: 33})
    fertilizer_counts.update(row["web_id"] for row in build_batch_two_fertilizer(preferred_tables))
    cultivation_counts = Counter({3: 6, 132: 8, 137: 5, 138: 4, 156: 4, 34: 5})
    cultivation_counts.update(row["web_id"] for row in build_batch_two_cultivation(entries))
    fertilizer_counts.update(row["web_id"] for row in build_batch_three_fertilizer(entries, preferred_tables))
    cultivation_counts.update(row["web_id"] for row in build_batch_three_cultivation(entries))
    fertilizer_counts.update(row["web_id"] for row in build_batch_four_fertilizer(entries, preferred_tables))
    cultivation_counts.update(row["web_id"] for row in build_batch_four_cultivation(entries, preferred_tables))
    cultivation_counts.update(row["web_id"] for row in build_explicit_conditions(entries))
    if Counter(row["web_id"] for row in recommendations) != fertilizer_counts:
        raise RuntimeError("Unexpected fertilizer recommendation coverage")
    if Counter(row["web_id"] for row in cultivation) != cultivation_counts:
        raise RuntimeError("Unexpected cultivation recommendation coverage")



def import_data(database_url: str) -> dict[str, int]:
    import psycopg
    from psycopg.types.json import Jsonb

    manifest = read_json(ROOT / "config/handbook_manifest.json")
    entries = read_json(ROOT / "output/data/entries.json")
    source_tables = read_json(ROOT / "output/data/tables.json")
    preferred_tables = read_json(ROOT / "output/data/preferred_tables.json")
    issues = read_json(ROOT / "output/reports/source_differences.json")
    recommendations = read_json(ROOT / "output/data/fertilizer_recommendations.json")
    cultivation = read_json(ROOT / "output/data/cultivation_recommendations.json")
    validate_local_inputs(entries, source_tables, preferred_tables, issues, recommendations, cultivation)

    schema_sql = (ROOT / "database/001_schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(database_url, connect_timeout=20) as connection:
        with connection.cursor() as cursor:
            # The schema file is controlled by this project and contains no
            # procedural blocks, so statement-by-statement execution avoids
            # driver restrictions on multi-command prepared statements.
            for statement in schema_sql.split(";"):
                if statement.strip():
                    cursor.execute(statement)
            cursor.execute(
                """TRUNCATE fertilizer.cultivation_recommendations, fertilizer.fertilizer_recommendations,
                   fertilizer.data_quality_issues,
                   fertilizer.preferred_tables, fertilizer.source_tables,
                   fertilizer.handbook_entries, fertilizer.categories,
                   fertilizer.publications RESTART IDENTITY CASCADE"""
            )

            publication = manifest["publication"]
            cursor.execute(
                """INSERT INTO fertilizer.publications
                   (title,publisher,publication_year,publication_year_roc,isbn,web_source)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (
                    publication["title"], publication["publisher"],
                    publication["publication_year"], publication["publication_year_roc"],
                    publication["isbn"], publication["web_source"],
                ),
            )

            category_ids: dict[str, int] = {}
            for category_order, category in enumerate(manifest["categories"], start=1):
                cursor.execute(
                    "INSERT INTO fertilizer.categories(name,sort_order) VALUES (%s,%s) RETURNING category_id",
                    (category["name"], category_order),
                )
                category_ids[category["name"]] = cursor.fetchone()[0]

            entry_ids: dict[int, int] = {}
            for entry in entries:
                cursor.execute(
                    """INSERT INTO fertilizer.handbook_entries
                       (web_id,category_id,entry_order,crop_name,english_name,scientific_name,
                        site_class,site_crop_class,source_url,content_text,cultivation_notes,
                        soil_adaptation,fertilization_notes,raw_html,content_sha256,review_status,
                        preferred_source,correction_applied,manual_printed_page,pdf_page)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       RETURNING entry_id""",
                    (
                        entry["web_id"], category_ids[entry["manual_category"]], entry["entry_order"],
                        entry["crop_name"], entry.get("english_name"), entry.get("scientific_name"),
                        entry["site_class"], entry["site_crop_class"], entry["source_url"],
                        entry["content_text"], entry["cultivation_notes"], entry["soil_adaptation"],
                        entry["fertilization_notes"], entry["raw_html"], entry["content_sha256"],
                        entry["review_status"], entry["preferred_source"], entry["correction_applied"],
                        entry.get("manual_printed_page"), entry.get("pdf_page"),
                    ),
                )
                entry_ids[entry["web_id"]] = cursor.fetchone()[0]

            for table in source_tables:
                cursor.execute(
                    """INSERT INTO fertilizer.source_tables
                       (entry_id,ordinal,caption,grid,raw_html) VALUES (%s,%s,%s,%s,%s)""",
                    (entry_ids[table["web_id"]], table["ordinal"], table["caption"],
                     Jsonb(table["grid"]), table["raw_html"]),
                )
            for table in preferred_tables:
                cursor.execute(
                    """INSERT INTO fertilizer.preferred_tables
                       (entry_id,ordinal,caption,grid,source) VALUES (%s,%s,%s,%s,%s)""",
                    (entry_ids[table["web_id"]], table["ordinal"], table["caption"],
                     Jsonb(table["grid"]), table["source"]),
                )
            for issue in issues:
                cursor.execute(
                    """INSERT INTO fertilizer.data_quality_issues
                       (entry_id,severity,reason,resolution,printed_page,pdf_page)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (entry_ids[issue["web_id"]], issue["severity"], issue["reason"],
                     issue["resolution"], issue["printed_page"], issue["pdf_page"]),
                )

            for row in recommendations:
                cursor.execute(
                    "SELECT table_id FROM fertilizer.preferred_tables WHERE entry_id=%s AND ordinal=%s",
                    (entry_ids[row["web_id"]], row["source_table_ordinal"]),
                )
                source_table_id = cursor.fetchone()
                if source_table_id is None:
                    raise RuntimeError(f"Missing preferred source table for {row['recommendation_id']}")
                cursor.execute(
                    """INSERT INTO fertilizer.fertilizer_recommendations
                    (recommendation_id,entry_id,source_table_id,source_row_index,source_column_index,
                     recommendation_type,nutrient,stage,value_min,value_max,value_raw,value_component_raw,unit,
                     conditions,notes,source,verification_status,value_status)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (row["recommendation_id"], entry_ids[row["web_id"]], source_table_id[0],
                     row["source_row_index"], row["source_column_index"], row["recommendation_type"],
                     row["nutrient"], row["stage"], row["value_min"], row["value_max"],
                     row["value_raw"], row["value_component_raw"], row["unit"],
                     Jsonb(row["conditions"]), row["notes"],
                     row["source"], row["verification_status"], row["value_status"]),
                )

            cursor.executemany(
                """INSERT INTO fertilizer.cultivation_recommendations
                (rule_id, web_id, rule_type, source_field, source_excerpt, rule,
                 pdf_page, printed_page, verification_status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                [(r["rule_id"], r["web_id"], r["rule_type"], r["source_field"],
                  r["source_excerpt"], Jsonb(r["rule"]), r["pdf_page"],
                  r["printed_page"], r["verification_status"]) for r in cultivation],
            )
            checks = {
                "cultivation_recommendations": (
                    "SELECT count(*) FROM fertilizer.cultivation_recommendations", len(cultivation)
                ),
                "categories": ("SELECT count(*) FROM fertilizer.categories", 12),
                "entries": ("SELECT count(*) FROM fertilizer.handbook_entries", 127),
                "source_tables": ("SELECT count(*) FROM fertilizer.source_tables", 158),
                "preferred_tables": ("SELECT count(*) FROM fertilizer.preferred_tables", 159),
                "structured_recommendations": (
                    "SELECT count(*) FROM fertilizer.fertilizer_recommendations", len(recommendations)
                ),
                "pdf_verified": (
                    "SELECT count(*) FROM fertilizer.handbook_entries WHERE review_status='pdf_verified'", 6
                ),
                "incomplete_entries": (
                    """SELECT count(*) FROM fertilizer.handbook_entries
                       WHERE cultivation_notes='' OR soil_adaptation='' OR fertilization_notes=''""", 0
                ),
            }
            result: dict[str, int] = {}
            for name, (query, expected) in checks.items():
                cursor.execute(query)
                actual = cursor.fetchone()[0]
                result[name] = actual
                if actual != expected:
                    raise RuntimeError(f"Validation failed for {name}: {actual}, expected {expected}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy handbook data to Supabase PostgreSQL")
    parser.add_argument("--database-url", help="Overrides DATABASE_URL from .env")
    parser.add_argument("--check-inputs", action="store_true", help="Validate local files without connecting")
    args = parser.parse_args()
    entries = read_json(ROOT / "output/data/entries.json")
    source_tables = read_json(ROOT / "output/data/tables.json")
    preferred_tables = read_json(ROOT / "output/data/preferred_tables.json")
    issues = read_json(ROOT / "output/reports/source_differences.json")
    recommendations = read_json(ROOT / "output/data/fertilizer_recommendations.json")
    cultivation = read_json(ROOT / "output/data/cultivation_recommendations.json")
    validate_local_inputs(entries, source_tables, preferred_tables, issues, recommendations, cultivation)
    if args.check_inputs:
        print(json.dumps({"entries": len(entries), "source_tables": len(source_tables),
                          "preferred_tables": len(preferred_tables), "issues": len(issues),
                          "cultivation_recommendations": len(cultivation),
                          "structured_recommendations": len(recommendations)}, ensure_ascii=False))
        return 0

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    database_url = args.database_url or os.getenv("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is missing. Copy .env.example to .env and fill in the Supabase URI.")
    result = import_data(database_url)
    print("Supabase import passed:", json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
