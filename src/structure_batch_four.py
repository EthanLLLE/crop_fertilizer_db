"""Normalize the final handbook batch and retain explicit review gaps."""

import re

from structure_batch_three import NUTRIENTS, UNIT_MAP
from structure_recommendations import _interval, _number_range, _record

GROUPS = {"特用作物", "果樹", "花卉", "綠肥及牧草"}
NAMES = {**NUTRIENTS, "氮肥": "N", "氧化鈣": "CaO", "氧化鎂": "MgO"}
UNITS = {**UNIT_MAP, "公斤/公頃/年": "kg/ha/year", "公噸/公頃/年": "ton/ha/year", "公克/株/年": "g/tree/year",
         "公斤/株/年": "kg/tree/year", "毫克/公升": "mg/L",
         "公克/盆": "g/pot", "公斤/株": "kg/tree"}
UNIT_PATTERN = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))
SUGARCANE_PHOSPHORUS_TABLE = (6, 2)
SUGARCANE_REFERENCE = "https://www.tydares.gov.tw/upload/tydares/files/web_structure/4434/soil1.pdf#page=37"
SUGARCANE_MERGED_CELLS = ["<25", "<25 26-40", "26-40 41-50", "41-50 >51", ">51 --"]


def entries_for_batch(entries):
    return [e for e in entries if e["manual_category"] in GROUPS and e["web_id"] not in {34, 156}]


def _unit(text):
    match = re.search(UNIT_PATTERN, text)
    return UNITS[match[0]] if match else None


def _nutrient(text):
    return NAMES.get(re.split(r"[ (（]", text.strip(), maxsplit=1)[0])


def build_batch_four_fertilizer(entries, tables):
    ids = {e["web_id"] for e in entries_for_batch(entries)}
    records = []
    for table in tables:
        web_id, ordinal = table["web_id"], table["ordinal"]
        if web_id not in ids:
            continue
        grid = table["grid"]

        def add(row, col, nutrient, stage, unit=None, conditions=None, rate=False,
                value_from_header=None, id_suffix="", corroboration=None):
            raw = grid[row][col]
            source_value = raw if value_from_header is None else value_from_header
            conditions = {"table_scope": table["caption"], **(conditions or {})}
            for index, component in enumerate(source_value.split(" 或 ")):
                value = re.sub(r"\s*(?:" + UNIT_PATTERN + r")$", "", component.strip())
                measure = _unit(component) or unit
                if rate:
                    measure = "%"
                    value = value.removesuffix("%")
                    per_application = re.fullmatch(r"(?:每次|各)\s*(\d+(?:\.\d+)?)", value)
                    if per_application:
                        value = per_application[1]
                        conditions["rate_basis"] = "per_application"
                if web_id == 30 and rate:
                    schedules = {
                        "等分3次 (於3、6、 9月施用)": {"application_count": 3, "months": [3, 6, 9]},
                        "等分5次(每 隔1.5-2個 月施用1次)": {
                            "application_count": 5, "interval_months": [1.5, 2],
                        },
                    }
                    if value in schedules:
                        conditions["split_schedule"] = {"equal_splits": True, **schedules[value]}
                if web_id == 78 and rate and value == "5 (依樹勢決定)":
                    value = "5"
                    conditions["expert_judgment"] = "施用須依樹勢決定"
                if (web_id, ordinal, row, col, raw) in {
                    (26, 1, 2, 5, "50-40"), (26, 1, 2, 7, "10-20"),
                }:
                    ends = _number_range(value)
                    conditions["reported_rate_range"] = sorted(ends)
                    conditions["expert_judgment"] = "催花後與採收後的氮肥端值需按原表同列共同判讀"
                    value = ""
                if " 或 " in raw:
                    conditions["alternative_unit"] = True
                ceiling = re.fullmatch(r"<\s*(\d+(?:\.\d+)?)", value)
                if ceiling and not rate and web_id == 6:
                    conditions["amount_upper_bound"] = {
                        "value": float(ceiling[1]), "inclusive": False,
                        "source_locator": "amount_header" if value_from_header is not None else "value_cell",
                    }
                unresolved = _number_range(value)[0] is None and value not in {"", "--", "－", "—"}
                notes = "原格含限定、複合或不完整數值，待核對" if unresolved else ""
                if "amount_upper_bound" in conditions:
                    notes = "來源只列嚴格上限，未提供下限或單一建議量"
                if "reported_rate_range" in conditions:
                    notes = "保留原格端值，未推定獨立可用的百分比"
                if "split_schedule" in conditions:
                    notes = "原格只明列等分次數與時程，未列逐次百分比"
                if corroboration:
                    notes = "；".join(filter(None, (notes, corroboration)))
                if not measure:
                    notes = "；".join(filter(None, (notes, "原表未明列此格單位")))
                record = _record(table, row, col, nutrient, "distribution_rate" if rate else "amount",
                                 stage, value, measure, conditions.copy(), notes, source_raw=raw)
                record["recommendation_id"] = record["recommendation_id"].replace(
                    "rice-", f"crop-{web_id}-", 1
                ) + (f"-unit-{index}" if " 或 " in raw else "") + id_suffix
                records.append(record)

        if web_id == 5:
            for row, cells in enumerate(grid[2:], 2):
                for col in range(2, len(cells)):
                    add(row, col, NAMES[cells[0]], "全年推薦量", "kg/ha/year",
                        {"plant_age_years": int(grid[1][col].split()[0]), "soil_fertility_raw": cells[1]})
        elif (web_id, ordinal) == SUGARCANE_PHOSPHORUS_TABLE:
            for row, cells in enumerate(grid[2:], 2):
                thresholds = cells[1:]
                if thresholds == SUGARCANE_MERGED_CELLS and cells[0] == "石灰性砂頁 aob 岩沖積土 aoc":
                    scenarios = (
                        ("石灰性砂頁岩沖積土 a₁b", ("--", "<25", "26-40", "41-50", ">51"), "-a1b"),
                        ("石灰性砂頁岩沖積土 a₀c", ("<25", "26-40", "41-50", ">51", "--"), "-a0c"),
                    )
                elif any(" " in threshold for threshold in thresholds):
                    continue
                else:
                    scenarios = ((cells[0], thresholds, ""),)
                for label, limits, suffix in scenarios:
                    for col, threshold in enumerate(limits, 1):
                        if threshold == "--":
                            continue
                        conditions = {
                            "soil_and_water_condition": label,
                            "soil_tests": [{"analyte": "有效性磷", "unit": "mg/kg",
                                            "range_raw": threshold, "range": _interval(threshold)}],
                            "amount_header_raw": grid[1][col],
                        }
                        if suffix:
                            conditions["expert_judgment"] = "需核對原網頁合併列的土壤水分組別及檢測方法"
                        add(row, col, "P2O5", "全期推薦量", "kg/ha", conditions,
                            value_from_header="-".join(reversed(grid[1][col].split("-"))),
                            id_suffix=suffix, corroboration=(
                                f"較早官方手冊第37頁分列兩組；現行來源保留合併原格：{SUGARCANE_REFERENCE}"
                                if suffix else None
                            ))
        elif web_id == 6 and ordinal in {1, 3, 4}:
            for row, cells in enumerate(grid[1:], 1):
                if ordinal == 1:
                    add(row, 1, "N", "全期推薦量", "kg/ha", {"water_condition": cells[0]})
                elif ordinal == 3:
                    add(row, 2, "K2O", "全期推薦量", "kg/ha",
                        {"soil_grade": cells[1], "soil_tests": [{"analyte": "有效性鉀",
                         "unit": "mg/kg", "range_raw": cells[0], "range": _interval(cells[0])}]})
                else:
                    for col in range(1, len(cells)):
                        if _nutrient(cells[0]):
                            add(row, col, _nutrient(cells[0]), grid[0][col], rate=True)
        elif web_id == 22 and ordinal == 2:
            for col in range(1, len(grid[0])):
                stage = grid[0][col] + grid[1][col]
                add(2, col, "compound_11-5.5-22", stage, rate=True)
                add(3, col, "compound_11-5.5-22", stage, "g/tree/year")
        elif web_id in {22, 77, 92, 95, 97}:
            header_row = 1 if web_id in {22, 77} else 0
            header = grid[header_row]
            scope = None
            for row, cells in enumerate(grid[header_row + 1:], header_row + 1):
                if len(set(cells)) == 1:
                    scope = cells[0]
                    continue
                for col in range(1, len(cells)):
                    nutrient = _nutrient(grid[0][col] if web_id == 22 else header[col])
                    if not nutrient:
                        continue
                    if web_id in {92, 95, 97}:
                        add(row, col, nutrient, cells[0], "mg/L",
                            {"measurement": "concentration", **({"planting_scope": scope} if scope else {})})
                    elif web_id == 77 and ordinal == 2:
                        add(row, col, nutrient, cells[0], rate=True)
                    else:
                        condition = "seedling_type" if web_id == 22 else "tree_age_raw"
                        add(row, col, nutrient, "全期推薦量", _unit(header[col]),
                            {condition: cells[0]})
        elif grid[0][0] == "要素":
            start = next((i for i, row in enumerate(grid[1:], 1) if _nutrient(row[0])), None)
            if start is None:
                continue
            for row, cells in enumerate(grid[start:], start):
                nutrient = _nutrient(cells[0])
                if not nutrient:
                    continue
                for col, heading in enumerate(grid[0][1:], 1):
                    rate = "%" in heading and ("分配" in heading or "分施" in heading)
                    if not rate and not any(word in heading for word in ("推薦量", "推薦濃度")):
                        continue
                    context = [grid[i][col] for i in range(1, start) if grid[i][col]]
                    unit = _unit(cells[0]) or _unit(heading)
                    if rate:
                        stage = context[-1] if context else heading
                        conditions = {"stage_scope": context[:-1]} if len(context) > 1 else {}
                    elif "濃度" in heading:
                        stage = context[-1] if context else "全期"
                        conditions = {"measurement": "concentration", "application_guidance": cells[-1]}
                    else:
                        stage = "全期推薦量"
                        conditions = {"amount_scope": context} if context else {}
                    add(row, col, nutrient, stage, unit, conditions, rate)
    return records


def build_batch_four_cultivation(entries, tables):
    records = []
    for entry in entries_for_batch(entries):
        web_id = entry["web_id"]

        def add(kind, field, source, rule):
            records.append({
                "rule_id": f"crop-{web_id}-{kind}", "web_id": web_id, "rule_type": kind,
                "source_field": field, "source_excerpt": source, "rule": rule,
                "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
                "verification_status": "pending_source_review",
            })

        for kind, field in (("cultivation", "cultivation_notes"), ("soil", "soil_adaptation")):
            add(kind, field, entry[field], {"guidance": entry[field]})
        if web_id in {73, 96}:
            source = entry["fertilization_notes"]
            if web_id == 73:
                if not all(value in source for value in ("20 公噸/公頃", "340-360", "140-160", "160-200")):
                    raise ValueError("Mint fertilizer source changed")
                rule = {"compost_ton_per_ha": 20, "unit": "kg/ha",
                        "amounts": {"N": [340, 360], "P2O5": [140, 160], "K2O": [160, 200]}}
            else:
                if "150-250、45-70 和 60-120 毫克/公升" not in source:
                    raise ValueError("Phalaenopsis fertilizer source changed")
                rule = {"unit": "mg/L", "concentrations": {
                    "N": [150, 250], "P2O5": [45, 70], "K2O": [60, 120]}}
            add("fertilizer-text", "fertilization_notes", source, rule)
        for table in tables:
            if table["web_id"] != web_id or (
                web_id not in {85, 89} and (web_id, table["ordinal"]) != SUGARCANE_PHOSPHORUS_TABLE
            ):
                continue
            grid = table["grid"]
            rule = {"source_table_ordinal": table["ordinal"], "grid": grid}
            if web_id in {85, 89}:
                rule["by_crop"] = {
                    crop: {row[0]: row[col] for row in grid[1:]}
                    for col, crop in enumerate(grid[0][1:], 1)
                }
            else:
                rule["review_note"] = "複合門檻對照較早官方手冊拆分，保留完整原表待覆核"
            add(f"management-table-{table['ordinal']}", "preferred_tables", table["caption"], rule)
    return records
