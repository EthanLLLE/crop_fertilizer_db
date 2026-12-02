"""Flag arithmetic discrepancies in comparable fertilizer allocation rows."""

from collections import defaultdict
from decimal import Decimal
import json

_STAGE_FIELDS = {
    "event", "offset_days", "rate_basis", "application_count", "expert_judgment",
    "split_schedule", "reported_rate_range", "allocation_review", "schedule_timing", "source_schedule", "allocation_discrepancy",
}


def apply_documented_application_counts(entries, recommendations):
    by_id = {entry["web_id"]: entry["fertilization_notes"] for entry in entries}
    schedules = {
        38: ("追肥 (每個月一次)", "每個月施用 1 次，共計 9 次", 9, {"interval_months": 1}),
        103: ("追肥 (共 17 次)", "之後每 7-10 天施用 1 次", 17, {"interval_days": [7, 10]}),
    }
    for item in recommendations:
        schedule = schedules.get(item["web_id"])
        if not schedule or item["recommendation_type"] != "distribution_rate" or item["value_min"] is None:
            continue
        stage, excerpt, count, timing = schedule
        if item["stage"] != stage or excerpt not in by_id[item["web_id"]]:
            continue
        item["conditions"].update(rate_basis="per_application", application_count=count,
                                  schedule_timing=timing)
        item["notes"] = "；".join(filter(None, (
            item["notes"], f"依表題與施肥段落保留每次分配率及次數。原文：{excerpt}"
        )))


    chive_schedules = {
        (1, "第一次收割前"): ("約每隔 60 天於行間施用，計 2 次", 2, 60),
        (1, "每次收割後"): ("約每隔 20 天可收穫一次，割後施用追肥，計 3 次", 3, 20),
        (2, "第一次收割前"): ("約每隔 60 天於行株間施，共計 3 次", 3, 60),
        (2, "每次收割後"): ("以後每隔 20 天施用追肥 1 次，共計 3 次", 3, 20),
    }
    for item in recommendations:
        if item["web_id"] != 105 or item["recommendation_type"] != "distribution_rate":
            continue
        conditions = item["conditions"]
        key = (item["source_table_ordinal"], conditions.get("application_period"))
        schedule = chive_schedules.get(key)
        if schedule:
            excerpt, count, interval = schedule
            if excerpt in by_id[105]:
                conditions["source_schedule"] = {
                    "topdressing_count": count, "interval_days": interval, "source_excerpt": excerpt,
                }


def audit_allocations(recommendations):
    groups = defaultdict(list)
    for item in recommendations:
        if item["recommendation_type"] != "distribution_rate":
            continue
        scope = {k: v for k, v in item["conditions"].items() if k not in _STAGE_FIELDS}
        key = (item["web_id"], item["source_table_ordinal"], item["source_row_index"],
               item["nutrient"], json.dumps(scope, ensure_ascii=False, sort_keys=True))
        groups[key].append(item)

    findings = []
    for (web_id, ordinal, row, nutrient, scope), items in groups.items():
        if len(items) < 2 or len({i["source_column_index"] for i in items}) != len(items):
            continue
        if any(i["conditions"].get("rate_basis") == "per_application"
               and i["conditions"].get("application_count") is None for i in items):
            continue
        numeric = [i for i in items if i["value_min"] is not None]
        if not numeric or any(i["value_min"] != i["value_max"] for i in numeric):
            continue
        if any(i["value_min"] is None and i["value_raw"] not in {"--", "－", "—"} for i in items):
            continue
        total = sum(Decimal(str(i["value_min"])) * (
            i["conditions"].get("application_count", 1)
            if i["conditions"].get("rate_basis") == "per_application" else 1
        ) for i in numeric)
        if abs(total - 100) <= Decimal("0.01"):
            continue
        discrepancy = {
            "reported_numeric_total": float(total),
            "difference_from_100": float(total - 100),
            "components": [
                {"stage": item["stage"], "source_column_index": item["source_column_index"],
                 "reported_value": item["value_raw"], "application_count":
                     item["conditions"].get("application_count")}
                for item in items
            ],
        }
        for item in items:
            item["conditions"]["allocation_review"] = "同一來源列已列明的百分比合計非100%，需判讀整列及附註"
            item["conditions"]["allocation_discrepancy"] = discrepancy
        schedule = next((item["conditions"]["source_schedule"] for item in items
                         if "source_schedule" in item["conditions"]), None)
        findings.append({
            "web_id": web_id, "source_table_ordinal": ordinal, "source_row_index": row,
            "nutrient": nutrient, "scope": json.loads(scope), **discrepancy,
            "record_ids": [i["recommendation_id"] for i in items],
            **({"text_schedule": schedule,
                "listed_topdressing_columns": sum(i["stage"] != "基肥" for i in items)}
               if schedule else {}),
        })
    return findings
