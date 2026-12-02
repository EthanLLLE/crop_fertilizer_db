"""Read-only hybrid retrieval for an agricultural RAG or expert system."""

import argparse
import json
import math
import re
import sqlite3
import sys
from pathlib import Path


from rag_documents import iter_passages, mentioned_crop_ids, table_evidence_id

def _terms(query):
    parts = re.findall(r"[\u3400-\u9fff]+|[a-zA-Z0-9]+", query.casefold())
    return tuple(dict.fromkeys(
        term for part in parts
        for term in ([part] if len(part) <= 2 or part.isascii() else
                     [part[i:i + 2] for i in range(len(part) - 1)])
    ))


_METADATA = {
    "basis", "measurement", "application_guidance", "alternative_unit",
    "rate_basis", "application_count", "schedule_timing", "source_schedule", "threshold_raw", "amount_header_raw", "soil_grade",
    "amount_upper_bound", "split_schedule", "reported_rate_range", "allocation_discrepancy",
}


def assess_conditions(conditions, supplied):
    """Compare explicitly supplied context without inferring missing facts."""
    missing, conflicts, unassessed = [], [], []
    for key, expected in conditions.items():
        if key in {"expert_judgment", "allocation_review"}:
            unassessed.append(expected)
            continue
        if key in _METADATA:
            continue
        if key == "soil_tests":
            measurements = supplied.get(key, [])
            for test in expected:
                label = "/".join(str(test[k]) for k in ("analyte", "method", "unit") if test.get(k))
                match = next((m for m in measurements if all(
                    m.get(k) == test[k] for k in ("analyte", "method", "unit") if test.get(k)
                )), None)
                bounds = test.get("range")
                if not bounds or bounds.get("parse_status") or (
                    bounds.get("min") is None and bounds.get("max") is None
                ):
                    unassessed.append(label)
                    continue
                if match is None or (type(match.get("value")) not in (int, float) or not math.isfinite(match["value"])):
                    missing.append(label)
                    continue
                value = match["value"]
                low, high = bounds.get("min"), bounds.get("max")
                if (low is not None and (value < low or
                    (value == low and bounds.get("min_inclusive") is False))) or (
                    high is not None and (value > high or
                    (value == high and bounds.get("max_inclusive") is False))
                ):
                    conflicts.append(label)
        elif key in supplied:
            if supplied[key] != expected:
                conflicts.append(key)
        elif key in {"table_scope", "stage_scope", "amount_scope"}:
            unassessed.append(key)
        else:
            missing.append(key)
    status = ("conflict" if conflicts else "needs_context" if missing else
              "manual_check" if unassessed else "matches_supplied_context")
    return {"status": status, "missing": missing, "conflicts": conflicts,
            "unassessed": unassessed}


def assess_cultivation(item, context):
    """Evaluate only fields with known applicability semantics."""
    rule = item["rule"]
    conditions = {}
    if item["rule_type"].startswith("irrigate-") and "soil_texture" in rule:
        conditions["soil_texture"] = rule["soil_texture"]
    if "ph_lt" in rule:
        conditions["soil_tests"] = [{
            "analyte": "pH", "range": {"max": rule["ph_lt"], "max_inclusive": False},
        }]
    if item["source_field"] == "soil_adaptation" and "ph_lt" not in rule:
        ph_range = rule.get("medium_ph_range") or rule.get("ph_range")
        if "ph_min" in rule and "ph_max" in rule:
            ph_range = [rule["ph_min"], rule["ph_max"]]
        if item["rule_type"] in {"ph", "ph-by-stage"} and rule.get("unit") == "pH":
            ph_range = [rule["min"], rule["max"]]
        if ph_range:
            analyte = "介質pH" if "medium_ph_range" in rule else "pH"
            conditions["soil_tests"] = [{
                "analyte": analyte, "range": {"min": ph_range[0], "max": ph_range[1]},
            }]
            if item["rule_type"] == "ph-by-stage":
                conditions["stage"] = rule["stage"]
        ec_limit = rule.get("ec_max")
        stage_missing = False
        if "ec_lt_by_stage" in rule:
            ec_limit = rule["ec_lt_by_stage"].get(str(context.get("stage")))
            stage_missing = ec_limit is None
        if ec_limit is not None:
            conditions.setdefault("soil_tests", []).append({
                "analyte": "EC", "method": rule["ec_method"], "unit": rule["ec_unit"],
                "range": {"max": ec_limit, "max_inclusive": "ec_lt_by_stage" not in rule},
            })
        if stage_missing:
            assessment = assess_conditions(conditions, context)
            assessment["missing"].append("EC適用栽培階段")
            if assessment["status"] != "conflict":
                assessment["status"] = "needs_context"
            return assessment
    if conditions:
        return assess_conditions(conditions, context)
    return {"status": "manual_check", "missing": [], "conflicts": [],
            "unassessed": [item["rule_type"]]}


def retrieve(connection, query, *, web_id=None, nutrient=None, limit=10, context=None, evidence_ids=(), evidence_revision=None):
    """Return independent lexical and structured evidence, in stable order."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    evidence_ids = tuple(dict.fromkeys(evidence_ids))
    if len(evidence_ids) > 100 or any(
        not isinstance(key, str) or not re.fullmatch(
            r"crop-[0-9]+-(?:table|cultivation_notes|soil_adaptation|fertilization_notes)-[0-9]+", key
        ) for key in evidence_ids
    ):
        raise ValueError("provide up to 100 valid corpus evidence IDs")
    has_metadata = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rag_metadata'"
    ).fetchone()
    revision = connection.execute("SELECT corpus_revision FROM rag_metadata").fetchone()[0] if has_metadata else None
    if evidence_revision is not None and evidence_revision != revision:
        raise ValueError("External corpus revision does not match this database. Refresh the index.")
    external_rank = {key: index for index, key in enumerate(evidence_ids)}
    terms = _terms(query)
    if not terms and web_id is None and not evidence_ids:
        raise ValueError("provide a query, web_id, or evidence IDs")
    if context is not None:
        if not isinstance(context, dict):
            raise ValueError("context must be an object")
        measurements = context.get("soil_tests", [])
        if not isinstance(measurements, list) or any(not isinstance(m, dict) for m in measurements):
            raise ValueError("soil_tests must be a list of objects")
    connection.row_factory = sqlite3.Row
    entries = connection.execute(
        """SELECT web_id, crop_name, cultivation_notes, soil_adaptation,
                  fertilization_notes, source_url, review_status
           FROM handbook_entries WHERE (? IS NULL OR web_id = ?)""",
        (web_id, web_id),
    ).fetchall()
    named = mentioned_crop_ids(query, entries)
    if web_id is None and named:
        entries = [e for e in entries if e["web_id"] in named]
    evidence = []
    tables = []
    for entry in entries:
        for source in connection.execute(
            """SELECT ordinal, caption, grid_json, source
               FROM preferred_tables t JOIN handbook_entries e USING (entry_id)
               WHERE e.web_id = ? ORDER BY t.ordinal""", (entry["web_id"],),
        ):
            grid = json.loads(source["grid_json"])
            table_text = " ".join(cell for row in grid for cell in row)
            caption = (source["caption"] or "").casefold()
            table_text = table_text.casefold()
            score = sum(2 * (term in caption) + (term in table_text) for term in terms)
            tables.append({
                "evidence_id": table_evidence_id(entry["web_id"], source["ordinal"]),
                "web_id": entry["web_id"], "crop_name": entry["crop_name"],
                "source_table_ordinal": source["ordinal"], "caption": source["caption"],
                "grid": grid, "source": source["source"], "source_url": entry["source_url"],
                "entry_review_status": entry["review_status"], "score": score,
            })

    for entry in entries:
        for passage in iter_passages(entry):
            excerpt = passage["excerpt"].casefold()
            score = sum(term in excerpt for term in terms)
            if score or not terms or passage["evidence_id"] in external_rank:
                evidence.append({**passage, "score": score})
    def rank(row):
        return (external_rank.get(row["evidence_id"], len(external_rank)),
                -row["score"], row["web_id"], row["evidence_id"])

    evidence.sort(key=rank)
    tables.sort(key=rank)
    by_id = {row["evidence_id"]: row for row in evidence + tables}
    resolved = [key for key in evidence_ids if key in by_id]
    unresolved = [key for key in evidence_ids if key not in by_id]
    external_crops = [by_id[key]["web_id"] for key in resolved]
    inferred_crops = [row["web_id"] for row in
                      evidence[:limit] + [t for t in tables[:limit] if t["score"]]]
    if web_id is not None:
        crop_ids = [web_id] if entries else []
        crop_scope = "explicit_id" if crop_ids else "unknown_id"
    elif named:
        crop_ids, crop_scope = named, "mentioned_names"
    elif external_crops:
        crop_ids, crop_scope = list(dict.fromkeys(external_crops)), "external_hits"
    else:
        crop_ids = list(dict.fromkeys(inferred_crops)) if terms else []
        crop_scope = "lexical_hits" if crop_ids else "unresolved"
    evidence = [row for row in evidence if row["web_id"] in crop_ids]
    amounts, rules, rates = [], [], []
    if crop_ids:
        placeholders = ",".join("?" for _ in crop_ids)
        for row in connection.execute(
            f"""SELECT a.*, e.source_url, r.source_row_index, r.source_column_index, r.value_raw, r.notes
                FROM v_fertilizer_amounts a
                JOIN handbook_entries e ON e.web_id = a.web_id
                LEFT JOIN fertilizer_recommendations r ON r.recommendation_id = a.record_id
                WHERE a.web_id IN ({placeholders}) AND (? IS NULL OR a.nutrient = ?)
                ORDER BY a.web_id, a.record_id""", (*crop_ids, nutrient, nutrient),
        ):
            item = dict(row)
            item["conditions"] = json.loads(item.pop("conditions_json"))
            amounts.append(item)
        for row in connection.execute(
            f"""SELECT r.recommendation_id, r.web_id, r.crop_name, r.nutrient, r.stage,
                       r.value_min, r.value_max, r.unit, r.conditions_json,
                       r.value_raw, r.notes, r.verification_status, r.source_table_ordinal,
                       r.source_row_index, r.source_column_index, e.source_url
                FROM v_fertilizer_recommendations r JOIN handbook_entries e USING (web_id)
                WHERE r.web_id IN ({placeholders}) AND r.recommendation_type = 'distribution_rate'
                  AND (? IS NULL OR r.nutrient = ?)
                ORDER BY r.web_id, r.source_table_ordinal, r.source_row_index, r.source_column_index""",
            (*crop_ids, nutrient, nutrient),
        ):
            item = dict(row)
            item["conditions"] = json.loads(item.pop("conditions_json"))
            rates.append(item)
        for row in connection.execute(
            f"""SELECT r.*, e.source_url FROM v_cultivation_recommendations r
                JOIN handbook_entries e USING (web_id)
                WHERE r.web_id IN ({placeholders}) AND r.rule_type <> 'fertilizer-text'
                ORDER BY r.web_id, r.rule_id""", crop_ids,
        ):
            item = dict(row)
            item["rule"] = json.loads(item.pop("rule_json"))
            rules.append(item)
    if context is not None:
        for item in amounts + rates:
            item["condition_assessment"] = assess_conditions(item["conditions"], context)
        for item in rules:
            item["condition_assessment"] = assess_cultivation(item, context)
        priority = {"matches_supplied_context": 0, "manual_check": 1,
                    "needs_context": 2, "conflict": 3}
        for records in (amounts, rates, rules):
            records.sort(key=lambda item: priority[item["condition_assessment"]["status"]])
    for item in amounts + rates:
        ordinal = item["source_table_ordinal"]
        item["table_evidence_id"] = table_evidence_id(item["web_id"], ordinal) if ordinal is not None else None
    table_evidence = [t for t in tables if t["web_id"] in crop_ids][:limit]
    visible_tables = {table["evidence_id"] for table in table_evidence}
    cited_ids = {item["table_evidence_id"] for item in amounts + rates}
    cited_tables = [table for table in tables
                    if table["evidence_id"] in cited_ids - visible_tables]
    return {"corpus_revision": revision, "web_ids": crop_ids, "crop_scope": crop_scope, "resolved_external_ids": resolved,
            "unresolved_external_ids": unresolved,
            "text_evidence": evidence[:limit], "table_evidence": table_evidence, "additional_cited_tables": cited_tables,
            "fertilizer_amounts": amounts, "fertilizer_distribution_rates": rates,
            "cultivation_and_soil": rules}


def expert_request(connection, request):
    """Versioned interface for an LLM tool caller."""
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    allowed = {"query", "web_id", "nutrient", "context", "limit", "evidence_ids", "evidence_revision", "record_ids"}
    if request.keys() - allowed:
        raise ValueError("unknown request field")
    if "query" in request and not isinstance(request["query"], str):
        raise ValueError("query must be a string")
    for key, maximum in (("web_id", None), ("limit", 100)):
        if key in request:
            value = request[key]
            if type(value) is not int or value < 1 or (maximum is not None and value > maximum):
                raise ValueError(f"invalid {key}")
    if "nutrient" in request and (
        not isinstance(request["nutrient"], str) or not request["nutrient"].strip()
    ):
        raise ValueError("nutrient must be a nonempty string")
    if "evidence_revision" in request and (
        not isinstance(request["evidence_revision"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", request["evidence_revision"])
    ):
        raise ValueError("evidence_revision must contain 64 lowercase hexadecimal digits")
    if "context" in request:
        context = request["context"]
        if not isinstance(context, dict):
            raise ValueError("context must be an object")
        tests = context.get("soil_tests", [])
        if not isinstance(tests, list):
            raise ValueError("soil_tests must be an array")
        for test in tests:
            if (not isinstance(test, dict) or not isinstance(test.get("analyte"), str)
                    or not test["analyte"].strip() or type(test.get("value")) not in (int, float)
                    or not math.isfinite(test["value"])):
                raise ValueError("soil test requires an analyte and a finite numeric value")
            for field in ("unit", "method"):
                if field in test and (not isinstance(test[field], str) or not test[field].strip()):
                    raise ValueError(f"soil test {field} must be a nonempty string")
    if "evidence_ids" in request and (not isinstance(request["evidence_ids"], list)
            or any(not isinstance(key, str) for key in request["evidence_ids"])):
        raise ValueError("evidence_ids must be an array of strings")
    if request.get("evidence_ids") and not request.get("evidence_revision"):
        raise ValueError("evidence_revision is required when submitting external hits")
    options = dict(request)
    record_ids = options.pop("record_ids", None)
    if record_ids is not None and (
        not isinstance(record_ids, list) or not 1 <= len(record_ids) <= 100
        or any(not isinstance(key, str) or not key.strip() for key in record_ids)
        or "web_id" not in options
    ):
        raise ValueError("record_ids requires 1 to 100 record IDs and an explicit web_id")
    result = retrieve(connection, **{"query": "", "context": {}, **options})
    candidate_keys = {
        "fertilizer_amounts": "record_id",
        "fertilizer_distribution_rates": "recommendation_id",
        "cultivation_and_soil": "rule_id",
    }
    if record_ids is not None:
        requested = set(record_ids)
        found = set()
        for key, id_field in candidate_keys.items():
            result[key] = [row for row in result[key] if row[id_field] in requested]
            found.update(row[id_field] for row in result[key])
        cited = {row["table_evidence_id"]
                 for key in ("fertilizer_amounts", "fertilizer_distribution_rates")
                 for row in result[key]}
        result["additional_cited_tables"] = [
            table for table in result["additional_cited_tables"] if table["evidence_id"] in cited
        ]
        result["unresolved_record_ids"] = list(dict.fromkeys(
            key for key in record_ids if key not in found
        ))
    crop_confirmed = result["crop_scope"] in {"explicit_id", "mentioned_names"}
    result["needs_crop_confirmation"] = not crop_confirmed
    follow_up = []
    for key, id_field in candidate_keys.items():
        for candidate in result[key]:
            assessment = candidate["condition_assessment"]
            match = assessment["status"]
            if crop_confirmed and match == "needs_context":
                follow_up.append({
                    "web_id": candidate["web_id"], "record_id": candidate[id_field],
                    "kind": key, "missing": assessment["missing"],
                })
            candidate["eligible_for_expert_review"] = (
                crop_confirmed and candidate.get("verification_status") == "source_verified"
                and match == "matches_supplied_context"
                and (key == "cultivation_and_soil" or (
                    candidate.get("value_min") is not None and candidate.get("unit") is not None
                ))
            )
    coverage = []
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='structured_coverage'"
    ).fetchone():
        for web_id in result["web_ids"]:
            row = connection.execute(
                "SELECT coverage_json FROM structured_coverage WHERE web_id = ?", (web_id,)
            ).fetchone()
            if row:
                coverage.append(json.loads(row[0]))
    return {"schema_version": 1, **result, "crop_coverage": coverage,
            "candidate_follow_up": follow_up}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request-json", action="store_true", help="Read expert tool request from stdin")
    parser.add_argument("query", nargs="?", default="")
    parser.add_argument("--evidence-id", action="append", default=[], help="External corpus hit ID, in rank order")
    parser.add_argument("--evidence-revision", help="Corpus revision attached to the external hits")
    parser.add_argument("--web-id", type=int)
    parser.add_argument("--nutrient")
    parser.add_argument("--context", type=json.loads, help="JSON object with explicit field conditions")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--db", type=Path, default=Path(__file__).resolve().parents[1] /
                        "output/db/fertilizer_handbook.sqlite")
    args = parser.parse_args()
    with sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        if args.request_json:
            try:
                result = expert_request(connection, json.load(sys.stdin))
            except (ValueError, TypeError, AttributeError) as exc:
                print(json.dumps({"schema_version": 1, "error": str(exc)}, ensure_ascii=False))
                raise SystemExit(2) from None
        else:
            result = retrieve(connection, args.query, web_id=args.web_id,
                              nutrient=args.nutrient, limit=args.limit, context=args.context,
                              evidence_ids=args.evidence_id, evidence_revision=args.evidence_revision)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
