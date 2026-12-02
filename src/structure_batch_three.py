"""Source-linked normalization of vegetable tables and soil guidance."""

import re
from collections import Counter

from structure_recommendations import _record

GROUPS = {"蔬菜（根莖菜類）", "蔬菜（葉菜類）", "蔬菜（花菜類）", "蔬菜（瓜果類）"}
NUTRIENTS = {"氮": "N", "磷酐": "P2O5", "氧化鉀": "K2O", "堆肥": "compost"}
UNIT_MAP = {"公斤/公頃": "kg/ha", "kg/ha": "kg/ha", "公噸/公頃": "ton/ha",
            "ton/ha": "ton/ha", "公克/叢/年": "g/clump/year", "公斤/叢/年": "kg/clump/year"}
UNIT_SUFFIX = re.compile(r"\s*(" + "|".join(re.escape(unit) for unit in UNIT_MAP) + r")$")


def batch_three_entries(entries):
    return [e for e in entries if e["manual_category"] in GROUPS and e["web_id"] not in {132, 138}]


def build_batch_three_fertilizer(entries, tables):
    crop_ids = {e["web_id"] for e in batch_three_entries(entries)}
    selected = [t for t in tables if t["web_id"] in crop_ids]
    counts = Counter(t["web_id"] for t in selected)
    if counts.keys() != crop_ids:
        raise ValueError("Missing vegetable source table")
    records = []
    for table in selected:
        web_id = table["web_id"]
        header, subheader, *rows = table["grid"]
        nutrient_col = header.index("要素")
        for row, cells in enumerate(rows, 2):
            nutrient = NUTRIENTS[cells[nutrient_col]]
            for col in range(nutrient_col + 1, len(header)):
                raw = cells[col]
                label = subheader[col]
                rate = "%" in header[col]
                if not rate and "推薦量" not in header[col]:
                    raise ValueError(f"Unrecognized vegetable table header: {header[col]}")
                conditions = {}
                if counts[web_id] > 1:
                    conditions["table_scope"] = table["caption"]
                if nutrient_col:
                    conditions["application_period"] = cells[0]
                if label in {"1 年生", "2 年生"}:
                    conditions["plant_age_years"] = int(label.split()[0])
                if label in {"夏作", "秋冬作"}:
                    conditions["season"] = label
                if label in {"極早生種", "早生種", "中生種及晚生種"}:
                    conditions["variety_group"] = label

                stage = label if rate or (web_id == 105 and table["ordinal"] == 3) else "全期推薦量"
                unit = "%" if rate else next((u for token, u in UNIT_MAP.items() if token in header[col]), None)
                variants = raw.split(" 或 ") if not rate else [raw]
                for index, component in enumerate(variants):
                    explicit_unit = UNIT_SUFFIX.search(component)
                    value = component
                    measure = unit
                    if explicit_unit:
                        measure = UNIT_MAP[explicit_unit[1]]
                        value = component[:explicit_unit.start()]
                    row_conditions = conditions.copy()
                    if len(variants) > 1:
                        row_conditions["alternative_unit"] = True
                    per_application = re.fullmatch(r"(?:每次|各)\s*(\d+(?:\.\d+)?)%?", value)
                    if per_application and rate:
                        value = per_application[1]
                        row_conditions["rate_basis"] = "per_application"
                    repeated = value.split()
                    if (web_id == 13 and rate and label in {"春採收肥", "秋採收肥"}
                            and len(repeated) == (3 if label == "春採收肥" else 2)
                            and len(set(repeated)) == 1
                            and re.fullmatch(r"\d+(?:\.\d+)?", repeated[0])):
                        value = repeated[0]
                        row_conditions["rate_basis"] = "per_application"
                        row_conditions["application_count"] = len(repeated)
                    unresolved = value not in {"--", "－", ""} and not re.fullmatch(
                        r"\d[\d,]*(?:\.\d+)?(?:-\d[\d,]*(?:\.\d+)?)?", value
                    )
                    notes = "原格為複合或不完整數值，待核對" if unresolved else ""
                    if web_id == 10 and table["ordinal"] == 1 and row == 3 and col == 4 and raw == "15-":
                        notes = (
                            "現行農糧署網頁仍顯示 15-。另有官方蒜球生產手冊列 15%，"
                            "但適用時點是定植後60天，本表為移植後50天，故保留原值待核。"
                            "參考：https://www.afa.gov.tw/cht/index.php?act=download&ids=30838#page=22"
                        )
                    if not measure:
                        notes = "原表此欄未明列單位"
                    record = _record(table, row, col, nutrient,
                                     "distribution_rate" if rate else "amount", stage,
                                     "" if unresolved else value, measure, row_conditions,
                                     notes, source_raw=raw)
                    if unresolved:
                        record["value_component_raw"] = value
                    record["recommendation_id"] = record["recommendation_id"].replace(
                        "rice-", f"crop-{web_id}-", 1
                    ) + (f"-unit-{index}" if len(variants) > 1 else "")
                    records.append(record)
    return records


def build_batch_three_cultivation(entries):
    records = []
    for entry in batch_three_entries(entries):
        for kind, field in (("cultivation", "cultivation_notes"), ("soil", "soil_adaptation")):
            source = entry[field]
            rule = {"guidance": source}
            if kind == "soil":
                match = re.search(
                    r"pH\s*(?:值\s*)?(?:為\s*)?(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)",
                    source, flags=re.I,
                )
                if match and re.search(r"適宜|適合|最宜|為佳|適栽", source):
                    rule["ph_range_reported"] = [float(match[1]), float(match[2])]
            records.append({
                "rule_id": f"crop-{entry['web_id']}-{kind}", "web_id": entry["web_id"],
                "rule_type": kind, "source_field": field, "source_excerpt": source, "rule": rule,
                "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
                "verification_status": "pending_source_review",
            })
    return records
