"""Structured fertilizer and cultivation data for the first expansion batch."""

from structure_onion import build_timed_fertilizer
from structure_recommendations import _record

CROPS = {138: "jicama", 156: "sweet-sorghum", 34: "sweet-persimmon"}
NUTRIENTS = ("N", "P2O5", "K2O", "compost")


def build_batch_one_fertilizer(tables, entries):
    result = build_timed_fertilizer(tables, 138, CROPS[138], "發芽", (30, 50))
    by_key = {(t["web_id"], t["ordinal"]): t for t in tables}

    def add(table, row, col, nutrient, kind, stage, unit, conditions, notes=""):
        raw = table["grid"][row][col]
        record = _record(table, row, col, nutrient, kind, stage,
                         raw.removesuffix(" 公噸/公頃"), unit, conditions, notes,
                         source_raw=raw)
        record["recommendation_id"] = record["recommendation_id"].replace(
            "rice-", CROPS[table["web_id"]] + "-", 1
        )
        result.append(record)

    table = by_key[156, 1]
    grid = table["grid"]
    if grid[1][2:] != ["基肥", "追肥 (播種後 25-30 天)"] or [row[0] for row in grid[2:]] != ["氮", "磷酐", "氧化鉀", "堆肥"]:
        raise ValueError("Unexpected sweet sorghum table layout")
    for row, nutrient in enumerate(NUTRIENTS, 2):
        add(table, row, 1, nutrient, "amount", "全期推薦量",
            "ton/ha" if nutrient == "compost" else "kg/ha", {})
        add(table, row, 2, nutrient, "distribution_rate", "基肥", "%", {})
        add(table, row, 3, nutrient, "distribution_rate", "追肥", "%",
            {"event": "播種", "offset_days": [25, 30]})

    entry = next(e for e in entries if e["web_id"] == 34)
    table = by_key[34, 1]
    if ("克/株/年" not in entry["raw_html"] or "20-30公斤" not in table["caption"]
            or table["grid"][0] != ["樹 齡", "氮 素", "磷 酐", "氧化鉀"]):
        raise ValueError("Unexpected sweet persimmon amount table")
    for row, cells in enumerate(table["grid"][1:], 1):
        for col, nutrient in enumerate(NUTRIENTS[:3], 1):
            add(table, row, col, nutrient, "amount", "全年推薦量", "g/tree/year",
                {"tree_age_raw": cells[0], "compost_kg_per_tree": [20, 30]},
                "單位取自網頁原始 HTML 的三要素推薦量表前標題")
    table = by_key[34, 2]
    if [row[0] for row in table["grid"][1:]] != ["氮 肥", "磷 肥", "鉀 肥", "堆 肥"]:
        raise ValueError("Unexpected sweet persimmon allocation table")
    for row, nutrient in enumerate(NUTRIENTS, 1):
        for col, stage in enumerate(table["grid"][0][1:], 1):
            add(table, row, col, nutrient, "distribution_rate", stage, "%", {})
    return result


def build_batch_one_cultivation(entries):
    specs = {
        138: [
            ("sowing", "cultivation_notes", "6–10月為播種期，適溫25–30°C",
             {"months": [6, 10], "temperature_c": [25, 30]}),
            ("root-growth", "cultivation_notes", "肉質根膨大適溫20–25°C",
             {"temperature_c": [20, 25]}),
            ("soil", "soil_adaptation", "土層深厚、排水良好且保水保肥力強的砂壤土",
             {"soil_texture": "砂壤土", "drainage": "良好", "soil_depth": "深厚"}),
            ("topdressing", "fertilization_notes", "在植株旁約15 cm處條施",
             {"method": "條施", "distance_cm": 15, "approximate": True}),
        ],
        156: [
            ("growing-period", "cultivation_notes", "於 2-10 月生產，生長期約 3 個月",
             {"production_months": [2, 10], "duration_months_approx": 3}),
            ("ph", "soil_adaptation", "適宜土壤 pH 值為 5.5-8.5",
             {"ph_min": 5.5, "ph_max": 8.5}),
            ("compost-adjustment", "fertilization_notes", "若施用堆肥 10-20 公噸/公頃，則基肥氮量可減施 30-50%",
             {"compost_ton_per_ha": [10, 20], "basal_nitrogen_reduction_percent": [30, 50]}),
            ("ratoon", "fertilization_notes", "於刈割後 10 天內條施與追肥等量氮鉀肥",
             {"condition": "宿根栽培", "after": "刈割", "within_days": 10,
              "method": "條施", "amount_reference": "氮鉀追肥等量"}),
        ],
        34: [
            ("sunlight", "cultivation_notes", "至少1,400小時以上", {"hours_min": 1400}),
            ("temperature", "cultivation_notes", "果實成長期平均溫度宜18–19°C，脫澀期宜21–23°C；成熟期日夜溫差宜在9°C以上",
             {"fruit_growth_c": [18, 19], "deastringency_c": [21, 23],
              "ripening_day_night_difference_c_min": 9}),
            ("irrigation", "cultivation_notes", "生育期間土壤不宜缺水，果園應設置灌溉系統",
             {"stage": "生育期", "irrigation_system": True}),
            ("soil", "soil_adaptation", "適宜土壤pH值為5.5–6.8",
             {"ph_min": 5.5, "ph_max": 6.8}),
            ("dormancy", "soil_adaptation", "需要低溫休眠", {"condition": "低溫休眠"}),
        ],
    }
    result = []
    for entry in entries:
        web_id = entry["web_id"]
        for kind, field, excerpt, rule in specs.get(web_id, ()):
            if excerpt not in entry[field]:
                raise ValueError(f"Source changed for {web_id}: {kind}")
            result.append({
                "rule_id": f"{CROPS[web_id]}-{kind}", "web_id": web_id,
                "rule_type": kind, "source_field": field, "source_excerpt": excerpt,
                "rule": rule, "pdf_page": entry["pdf_page"],
                "printed_page": entry["manual_printed_page"],
                "verification_status": "pending_source_review",
            })
    return result
