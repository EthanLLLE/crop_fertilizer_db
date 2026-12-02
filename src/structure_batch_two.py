"""Normalize batch two tables, preserving distinct amounts and allocation rates."""

import re

from structure_recommendations import _interval, _record

CROP_IDS = (21, 106, 131, 128, 110, 153, 143, 60, 65, 66, 62, 42,
            61, 63, 64, 155, 140, 67, 154)
NUTRIENTS = {"氮": "N", "磷酐": "P2O5", "氧化鉀": "K2O", "堆肥": "compost"}


def build_batch_two_fertilizer(tables):
    result = []
    by_crop = {web_id: [] for web_id in CROP_IDS}
    for table in tables:
        if table["web_id"] in by_crop:
            by_crop[table["web_id"]].append(table)

    def add(table, row, col, nutrient, stage, value, unit="kg/ha",
            conditions=None, variant=""):
        raw = table["grid"][row][col]
        value = re.sub(r"\s*(公斤|公噸)/公頃$", "", value)
        kind = "distribution_rate" if unit == "%" else "amount"
        record = _record(table, row, col, nutrient, kind, stage, value, unit,
                         conditions or {}, source_raw=raw)
        record["recommendation_id"] = record["recommendation_id"].replace(
            "rice-", f"crop-{table['web_id']}-", 1
        ) + variant
        if record["value_status"] != "specified" and value not in ("--", "－"):
            raise ValueError(f"Unparsed source cell: {record['recommendation_id']}, {value}")
        result.append(record)

    for web_id, crop_tables in by_crop.items():
        if web_id == 61:
            continue
        table, = crop_tables
        grid = table["grid"]
        header_rows = 2 if grid[1][0] == "要素" else 1
        rate = "%" if "%" in grid[0][2] else "kg/ha"
        for row, cells in enumerate(grid[header_rows:], header_rows):
            name, amount, *allocations = cells
            nutrient = NUTRIENTS[name]
            unit = "ton/ha" if nutrient == "compost" else "kg/ha"
            variants = [("", amount, {})]
            if web_id == 154 and name == "氮":
                variety, amount = amount.split("：")
                variants = [("", amount, {"variety": variety})]
            if web_id == 143 and name == "氮":
                match = re.fullmatch(r"(\S+) \(接種根瘤菌，可減為(\S+)\)", amount)
                variants = [("", match[1], {"basis": "general"}),
                            ("-inoculated", match[2], {"inoculated": True})]
            if web_id == 60 and name == "氮":
                if cells[2:] != [
                    "1.春作: 0 2.夏秋作: 35",
                    "1.春作: 播種後20及40天各施 50% 2.夏秋作(不整地): 播種後20天施用30%，開花期施用35%",
                ] or amount != "1.春作: 20 2.夏作: 0-20 3.秋作: 40-60 (接種根瘤菌: 0-10)":
                    raise ValueError("Unexpected soybean nitrogen conditions")
                variants = [
                    ("-spring", "20", {"season": "春作"}),
                    ("-summer", "0-20", {"season": "夏作"}),
                    ("-autumn", "40-60", {"season": "秋作"}),
                    ("-inoculated", "0-10", {"inoculated": True}),
                ]
                for suffix, value, condition in variants:
                    if value not in amount:
                        raise ValueError("Unexpected soybean amount")
                    add(table, row, 1, nutrient, "全期推薦量", value, unit, condition, suffix)
                for col, stage, value, season, extra, suffix in (
                    (2, "基肥", "0", "春作", {}, "-spring"),
                    (2, "基肥", "35", "夏秋作", {}, "-summer-autumn"),
                    (3, "播種後20天", "50", "春作", {"offset_days": 20}, "-spring-20"),
                    (3, "播種後40天", "50", "春作", {"offset_days": 40}, "-spring-40"),
                    (3, "播種後20天", "30", "夏秋作", {"offset_days": 20, "tillage": "不整地"}, "-summer-autumn-20"),
                    (3, "開花期", "35", "夏秋作", {"tillage": "不整地"}, "-summer-autumn-flowering"),
                ):
                    add(table, row, col, nutrient, stage, value, "%", {"season": season, **extra}, suffix)
                continue
            if web_id == 42 and name == "氧化鉀":
                for index, (value, season) in enumerate(re.findall(r"(\S+) \((秋作|春作)\)", amount)):
                    suffix = f"-season-{index}"
                    condition = {"season": season}
                    add(table, row, 1, nutrient, "全期推薦量", value, unit, condition, suffix)
                    for col, raw in enumerate(allocations, 2):
                        add(table, row, col, nutrient, grid[1][col], raw.split()[index],
                            "kg/ha", condition, suffix)
                continue
            for suffix, value, condition in variants:
                add(table, row, 1, nutrient, "全期推薦量", value, unit, condition, suffix)
            allocation_conditions = variants[0][2] if web_id == 154 else {}
            for col, value in enumerate(allocations, 2):
                stage = grid[header_rows - 1][col] if header_rows == 2 else "基肥"
                add(table, row, col, nutrient, stage, value, "%" if rate == "%" else unit,
                    allocation_conditions)

    corn = {table["ordinal"]: table for table in by_crop[61]}
    for row, (label, value) in enumerate(corn[1]["grid"][1:], 1):
        add(corn[1], row, 1, "N", "全期推薦量", value, conditions={"crop_condition": label})
    for ordinal, nutrient, analyte, method in (
        (2, "P2O5", "有效性磷", "白雷氏第1法"),
        (3, "K2O", "有效性鉀", "孟立克第3法"),
    ):
        table = corn[ordinal]
        for row, (threshold, early, middle) in enumerate(table["grid"][2:], 2):
            for col, value in ((1, early), (2, middle)):
                add(table, row, col, nutrient, "全期推薦量", value, conditions={
                    "variety": table["grid"][1][col],
                    "soil_tests": [{"analyte": analyte, "method": method, "unit": "mg/kg",
                                    "range_raw": threshold, "range": _interval(threshold)}],
                })
    table = corn[4]
    for row, (texture, nutrient, *rates) in enumerate(table["grid"][2:], 2):
        for col, value in enumerate(rates, 2):
            add(table, row, col, NUTRIENTS[nutrient], table["grid"][1][col],
                value, "%", {"soil_texture": texture})
    return result


def build_batch_two_cultivation(entries):
    # Match source passages before emitting their normalized interpretation.
    specs = {
        21: ("須適度灌水，也須注意排水", {"irrigation": "適度", "drainage": "注意排水"}),
        106: ("宜接種豇豆根瘤菌為佳", {"inoculant": "豇豆根瘤菌"}),
        131: ("適宜生長溫度為 20℃", {"growth_temperature_c": 20}),
        128: ("播種前須要用冷水浸泡種子", {"before": "播種", "method": "冷水浸種"}),
        110: ("種植適期為9月下旬至11月下旬", {"planting_window": "9月下旬至11月下旬"}),
        153: ("在生育旺盛期間適溫為27-30℃", {"stage": "生育旺盛期", "temperature_c": [27, 30]}),
        143: ("接種落花生根瘤菌，可以減少施氮量", {"inoculant": "落花生根瘤菌"}),
        60: ("可接種大豆根瘤菌", {"inoculant": "大豆根瘤菌"}),
        65: ("適溫為15-20℃", {"growth_temperature_c": [15, 20]}),
        66: ("從播種至開花結莢宜高溫，而豆莢充實期至成熟期宜涼爽及乾燥",
             {"sowing_to_pod_set": "高溫", "pod_filling_to_maturity": "涼爽及乾燥"}),
        62: ("適當的生長溫度為 24-32℃", {"growth_temperature_c": [24, 32]}),
        42: ("不宜連作，至少要間隔 3 年以上", {"rotation_interval_years_min": 3}),
        61: ("發芽適溫 25-28℃，開花期適溫 26-32℃",
             {"germination_temperature_c": [25, 28], "flowering_temperature_c": [26, 32]}),
        63: ("平均溫度不得低於 15℃", {"mean_temperature_c_min": 15}),
        64: ("小米不適於連作，需要採用綠肥或豆類作物輪作或配合休耕栽種",
             {"rotation_options": ["綠肥", "豆類作物", "休耕"]}),
        155: ("適宜在 15-25℃ 生長，輪作為佳", {"growth_temperature_c": [15, 25], "rotation": True}),
        140: ("播種適期為 10 月下旬至 12 月上旬", {"sowing_window": "10月下旬至12月上旬"}),
        67: ("強風的地區需加強防風措施", {"condition": "強風地區", "action": "加強防風"}),
        154: ("播種適期為 11 月上旬至中旬", {"sowing_window": "11月上旬至中旬"}),
    }
    result = []
    for entry in entries:
        web_id = entry["web_id"]
        if web_id not in specs:
            continue
        excerpt, rule = specs[web_id]
        sections = [("cultivation", "cultivation_notes", excerpt, rule)]
        soil = entry["soil_adaptation"]
        match = re.search(r"pH\s*(?:值\s*)?(?:為\s*)?(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)", soil)
        if match:
            sections.append(("soil-ph", "soil_adaptation", soil, {
                "ph_min": float(match[1]), "ph_max": float(match[2]),
            }))
        else:
            sections.append(("soil-adaptation", "soil_adaptation", soil, {"guidance": soil}))
        for kind, field, source, data in sections:
            if source not in entry[field]:
                raise ValueError(f"Source changed for crop {web_id}: {kind}")
            result.append({
                "rule_id": f"crop-{web_id}-{kind}", "web_id": web_id, "rule_type": kind,
                "source_field": field, "source_excerpt": source, "rule": data,
                "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
                "verification_status": "pending_source_review",
            })
    return result
