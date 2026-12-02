#!/usr/bin/env python3
"""Import the generated handbook dataset into PostgreSQL/Supabase."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path



ROOT = Path(__file__).resolve().parents[1]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate_local_inputs(entries, source_tables, preferred_tables, issues) -> None:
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


def import_data(database_url: str) -> dict[str, int]:
    import psycopg
    from psycopg.types.json import Jsonb

    manifest = read_json(ROOT / "config/handbook_manifest.json")
    entries = read_json(ROOT / "output/data/entries.json")
    source_tables = read_json(ROOT / "output/data/tables.json")
    preferred_tables = read_json(ROOT / "output/data/preferred_tables.json")
    issues = read_json(ROOT / "output/reports/source_differences.json")
    validate_local_inputs(entries, source_tables, preferred_tables, issues)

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
                """TRUNCATE fertilizer.data_quality_issues,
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

            checks = {
                "categories": ("SELECT count(*) FROM fertilizer.categories", 12),
                "entries": ("SELECT count(*) FROM fertilizer.handbook_entries", 127),
                "source_tables": ("SELECT count(*) FROM fertilizer.source_tables", 158),
                "preferred_tables": ("SELECT count(*) FROM fertilizer.preferred_tables", 159),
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
    validate_local_inputs(entries, source_tables, preferred_tables, issues)
    if args.check_inputs:
        print("Local inputs passed: 127 entries, 158 source tables, 159 preferred tables, 6 issues")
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
