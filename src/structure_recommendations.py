"""Curated, source-linked normalization for the rice handbook tables.

This first pilot deliberately covers rice tables 1-7 only. It keeps the source
cell text alongside parsed values and never treats a dash as a numeric zero.
"""

from __future__ import annotations

import re
from typing import Any


def _number_range(raw: str) -> tuple[float | None, float | None]:
    value = raw.strip().replace(",", "")
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*[-–—]\s*(-?\d+(?:\.\d+)?)", value)
    if match:
        return float(match.group(1)), float(match.group(2))
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)", value)
    if match:
        number = float(match.group(1))
        return number, number
    return None, None


def _cell(grid: list[list[str]], row: int, column: int) -> str:
    return grid[row][column].strip() if row < len(grid) and column < len(grid[row]) else ""


def _interval(raw: str) -> dict[str, Any]:
    value = raw.strip().replace(" ", "")
    match = re.fullmatch(r"(≤|<=|<|≥|>=|>)(-?\d+(?:\.\d+)?)", value)
    if match:
        op, bound = match.group(1), float(match.group(2))
        if op in ("<", "≤", "<="):
            return {"min": None, "max": bound, "min_inclusive": None,
                    "max_inclusive": op in ("≤", "<=")}
        return {"min": bound, "max": None, "min_inclusive": op in ("≥", ">="),
                "max_inclusive": None}
    match = re.fullmatch(r"(-?\d+(?:\.\d+)?)[-–—](-?\d+(?:\.\d+)?)", value)
    if match:
        return {"min": float(match.group(1)), "max": float(match.group(2)),
                "min_inclusive": True, "max_inclusive": True}
    return {"min": None, "max": None, "min_inclusive": None,
            "max_inclusive": None, "parse_status": "unparsed"}


def _record(
    table: dict[str, Any], row: int, column: int, nutrient: str,
    recommendation_type: str, stage: str, raw: str, unit: str | None,
    conditions: dict[str, Any], notes: str = "", id_suffix: str = "",
    source_raw: str | None = None,
) -> dict[str, Any]:
    low, high = _number_range(raw)
    return {
        "recommendation_id": f"rice-t{table['ordinal']}-r{row}-c{column}-{nutrient.lower()}{id_suffix}",
        "web_id": table["web_id"], "crop_name": table["crop_name"],
        "source_table_ordinal": table["ordinal"], "source_table_caption": table["caption"],
        "source_row_index": row, "source_column_index": column,
        "recommendation_type": recommendation_type, "nutrient": nutrient,
        "stage": stage, "value_min": low, "value_max": high,
        "value_raw": source_raw if source_raw is not None else raw,
        "value_component_raw": raw,
        "unit": unit, "conditions": conditions, "notes": notes,
        "source": table.get("source", "official_web"),
        "verification_status": "pending_source_review",
        "value_status": "specified" if low is not None else "not_specified",
    }


def _distribution_records(table: dict[str, Any], row: int, column: int,
                          nutrient: str, stage: str, raw: str,
                          conditions: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand season-paired rate cells to one exact percentage per season."""
    seasons = (("一期作", "-s1"), ("二期作", "-s2"))
    value = raw.strip()
    pair = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)", value)
    values = (pair.group(1), pair.group(2)) if pair else (value, value)
    notes = ("原表以一期作-二期作順序列出成對分配率" if pair else
             "原表表頭成對列示兩期；單一率值暫套用至兩期，待PDF人工核對")
    if value == "--":
        notes = "原表以 -- 表示該期未列數值；不推定為 0"
    return [
        _record(table, row, column, nutrient, "distribution_rate", stage, values[i], "%",
                {**conditions, "season": season}, notes, suffix, source_raw=value)
        for i, (season, suffix) in enumerate(seasons)
    ]


def build_rice_recommendations(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize rice tables 1-7 while retaining exact row/cell provenance."""
    rice = {t["ordinal"]: t for t in tables if t.get("web_id") == 1}
    if not set(range(1, 8)).issubset(rice):
        raise ValueError("Rice pilot requires preferred table ordinals 1 through 7")
    result: list[dict[str, Any]] = []

    # Table 1: seedling and main-field N recommendation amounts.
    table = rice[1]
    grid = table["grid"]
    for row in range(1, len(grid)):
        part, kind, region, season, raw = (_cell(grid, row, i) for i in range(5))
        if not raw:
            continue
        conditions: dict[str, Any] = {"season": season}
        if part == "秧苗":
            stage, unit = f"秧苗-{kind}", "克/箱" if "箱" in kind else "克/坪"
        else:
            stage, unit = "本田全期推薦量", None
            conditions.update({"variety": kind, "region_group": region})
        result.append(_record(table, row, 4, "N", "amount", stage, raw, unit, conditions,
                              "本田推薦量單位原表未在此表格列明" if unit is None else ""))

    # Table 2 and 3: soil-test-conditioned P2O5 / K2O amount by crop season.
    for ordinal, nutrient, method, analyte in (
        (2, "P2O5", "白雷氏第1法", "有效性磷"),
        (3, "K2O", "孟立克第3法", "有效性鉀"),
    ):
        table, grid = rice[ordinal], rice[ordinal]["grid"]
        for row in range(2, len(grid)):
            soil_range, grade = _cell(grid, row, 0), _cell(grid, row, 1)
            for column, season in ((2, "一期作"), (3, "二期作")):
                raw = _cell(grid, row, column)
                result.append(_record(
                    table, row, column, nutrient, "amount", "全期推薦量", raw, "公斤/公頃",
                    {"season": season, "soil_tests": [{"analyte": analyte,
                     "method": method, "unit": "mg/kg", "range_raw": soil_range,
                     "range": _interval(soil_range)}],
                     "soil_grade": grade},
                ))

    # Tables 4 and 5: timing and nutrient allocation percentages.
    for ordinal, nutrients, kind_column, stage_columns in (
        (4, ["N"], 0, [(2, "基肥"), (3, "插秧後一期15天／二期10天"),
                       (4, "插秧後一期30天／二期20天"),
                       (5, "插秧後一期45天／二期30天"), (6, "幼穗形成期（穗肥）")]),
        (5, ["P2O5", "K2O"], 0, [(2, "基肥"), (3, "插秧後一期15天／二期10天"),
                                  (4, "插秧後一期30天／二期20天"),
                                  (5, "幼穗形成期（穗肥）")]),
    ):
        table, grid = rice[ordinal], rice[ordinal]["grid"]
        for row in range(2, len(grid)):
            kind = _cell(grid, row, kind_column)
            conditions = {"variety": kind, "region_or_soil": _cell(grid, row, 1)} \
                if ordinal == 4 else {"region_or_soil": _cell(grid, row, 1)}
            row_nutrient = kind if ordinal == 5 else "N"
            if ordinal == 5:
                conditions["region_or_soil"] = _cell(grid, row, 1)
            for column, stage in stage_columns:
                raw = _cell(grid, row, column)
                result.extend(_distribution_records(table, row, column, row_nutrient,
                                                    stage, raw, conditions))

    # Table 6: two distinct management targets, with target yield as a condition.
    table, grid = rice[6], rice[6]["grid"]
    for row in range(1, len(grid)):
        region, season, yield_raw = (_cell(grid, row, i) for i in range(3))
        for column, strategy in ((3, "生產管理目標"), (4, "經濟管理目標")):
            amount = _cell(grid, row, column)
            result.append(_record(
                table, row, column, "N", "amount", "全期推薦量", amount, "公斤/公頃",
            {"region": region, "season": season, "variety": "台南11號",
             "target_yield": {"value": _number_range(yield_raw)[0],
                              "value_raw": yield_raw, "unit": "公斤/公頃"},
                 "management_target": strategy},
                "試驗受病蟲害干擾" if "#" in season else "",
            ))

    # Table 7: each cell contains a paired P2O5-K2O amount, not a range.
    table, grid = rice[7], rice[7]["grid"]
    for row in range(3, len(grid)):
        ph_raw, phosphorus_raw = _cell(grid, row, 0), _cell(grid, row, 1)
        for column, potassium_raw in ((2, "≤140"), (3, "140-200"), (4, ">200")):
            pair = _cell(grid, row, column)
            parts = pair.split("-") if pair else []
            if len(parts) != 2:
                raise ValueError(f"Unexpected paired P-K value in rice table 7 row {row}: {pair}")
            conditions = {"soil_tests": [
                {"analyte": "pH", "range_raw": ph_raw, "range": _interval(ph_raw)},
                {"analyte": "磷", "method": "孟立克第3號法", "unit": "mg/kg",
                 "range_raw": phosphorus_raw, "range": _interval(phosphorus_raw)},
                {"analyte": "鉀", "method": "孟立克第3號法", "unit": "mg/kg",
                 "range_raw": potassium_raw, "range": _interval(potassium_raw)},
            ]}
            for nutrient, raw in (("P2O5", parts[0]), ("K2O", parts[1])):
                result.append(_record(table, row, column, nutrient, "amount", "全期推薦量",
                                      raw, "公斤/公頃", conditions,
                                      f"原表成對數值 {pair}，順序為 P2O5-K2O"))

    return result
