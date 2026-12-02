#!/usr/bin/env python3
"""Fetch and package the 127 handbook entries from MOA's TaiferCrops pages.

The list endpoint returns the complete HTML fragment for each entry, so the
scraper performs one list request rather than 127 detail-page requests.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import sqlite3
import sys
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from lxml import etree
from lxml import html as lxml_html
from allocation_review import apply_documented_application_counts, audit_allocations
from review_records import apply_reviews, prioritize_reviews
from rag_documents import corpus_revision, iter_documents
from structure_coverage import build_explicit_conditions, coverage_report
from structure_batch_four import build_batch_four_cultivation, build_batch_four_fertilizer
from structure_batch_three import build_batch_three_cultivation, build_batch_three_fertilizer
from structure_batch_two import build_batch_two_cultivation, build_batch_two_fertilizer
from structure_batch_one import build_batch_one_cultivation, build_batch_one_fertilizer
from structure_edamame import build_edamame_cultivation, build_edamame_fertilizer
from structure_sweet_potato import build_sweet_potato_cultivation, build_sweet_potato_fertilizer
from structure_onion import build_onion_cultivation, build_onion_fertilizer
from structure_recommendations import build_rice_recommendations, validate_recommendation_values


BASE_URL = "https://m.moa.gov.tw"
INDEX_URL = f"{BASE_URL}/TaiferCrops/Index"
LIST_URL = f"{BASE_URL}/TaiferCrops/IndexPost"
DETAIL_URL = f"{BASE_URL}/TaiferCrops/Detail/{{web_id}}"
USER_AGENT = "crop-fertilizer-handbook-db/0.4 (research data capture; one list request)"

SECTION_PATTERNS = {
    "cultivation": re.compile(r"[（(]一[）)]\s*栽培要點\s*[：:]?"),
    "soil_adaptation": re.compile(
        r"[（(]二[）)]\s*(?:土壤|介質|栽培介質)適應性\s*[：:]?"
    ),
    "fertilization": re.compile(r"[（(][三四][）)]\s*施肥要點\s*[：:]?"),
}


@dataclass(frozen=True)
class ManifestEntry:
    category: str
    category_order: int
    entry_order: int
    web_id: int


def normalize_space(value: str) -> str:
    value = html.unescape(value or "")
    value = value.replace("\u00a0", " ").replace("\u3000", " ")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def html_to_text(fragment: str) -> str:
    root = lxml_html.fragment_fromstring(fragment or "", create_parent="div")
    for br in root.xpath(".//br"):
        br.tail = "\n" + (br.tail or "")
    blocks: list[str] = []
    for node in root.xpath("./* | .//p | .//li | .//tr"):
        if node.tag == "tr":
            cells = [normalize_space(" ".join(cell.itertext())) for cell in node.xpath("./th|./td")]
            text_value = " | ".join(cell for cell in cells if cell)
        else:
            text_value = normalize_space(" ".join(node.itertext()))
        if text_value and (not blocks or blocks[-1] != text_value):
            blocks.append(text_value)
    if not blocks:
        return normalize_space(" ".join(root.itertext()))
    return "\n".join(blocks)


def split_sections(content_text: str) -> dict[str, str]:
    matches: dict[str, re.Match[str] | None] = {
        key: pattern.search(content_text) for key, pattern in SECTION_PATTERNS.items()
    }
    result = {key: "" for key in SECTION_PATTERNS}
    ordered = sorted(
        ((key, match) for key, match in matches.items() if match is not None),
        key=lambda item: item[1].start(),
    )
    for index, (key, match) in enumerate(ordered):
        end = ordered[index + 1][1].start() if index + 1 < len(ordered) else len(content_text)
        result[key] = normalize_space(content_text[match.end() : end])
    # Several legacy-format web records contain only fertilizer tables and no
    # cultivation/soil headings. Preserve their complete content as fertilizer
    # material instead of losing it during section normalization.
    if not result["fertilization"] and not result["cultivation"] and not result["soil_adaptation"]:
        result["fertilization"] = content_text
    return result


def expand_table(table: etree._Element) -> list[list[str]]:
    """Expand rowspan/colspan into a rectangular text grid."""
    grid: list[list[str | None]] = []
    occupied: dict[tuple[int, int], str] = {}

    for row_index, row in enumerate(table.xpath(".//tr")):
        while len(grid) <= row_index:
            grid.append([])
        col_index = 0
        cells = row.xpath("./th|./td")
        for cell in cells:
            while (row_index, col_index) in occupied:
                value = occupied[(row_index, col_index)]
                while len(grid[row_index]) <= col_index:
                    grid[row_index].append(None)
                grid[row_index][col_index] = value
                col_index += 1

            value = normalize_space(" ".join(cell.itertext()))
            rowspan = max(1, int(cell.get("rowspan", "1") or "1"))
            colspan = max(1, int(cell.get("colspan", "1") or "1"))
            for row_offset in range(rowspan):
                target_row = row_index + row_offset
                while len(grid) <= target_row:
                    grid.append([])
                for col_offset in range(colspan):
                    target_col = col_index + col_offset
                    occupied[(target_row, target_col)] = value
                    while len(grid[target_row]) <= target_col:
                        grid[target_row].append(None)
                    grid[target_row][target_col] = value
            col_index += colspan

        while (row_index, col_index) in occupied:
            value = occupied[(row_index, col_index)]
            while len(grid[row_index]) <= col_index:
                grid[row_index].append(None)
            grid[row_index][col_index] = value
            col_index += 1

    width = max((len(row) for row in grid), default=0)
    return [[cell or "" for cell in row] + [""] * (width - len(row)) for row in grid]


def extract_tables(fragment: str) -> list[dict[str, Any]]:
    root = lxml_html.fragment_fromstring(fragment or "", create_parent="div")
    result: list[dict[str, Any]] = []
    for ordinal, table in enumerate(root.xpath(".//table"), start=1):
        caption = ""
        previous = table.getprevious()
        while previous is not None:
            candidate = normalize_space(" ".join(previous.itertext()))
            if candidate:
                caption = candidate
                break
            previous = previous.getprevious()
        result.append(
            {
                "ordinal": ordinal,
                "caption": caption,
                "grid": expand_table(table),
                "raw_html": etree.tostring(table, encoding="unicode", method="html"),
            }
        )
    return result


def load_manifest(path: Path) -> tuple[dict[str, Any], list[ManifestEntry]]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    entries: list[ManifestEntry] = []
    for category_order, category in enumerate(manifest["categories"], start=1):
        for entry_order, web_id in enumerate(category["entries"], start=1):
            entries.append(
                ManifestEntry(
                    category=category["name"],
                    category_order=category_order,
                    entry_order=entry_order,
                    web_id=int(web_id),
                )
            )
    return manifest, entries


def load_corrections(path: Path) -> dict[int, dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return {int(web_id): value for web_id, value in document.get("entries", {}).items()}


def apply_correction(entry: dict[str, Any], correction: dict[str, Any]) -> dict[str, Any]:
    """Apply the curated layer without changing the preserved web HTML/text."""
    preferred = dict(entry)
    for field, value in correction.get("section_overrides", {}).items():
        preferred[field] = normalize_space(value)
    for replacement in correction.get("text_replacements", []):
        for field in ("content_text", "cultivation_notes", "soil_adaptation", "fertilization_notes"):
            preferred[field] = preferred[field].replace(replacement["from"], replacement["to"])
    preferred.update(
        {
            "english_name": correction.get("english_name", ""),
            "scientific_name": correction.get("scientific_name", ""),
            "manual_printed_page": correction.get("printed_page"),
            "pdf_page": correction.get("pdf_page"),
            "preferred_source": "pdf_verified_overlay",
            "correction_applied": True,
            "review_status": "pdf_verified",
        }
    )
    return preferred


def fetch_rows(timeout: int = 60) -> tuple[list[dict[str, Any]], str]:
    cookie_jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
    index_request = urllib.request.Request(INDEX_URL, headers={"User-Agent": USER_AGENT})
    with opener.open(index_request, timeout=timeout) as response:
        index_text = response.read().decode("utf-8")
    token_match = re.search(
        r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', index_text
    )
    if not token_match:
        raise RuntimeError("Unable to find request verification token")
    token = html.unescape(token_match.group(1))
    payload = {
        "Class": "一般作物",
        "CropsClass": "",
        "ByKeyword": "",
        "CropId": "",
        "IsFirstLoad": "True",
        "NowPage": "1",
        "SortAction": "DESC",
        "SortField": "ID",
        "PageSize": "200",
        "QueryAll": "QueryAll",
    }
    encoded_payload = urllib.parse.urlencode(payload).encode("utf-8")
    list_request = urllib.request.Request(
        LIST_URL,
        data=encoded_payload,
        headers={
            "User-Agent": USER_AGENT,
            "RequestVerificationToken": token,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        },
        method="POST",
    )
    with opener.open(list_request, timeout=timeout) as response:
        raw_text = response.read().decode("utf-8")
    data = json.loads(raw_text)
    rows = data.get("rows") or []
    if not isinstance(rows, list):
        raise RuntimeError("Unexpected list response")
    return rows, raw_text


def read_snapshot(path: Path) -> tuple[list[dict[str, Any]], str]:
    raw_text = path.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    rows = data.get("rows") or []
    return rows, raw_text


def write_csv(path: Path, rows: Iterable[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def build_database(
    path: Path,
    publication: dict[str, Any],
    entries: list[dict[str, Any]],
    source_tables: list[dict[str, Any]],
    preferred_tables: list[dict[str, Any]],
    recommendations: list[dict[str, Any]],
    cultivation: list[dict[str, Any]],
    issues: list[dict[str, Any]],
    fetched_at: str,
    rag_revision: str,
) -> None:
    if path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE publications (
            publication_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            publisher TEXT,
            publication_year INTEGER,
            publication_year_roc INTEGER,
            isbn TEXT,
            web_source TEXT,
            fetched_at TEXT NOT NULL
        );
        CREATE TABLE categories (
            category_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL UNIQUE
        );
        CREATE TABLE handbook_entries (
            entry_id INTEGER PRIMARY KEY,
            web_id INTEGER NOT NULL UNIQUE,
            category_id INTEGER NOT NULL REFERENCES categories(category_id),
            entry_order INTEGER NOT NULL,
            crop_name TEXT NOT NULL,
            english_name TEXT,
            scientific_name TEXT,
            site_class TEXT,
            site_crop_class TEXT,
            source_url TEXT NOT NULL,
            content_text TEXT NOT NULL,
            cultivation_notes TEXT,
            soil_adaptation TEXT,
            fertilization_notes TEXT,
            raw_html TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'web_extracted',
            preferred_source TEXT NOT NULL DEFAULT 'official_web',
            correction_applied INTEGER NOT NULL DEFAULT 0,
            manual_printed_page INTEGER,
            pdf_page INTEGER,
            UNIQUE(category_id, entry_order)
        );
        CREATE TABLE source_tables (
            table_id INTEGER PRIMARY KEY,
            entry_id INTEGER NOT NULL REFERENCES handbook_entries(entry_id),
            ordinal INTEGER NOT NULL,
            caption TEXT,
            grid_json TEXT NOT NULL,
            raw_html TEXT NOT NULL,
            UNIQUE(entry_id, ordinal)
        );
        CREATE TABLE preferred_tables (
            table_id INTEGER PRIMARY KEY,
            entry_id INTEGER NOT NULL REFERENCES handbook_entries(entry_id),
            ordinal INTEGER NOT NULL,
            caption TEXT,
            grid_json TEXT NOT NULL,
            source TEXT NOT NULL,
            UNIQUE(entry_id, ordinal)
        );
        CREATE TABLE data_quality_issues (
            issue_id INTEGER PRIMARY KEY,
            entry_id INTEGER NOT NULL REFERENCES handbook_entries(entry_id),
            severity TEXT NOT NULL,
            reason TEXT NOT NULL,
            resolution TEXT NOT NULL,
            printed_page INTEGER,
            pdf_page INTEGER
        );
        CREATE TABLE fertilizer_recommendations (
            recommendation_id TEXT PRIMARY KEY,
            entry_id INTEGER NOT NULL REFERENCES handbook_entries(entry_id),
            source_table_id INTEGER NOT NULL REFERENCES preferred_tables(table_id),
            source_row_index INTEGER NOT NULL,
            source_column_index INTEGER NOT NULL,
            recommendation_type TEXT NOT NULL,
            nutrient TEXT NOT NULL,
            stage TEXT NOT NULL,
            value_min REAL,
            value_max REAL,
            value_raw TEXT NOT NULL,
            value_component_raw TEXT NOT NULL,
            unit TEXT,
            conditions_json TEXT NOT NULL,
            notes TEXT NOT NULL,
            source TEXT NOT NULL,
            verification_status TEXT NOT NULL,
            value_status TEXT NOT NULL
        );
        CREATE INDEX idx_recommendations_crop_nutrient
            ON fertilizer_recommendations(entry_id, nutrient, recommendation_type);
        CREATE VIEW v_fertilizer_recommendations AS
        SELECT r.*, e.web_id, e.crop_name, t.ordinal AS source_table_ordinal,
               t.caption AS source_table_caption
        FROM fertilizer_recommendations r
        JOIN handbook_entries e ON e.entry_id = r.entry_id
        JOIN preferred_tables t ON t.table_id = r.source_table_id;
        CREATE TABLE cultivation_recommendations (
            rule_id TEXT PRIMARY KEY,
            web_id INTEGER NOT NULL REFERENCES handbook_entries(web_id),
            rule_type TEXT NOT NULL,
            source_field TEXT NOT NULL,
            source_excerpt TEXT NOT NULL,
            rule_json TEXT NOT NULL,
            pdf_page INTEGER,
            printed_page INTEGER,
            verification_status TEXT NOT NULL
        );
        CREATE VIEW v_cultivation_recommendations AS
        SELECT r.*, e.crop_name FROM cultivation_recommendations r
        JOIN handbook_entries e USING (web_id);
        CREATE VIEW v_fertilizer_amounts AS
        SELECT recommendation_id AS record_id, web_id, crop_name, nutrient, stage,
               value_min, value_max, unit, conditions_json, source_table_ordinal,
               NULL AS source_field, NULL AS source_excerpt, verification_status
        FROM v_fertilizer_recommendations WHERE recommendation_type = 'amount'
        UNION ALL
        SELECT r.rule_id || '-' || n.key, r.web_id, r.crop_name, n.key, '全期推薦量',
               json_extract(n.value, '$[0]'), json_extract(n.value, '$[1]'),
               json_extract(r.rule_json, '$.unit'),
               json_remove(r.rule_json, '$.amounts', '$.concentrations', '$.unit'), NULL,
               r.source_field, r.source_excerpt, r.verification_status
        FROM v_cultivation_recommendations r
        JOIN json_each(COALESCE(json_extract(r.rule_json, '$.amounts'),
                               json_extract(r.rule_json, '$.concentrations'))) n
        WHERE r.rule_type = 'fertilizer-text';
        CREATE VIRTUAL TABLE entry_search USING fts5(
            crop_name,
            cultivation_notes,
            soil_adaptation,
            fertilization_notes,
            content='handbook_entries',
            content_rowid='entry_id'
        );
        CREATE TRIGGER handbook_entries_ai AFTER INSERT ON handbook_entries BEGIN
            INSERT INTO entry_search(rowid, crop_name, cultivation_notes, soil_adaptation, fertilization_notes)
            VALUES (new.entry_id, new.crop_name, new.cultivation_notes, new.soil_adaptation, new.fertilization_notes);
        END;
        CREATE VIEW v_crop_overview AS
        SELECT e.entry_id, e.web_id, c.name AS category, e.entry_order,
               e.crop_name, e.cultivation_notes, e.soil_adaptation,
               e.fertilization_notes, e.source_url, e.review_status,
               e.preferred_source, e.correction_applied,
               e.manual_printed_page, e.pdf_page
        FROM handbook_entries e
        JOIN categories c ON c.category_id = e.category_id;
        """
    )
    connection.execute(
        """INSERT INTO publications
        (publication_id,title,publisher,publication_year,publication_year_roc,isbn,web_source,fetched_at)
        VALUES (1,?,?,?,?,?,?,?)""",
        (
            publication.get("title"),
            publication.get("publisher"),
            publication.get("publication_year"),
            publication.get("publication_year_roc"),
            publication.get("isbn"),
            publication.get("web_source"),
            fetched_at,
        ),
    )
    categories = sorted({(e["category_order"], e["manual_category"]) for e in entries})
    for category_id, (sort_order, name) in enumerate(categories, start=1):
        connection.execute(
            "INSERT INTO categories(category_id,name,sort_order) VALUES (?,?,?)",
            (category_id, name, sort_order),
        )
    category_ids = {
        row[0]: row[1]
        for row in connection.execute("SELECT name,category_id FROM categories")
    }
    for entry_id, entry in enumerate(entries, start=1):
        connection.execute(
            """INSERT INTO handbook_entries
            (entry_id,web_id,category_id,entry_order,crop_name,english_name,scientific_name,
             site_class,site_crop_class,
             source_url,content_text,cultivation_notes,soil_adaptation,fertilization_notes,
             raw_html,content_sha256,review_status,preferred_source,correction_applied,
             manual_printed_page,pdf_page)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                entry_id,
                entry["web_id"],
                category_ids[entry["manual_category"]],
                entry["entry_order"],
                entry["crop_name"],
                entry["english_name"],
                entry["scientific_name"],
                entry["site_class"],
                entry["site_crop_class"],
                entry["source_url"],
                entry["content_text"],
                entry["cultivation_notes"],
                entry["soil_adaptation"],
                entry["fertilization_notes"],
                entry["raw_html"],
                entry["content_sha256"],
                entry["review_status"],
                entry["preferred_source"],
                int(entry["correction_applied"]),
                entry["manual_printed_page"],
                entry["pdf_page"],
            ),
        )
        entry["entry_id"] = entry_id
    entry_id_by_web_id = {entry["web_id"]: entry["entry_id"] for entry in entries}
    for table_id, table in enumerate(source_tables, start=1):
        connection.execute(
            """INSERT INTO source_tables
            (table_id,entry_id,ordinal,caption,grid_json,raw_html)
            VALUES (?,?,?,?,?,?)""",
            (
                table_id,
                entry_id_by_web_id[table["web_id"]],
                table["ordinal"],
                table["caption"],
                json.dumps(table["grid"], ensure_ascii=False),
                table["raw_html"],
            ),
        )
    for table_id, table in enumerate(preferred_tables, start=1):
        connection.execute(
            """INSERT INTO preferred_tables
            (table_id,entry_id,ordinal,caption,grid_json,source)
            VALUES (?,?,?,?,?,?)""",
            (
                table_id,
                entry_id_by_web_id[table["web_id"]],
                table["ordinal"],
                table["caption"],
                json.dumps(table["grid"], ensure_ascii=False),
                table["source"],
            ),
        )
    preferred_table_ids = {
        (table["web_id"], table["ordinal"]): table_id
        for table_id, table in enumerate(preferred_tables, start=1)
    }
    for recommendation in recommendations:
        connection.execute(
            """INSERT INTO fertilizer_recommendations
            (recommendation_id,entry_id,source_table_id,source_row_index,source_column_index,
             recommendation_type,nutrient,stage,value_min,value_max,value_raw,value_component_raw,unit,
             conditions_json,notes,source,verification_status,value_status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (recommendation["recommendation_id"], entry_id_by_web_id[recommendation["web_id"]],
             preferred_table_ids[(recommendation["web_id"], recommendation["source_table_ordinal"])],
             recommendation["source_row_index"], recommendation["source_column_index"],
             recommendation["recommendation_type"], recommendation["nutrient"],
             recommendation["stage"], recommendation["value_min"], recommendation["value_max"],
             recommendation["value_raw"], recommendation["value_component_raw"], recommendation["unit"],
             json.dumps(recommendation["conditions"], ensure_ascii=False), recommendation["notes"],
             recommendation["source"], recommendation["verification_status"],
             recommendation["value_status"]),
        )
    for issue_id, issue in enumerate(issues, start=1):
        connection.execute(
            """INSERT INTO data_quality_issues
            (issue_id,entry_id,severity,reason,resolution,printed_page,pdf_page)
            VALUES (?,?,?,?,?,?,?)""",
            (
                issue_id,
                entry_id_by_web_id[issue["web_id"]],
                issue["severity"],
                issue["reason"],
                issue["resolution"],
                issue["printed_page"],
                issue["pdf_page"],
            ),
        )
    connection.executemany(
        "INSERT INTO cultivation_recommendations VALUES (?,?,?,?,?,?,?,?,?)",
        [(r["rule_id"], r["web_id"], r["rule_type"], r["source_field"], r["source_excerpt"],
          json.dumps(r["rule"], ensure_ascii=False), r["pdf_page"], r["printed_page"],
          r["verification_status"]) for r in cultivation],
    )
    connection.execute("INSERT INTO entry_search(entry_search) VALUES ('rebuild')")
    coverage, _ = coverage_report(entries, recommendations, cultivation)
    connection.execute(
        "CREATE TABLE structured_coverage (web_id INTEGER PRIMARY KEY, coverage_json TEXT NOT NULL)"
    )
    connection.executemany(
        "INSERT INTO structured_coverage VALUES (?, ?)",
        [(row["web_id"], json.dumps(row, ensure_ascii=False)) for row in coverage],
    )
    connection.execute("CREATE TABLE rag_metadata (corpus_revision TEXT NOT NULL)")
    connection.execute("INSERT INTO rag_metadata VALUES (?)", (rag_revision,))
    connection.commit()
    connection.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=Path("config/handbook_manifest.json"))
    parser.add_argument("--corrections", type=Path, default=Path("config/manual_corrections.json"))
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--snapshot", type=Path, help="Use an existing IndexPost JSON snapshot")
    parser.add_argument("--review-decisions", type=Path, help="JSON array of expert review decisions")
    args = parser.parse_args()

    manifest, manifest_entries = load_manifest(args.manifest)
    corrections = load_corrections(args.corrections)
    if len(manifest_entries) != 127:
        raise RuntimeError(f"Manifest contains {len(manifest_entries)} entries, expected 127")
    if len({entry.web_id for entry in manifest_entries}) != 127:
        raise RuntimeError("Manifest contains duplicate web IDs")

    if args.snapshot:
        rows, raw_response = read_snapshot(args.snapshot)
        source_mode = f"snapshot:{args.snapshot}"
    else:
        rows, raw_response = fetch_rows()
        source_mode = "live"
    fetched_at = datetime.now(timezone.utc).isoformat()
    rows_by_id = {int(row["ID"]): row for row in rows}
    missing_ids = [entry.web_id for entry in manifest_entries if entry.web_id not in rows_by_id]
    if missing_ids:
        raise RuntimeError(f"Missing web IDs: {missing_ids}")

    processed_entries: list[dict[str, Any]] = []
    all_tables: list[dict[str, Any]] = []
    source_section_failures: list[int] = []
    for entry in manifest_entries:
        row = rows_by_id[entry.web_id]
        raw_html = row.get("Content") or ""
        content_text = html_to_text(raw_html)
        sections = split_sections(content_text)
        if not all(sections.values()):
            source_section_failures.append(entry.web_id)
        tables = extract_tables(raw_html)
        for table in tables:
            table.update({"web_id": entry.web_id, "crop_name": row.get("CropsName", "")})
            all_tables.append(table)
        preferred_entry = {
                "web_id": entry.web_id,
                "manual_category": entry.category,
                "category_order": entry.category_order,
                "entry_order": entry.entry_order,
                "crop_name": normalize_space(row.get("CropsName", "")),
                "site_class": normalize_space(row.get("Class", "")),
                "site_crop_class": normalize_space(row.get("CropsClass", "")),
                "source_url": DETAIL_URL.format(web_id=entry.web_id),
                "content_text": content_text,
                "cultivation_notes": sections["cultivation"],
                "soil_adaptation": sections["soil_adaptation"],
                "fertilization_notes": sections["fertilization"],
                "raw_html": raw_html,
                "content_sha256": hashlib.sha256(raw_html.encode("utf-8")).hexdigest(),
                "review_status": "web_extracted",
                "preferred_source": "official_web",
                "correction_applied": False,
                "english_name": "",
                "scientific_name": "",
                "manual_printed_page": None,
                "pdf_page": None,
                "table_count": len(tables),
            }
        if entry.web_id in corrections:
            preferred_entry = apply_correction(preferred_entry, corrections[entry.web_id])
        processed_entries.append(preferred_entry)

    preferred_tables = [dict(table, source="official_web") for table in all_tables]
    for web_id, correction in corrections.items():
        overrides = correction.get("table_overrides") or []
        if overrides:
            preferred_tables = [table for table in preferred_tables if table["web_id"] != web_id]
            crop_name = rows_by_id[web_id].get("CropsName", "")
            for table in overrides:
                preferred_tables.append(
                    dict(table, web_id=web_id, crop_name=crop_name, source="pdf_verified_overlay")
                )
    preferred_tables.sort(key=lambda table: (table["web_id"], table["ordinal"]))
    recommendations = build_rice_recommendations(preferred_tables) + build_onion_fertilizer(preferred_tables)
    recommendations.extend(build_sweet_potato_fertilizer(preferred_tables))
    recommendations.extend(build_edamame_fertilizer(preferred_tables))
    cultivation = build_onion_cultivation(processed_entries)
    cultivation.extend(build_sweet_potato_cultivation(processed_entries))
    cultivation.extend(build_edamame_cultivation(processed_entries))
    recommendations.extend(build_batch_one_fertilizer(preferred_tables, processed_entries))
    cultivation.extend(build_batch_one_cultivation(processed_entries))
    recommendations.extend(build_batch_two_fertilizer(preferred_tables))
    cultivation.extend(build_batch_two_cultivation(processed_entries))
    recommendations.extend(build_batch_three_fertilizer(processed_entries, preferred_tables))
    cultivation.extend(build_batch_three_cultivation(processed_entries))
    recommendations.extend(build_batch_four_fertilizer(processed_entries, preferred_tables))
    cultivation.extend(build_batch_four_cultivation(processed_entries, preferred_tables))
    cultivation.extend(build_explicit_conditions(processed_entries))
    validate_recommendation_values(recommendations)
    apply_documented_application_counts(processed_entries, recommendations)
    allocation_findings = audit_allocations(recommendations)
    decisions = (json.loads(args.review_decisions.read_text(encoding="utf-8"))
                 if args.review_decisions else [])
    review_queue = apply_reviews(processed_entries, preferred_tables, recommendations, cultivation, decisions)
    coverage, gaps = coverage_report(processed_entries, recommendations, cultivation)
    issues = [
        {
            "web_id": web_id,
            "crop_name": rows_by_id[web_id].get("CropsName", ""),
            "severity": correction["severity"],
            "reason": correction["reason"],
            "resolution": "已套用純文字版補齊並以PDF頁面核對；原始網頁HTML仍保留。",
            "printed_page": correction["printed_page"],
            "pdf_page": correction["pdf_page"],
        }
        for web_id, correction in sorted(corrections.items())
    ]

    output = args.output
    (output / "raw").mkdir(parents=True, exist_ok=True)
    (output / "data").mkdir(parents=True, exist_ok=True)
    (output / "db").mkdir(parents=True, exist_ok=True)
    (output / "reports").mkdir(parents=True, exist_ok=True)
    (output / "raw" / "taifer_indexpost_general_crops.json").write_text(
        raw_response, encoding="utf-8"
    )
    (output / "data" / "entries.json").write_text(
        json.dumps(processed_entries, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "data" / "tables.json").write_text(
        json.dumps(all_tables, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "data" / "preferred_tables.json").write_text(
        json.dumps(preferred_tables, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "data" / "fertilizer_recommendations.json").write_text(
        json.dumps(recommendations, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "reports" / "source_differences.json").write_text(
        json.dumps(issues, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_csv(
        output / "data" / "entries.csv",
        processed_entries,
        [
            "web_id", "manual_category", "category_order", "entry_order", "crop_name",
            "english_name", "scientific_name", "site_class", "site_crop_class",
            "source_url", "cultivation_notes",
            "soil_adaptation", "fertilization_notes", "review_status", "table_count",
            "preferred_source", "correction_applied", "manual_printed_page", "pdf_page",
            "content_sha256",
        ],
    )
    selected_ids = {entry.web_id for entry in manifest_entries}
    excluded_rows = [
        {
            "web_id": int(row["ID"]),
            "site_class": normalize_space(row.get("Class", "")),
            "site_crop_class": normalize_space(row.get("CropsClass", "")),
            "crop_name": normalize_space(row.get("CropsName", "")),
            "reason": "not selected by the 127-entry edition-7 table-of-contents manifest",
        }
        for row in rows
        if int(row["ID"]) not in selected_ids
    ]
    write_csv(
        output / "data" / "excluded_site_entries.csv",
        excluded_rows,
        ["web_id", "site_class", "site_crop_class", "crop_name", "reason"],
    )
    table_rows = [
        {
            "web_id": table["web_id"],
            "crop_name": table["crop_name"],
            "ordinal": table["ordinal"],
            "caption": table["caption"],
            "grid_json": json.dumps(table["grid"], ensure_ascii=False),
        }
        for table in all_tables
    ]
    write_csv(
        output / "data" / "tables.csv",
        table_rows,
        ["web_id", "crop_name", "ordinal", "caption", "grid_json"],
    )
    preferred_table_rows = [
        {
            "web_id": table["web_id"], "crop_name": table["crop_name"],
            "ordinal": table["ordinal"], "caption": table["caption"],
            "grid_json": json.dumps(table["grid"], ensure_ascii=False),
            "source": table["source"],
        }
        for table in preferred_tables
    ]
    write_csv(
        output / "data" / "preferred_tables.csv", preferred_table_rows,
        ["web_id", "crop_name", "ordinal", "caption", "grid_json", "source"],
    )
    recommendation_rows = [
        {**row, "conditions_json": json.dumps(row["conditions"], ensure_ascii=False)}
        for row in recommendations
    ]
    write_csv(
        output / "data" / "fertilizer_recommendations.csv", recommendation_rows,
        ["recommendation_id", "web_id", "crop_name", "source_table_ordinal",
         "source_table_caption", "source_row_index", "source_column_index",
         "recommendation_type", "nutrient", "stage", "value_min", "value_max",
         "value_raw", "value_component_raw", "unit", "conditions_json", "notes", "source",
         "verification_status", "value_status"],
    )
    write_csv(
        output / "reports" / "source_differences.csv", issues,
        ["web_id", "crop_name", "severity", "reason", "resolution", "printed_page", "pdf_page"],
    )
    (output / "data" / "cultivation_recommendations.json").write_text(
        json.dumps(cultivation, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_csv(
        output / "data" / "cultivation_recommendations.csv",
        [{**row, "rule": json.dumps(row["rule"], ensure_ascii=False)} for row in cultivation],
        list(cultivation[0]),
    )
    (output / "reports" / "allocation_review.json").write_text(
        json.dumps(allocation_findings, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name, rows in (("structured_coverage", coverage), ("fertilizer_gaps", gaps)):
        (output / "reports" / f"{name}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        write_csv(output / "reports" / f"{name}.csv", rows, list(rows[0]))

    with (output / "reports" / "expert_review_queue.jsonl").open("w", encoding="utf-8") as handle:
        for item in review_queue:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    priorities = prioritize_reviews(review_queue, gaps, allocation_findings)
    with (output / "reports" / "expert_review_priority.jsonl").open("w", encoding="utf-8") as handle:
        for item in priorities:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    documents = list(iter_documents(processed_entries, preferred_tables))
    rag_revision = corpus_revision(documents)
    with (output / "data" / "rag_documents.jsonl").open("w", encoding="utf-8") as handle:
        for document in documents:
            handle.write(json.dumps({**document, "corpus_revision": rag_revision},
                                    ensure_ascii=False) + "\n")

    build_database(
        output / "db" / "fertilizer_handbook.sqlite",
        manifest["publication"],
        processed_entries,
        all_tables,
        preferred_tables,
        recommendations,
        cultivation,
        issues,
        fetched_at,
        rag_revision,
    )

    category_counts: dict[str, int] = {}
    for entry in processed_entries:
        category_counts[entry["manual_category"]] = category_counts.get(entry["manual_category"], 0) + 1
    preferred_section_failures = [
        entry["web_id"] for entry in processed_entries
        if not all(entry[key] for key in ("cultivation_notes", "soil_adaptation", "fertilization_notes"))
    ]
    report = {
        "rag_corpus_revision": rag_revision,
        "status": "passed" if not preferred_section_failures else "needs_review",
        "fetched_at": fetched_at,
        "source_mode": source_mode,
        "site_general_crop_count": len(rows),
        "selected_handbook_entry_count": len(processed_entries),
        "excluded_site_entry_count": len(excluded_rows),
        "category_count": len(category_counts),
        "category_counts": category_counts,
        "table_count": len(all_tables),
        "preferred_table_count": len(preferred_tables),
        "structured_recommendation_count": len(recommendations),
        "cultivation_recommendation_count": len(cultivation),
        "structured_recommendation_pilot": "水稻、洋蔥、甘藷、毛豆及第一至四批",
        "pdf_verified_entry_count": len(corrections),
        "source_entries_without_all_three_sections": [
            {
                "web_id": web_id,
                "crop_name": rows_by_id[web_id].get("CropsName", ""),
                "reason": "official web record uses a legacy fertilizer-only format",
            }
            for web_id in source_section_failures
        ],
        "preferred_entries_without_all_three_sections": preferred_section_failures,
        "data_quality_issue_count": len(issues),
        "notes": [
            "All raw web HTML and source tables are preserved unchanged.",
            "Six targeted records carry a PDF-verified overlay; the other 121 remain web_extracted.",
            "PDF-verified preferred tables replace conflicting web tables for IDs 138, 132 and 137.",
        ],
    }
    (output / "reports" / "validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not missing_ids else 1


if __name__ == "__main__":
    sys.exit(main())
