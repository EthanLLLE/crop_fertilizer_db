"""Normalize the two sweet potato tables and selected cultivation passages."""

from structure_recommendations import _interval, _record


def build_sweet_potato_fertilizer(tables):
    general, soil = sorted(
        (t for t in tables if t["web_id"] == 3), key=lambda t: t["ordinal"]
    )
    nutrients = {"氮": "N", "磷酐": "P2O5", "氧化鉀": "K2O", "堆肥": "compost"}
    records = []

    def add(table, row, column, nutrient, kind, stage, raw, unit, conditions):
        value = raw.removesuffix(" 公噸/公頃")
        record = _record(table, row, column, nutrient, kind, stage, value, unit,
                         conditions, source_raw=raw)
        record["recommendation_id"] = record["recommendation_id"].replace("rice-", "sweet-potato-", 1)
        records.append(record)

    grid = general["grid"]
    if grid[1] != ["要素", "春夏作", "秋裡作 (包含糊仔作)", "基肥", "追肥"]:
        raise ValueError("Unexpected sweet potato fertilizer table headers")
    for row, (name, spring, autumn, basal, top) in enumerate(grid[2:], 2):
        unit = "ton/ha" if name == "堆肥" else "kg/ha"
        for column, season, raw in ((1, grid[1][1], spring), (2, grid[1][2], autumn)):
            add(general, row, column, nutrients[name], "amount", "全期推薦量",
                raw, unit, {"season": season, "basis": "general"})
        for column, stage, raw in ((3, "基肥", basal), (4, "追肥", top)):
            add(general, row, column, nutrients[name], "distribution_rate", stage,
                raw, "%", {"basis": "general"})

    for row, (grade, phosphorus, phosphate, potassium, potash) in enumerate(soil["grid"][1:], 1):
        for column, analyte, threshold, nutrient, amount in (
            (2, "有效性磷", phosphorus, "P2O5", phosphate),
            (4, "有效性鉀", potassium, "K2O", potash),
        ):
            tests = [] if threshold == "--" else [{
                "analyte": analyte, "unit": "mg/kg", "range_raw": threshold,
                "range": _interval(threshold),
            }]
            add(soil, row, column, nutrient, "amount", "全期推薦量", amount, "kg/ha",
                {"basis": "soil_test_adjustment", "soil_grade": grade,
                 "soil_tests": tests, "threshold_raw": threshold})
    return records


def build_sweet_potato_cultivation(entries):
    entry = next(row for row in entries if row["web_id"] == 3)
    rules = [
        ("planting-calendar", "cultivation_notes",
         "春作2–4月、夏作5–7月、秋作8–9月，裡作或晚秋作10–11月種植",
         {"planting_months": {"春作": [2, 4], "夏作": [5, 7], "秋作": [8, 9], "裡作或晚秋作": [10, 11]}}),
        ("bed", "cultivation_notes", "施用基肥後作畦，畦面寬約30–40 cm",
         {"event": "施用基肥", "action": "作畦", "bed_width_cm": [30, 40]}),
        ("planting-method", "cultivation_notes", "一般以扦插種植", {"method": "扦插"}),
        ("rotation", "cultivation_notes", "應避免連作", {"avoid_continuous_cropping": True}),
        ("ph", "soil_adaptation", "適宜土壤pH值為5.5–7.0", {"ph_min": 5.5, "ph_max": 7.0}),
        ("soil", "soil_adaptation", "以富含有機質的砂質壤土為宜",
         {"soil_texture": "砂質壤土", "organic_matter": "富含有機質"}),
    ]
    result = []
    for kind, field, excerpt, rule in rules:
        if excerpt not in entry[field]:
            raise ValueError(f"Sweet potato source changed for {kind}")
        result.append({
            "rule_id": f"sweet-potato-{kind}", "web_id": 3, "rule_type": kind,
            "source_field": field, "source_excerpt": excerpt, "rule": rule,
            "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
            "verification_status": "pending_source_review",
        })
    return result
