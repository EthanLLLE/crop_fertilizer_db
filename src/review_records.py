"""Apply explicit expert review decisions to the exact data they reviewed."""

import hashlib
import json


def _fingerprint(payload):
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def apply_reviews(entries, tables, fertilizer, cultivation, decisions):
    """Return the review queue and reject decisions whose source or data changed."""
    entry_by_id = {row["web_id"]: row for row in entries}
    table_by_key = {(row["web_id"], row["ordinal"]): row for row in tables}
    pending = {}
    for decision in decisions:
        key = decision["record_id"]
        if key in pending or not all(
            isinstance(decision.get(field), str) and decision[field].strip()
            for field in ("fingerprint", "reviewer", "evidence_reference")
        ):
            raise ValueError(f"Invalid or duplicate review decision: {key}")
        pending[key] = decision

    queue = []
    for row in fertilizer + cultivation:
        key = row.get("recommendation_id") or row["rule_id"]
        entry = entry_by_id[row["web_id"]]
        ordinal = row.get("source_table_ordinal") or row.get("rule", {}).get("source_table_ordinal")
        table = table_by_key.get((row["web_id"], ordinal))
        source = {"url": entry["source_url"], "entry_sha256": entry["content_sha256"]}
        if table:
            source["table"] = {k: table[k] for k in ("caption", "source", "grid")}
        elif row.get("source_field") in entry:
            source["passage"] = entry[row["source_field"]]
        fingerprint = _fingerprint({
            "record": {k: v for k, v in row.items() if k != "verification_status"},
            "source": source,
        })
        decision = pending.pop(key, None)
        if decision:
            if decision["fingerprint"] != fingerprint:
                raise ValueError(f"Review decision has stale evidence: {key}")
            row["verification_status"] = "source_verified"
        queue.append({
            "record_id": key, "web_id": row["web_id"], "crop_name": entry["crop_name"],
            "source_url": entry["source_url"], "fingerprint": fingerprint,
            "verification_status": row["verification_status"], "review": decision,
            "record": row,
        })
    if pending:
        raise ValueError(f"Review decision refers to an unknown record: {next(iter(pending))}")
    return queue


def prioritize_reviews(queue, gaps, allocation_findings):
    """Put concrete source exceptions first, retaining their review fingerprints."""
    allocation_by_id = {
        key: finding for finding in allocation_findings for key in finding["record_ids"]
    }
    gap_by_id = {gap["record_id"]: gap for gap in gaps}
    result = []
    for item in queue:
        key = item["record_id"]
        conditions = item["record"].get("conditions", {})
        gap = gap_by_id.get(key)
        allocation = allocation_by_id.get(key)
        judgment = conditions.get("expert_judgment")
        if gap or allocation or judgment:
            result.append({
                "priority": 1 if gap else 2 if allocation else 3,
                "record_id": key, "web_id": item["web_id"], "crop_name": item["crop_name"],
                "source_url": item["source_url"], "fingerprint": item["fingerprint"],
                "verification_status": item["verification_status"],
                "gap": gap, "allocation_finding": allocation, "expert_judgment": judgment,
                "record": item["record"],
            })
    return sorted(result, key=lambda item: (item["priority"], item["web_id"], item["record_id"]))
