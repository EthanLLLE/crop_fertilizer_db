"""Source-linked onion fertilizer and cultivation records."""

from structure_recommendations import _record


def build_onion_fertilizer(tables):
    return build_timed_fertilizer(
        tables, 132, "onion", "移植", (14, 28, 42)
    )


def build_timed_fertilizer(tables, web_id, crop_key, event, offsets):
    table, = [t for t in tables if t["web_id"] == web_id]
    grid = table["grid"]
    stages = ("基肥", *(f"{event}後{days}天" for days in offsets))
    if grid[0] != ["要素", "推薦量", "單位", *stages]:
        raise ValueError("Unexpected fertilizer table headers")
    nutrients = {"氮": "N", "磷酐": "P2O5", "氧化鉀": "K2O", "堆肥": "compost"}
    records = []
    for index, (name, amount, unit, *rates) in enumerate(grid[1:], 1):
        if len(rates) != len(stages) or sum(map(int, rates)) != 100:
            raise ValueError(f"Invalid fertilizer allocation for {name}")
        for column, kind, stage, raw, measure, conditions in [
            (1, "amount", "全期推薦量", amount, unit, {}),
            *((i, "distribution_rate", stage, rate, "%",
               {"event": event, "offset_days": days} if days else {})
              for i, (stage, rate, days) in enumerate(zip(stages, rates, (0, *offsets)), 3)),
        ]:
            record = _record(table, index, column, nutrients[name], kind, stage, raw, measure, conditions)
            record["recommendation_id"] = record["recommendation_id"].replace("rice-", f"{crop_key}-", 1)
            records.append(record)
    return records


def build_onion_cultivation(entries):
    entry = next(row for row in entries if row["web_id"] == 132)
    cultivation = "cultivation_notes"
    soil = "soil_adaptation"
    rules = [
        ("transplant", cultivation, "播種40–45天後定植",
         {"event": "播種", "offset_days": [40, 45]}),
        ("irrigate-sandy", cultivation, "砂質壤土定植後7–10天灌溉一次",
         {"soil_texture": "砂質壤土", "after": "定植", "interval_days": [7, 10]}),
        ("irrigate-clayey", cultivation, "黏質壤土10–15天一次",
         {"soil_texture": "黏質壤土", "after": "定植", "interval_days": [10, 15]}),
        ("stop-irrigation", cultivation, "採收前14–21天停止灌溉",
         {"event": "採收", "offset_days": [-21, -14]}),
        ("climate", cultivation, "喜充足日照及溫暖涼爽氣候",
         {"sunlight": "充足", "climate": "溫暖涼爽"}),
        ("soil", soil, "以富含有機質、疏鬆、深厚、肥沃且排水良好的砂質壤土最佳",
         {"soil_texture": "砂質壤土", "drainage": "良好"}),
        ("ph", soil, "適宜土壤pH值為6.0–7.5", {"ph_min": 6.0, "ph_max": 7.5}),
        ("liming", soil, "低於6.0時，整地時全面撒施石灰石粉或苦土石灰（白雲石粉）1.0–2.0 ton/ha，翻犁入土充分混合",
         {"ph_lt": 6.0, "stage": "整地", "choose_one": ["石灰石粉", "苦土石灰"],
          "amount_min": 1.0, "amount_max": 2.0, "unit": "ton/ha"}),
    ]
    result = []
    for kind, field, excerpt, rule in rules:
        if excerpt not in entry[field]:
            raise ValueError(f"Onion source changed for {kind}")
        result.append({
            "rule_id": f"onion-{kind}", "web_id": 132, "rule_type": kind,
            "source_field": field, "source_excerpt": excerpt, "rule": rule,
            "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
            "verification_status": "pending_source_review",
        })
    return result
