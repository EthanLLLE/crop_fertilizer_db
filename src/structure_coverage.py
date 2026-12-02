"""Extract explicit handbook conditions and report per-entry coverage."""

import re
from collections import defaultdict

NUMBER = r"(\d+(?:\.\d+)?)"
RANGE = NUMBER + r"\s*[-–至]\s*" + NUMBER
PATTERNS = (
    ("planting_months", rf"(?:播種|種植|定植)(?:的)?(?:適期|期)\s*(?:為|在|：|:)?\s*{RANGE}\s*月", "month"),
    ("temperature", rf"(?:生長適溫|生長適宜溫度|適宜生長溫度|發芽適溫|生育適溫|適宜生產溫度|適宜溫度|生長最適溫度|最適溫度|適合生長溫度|適合溫度|栽培適宜氣溫|適溫)\s*(?:為|在)?\s*{RANGE}\s*[℃°]C?", "°C"),
    ("irrigation_interval", rf"每\s*{RANGE}\s*天\s*(?:灌溉|灌水)", "day"),
    ("ph", rf"(?:適宜|適合|適栽)(?:的)?(?:土壤|介質)?\s*pH\s*(?:值)?\s*(?:為)?\s*{RANGE}", "pH"),
)


# Curated mappings where nearby text supplies the season, stage, or variety.
CULTIVATION_PASSAGES = {
    23: [("harvest-window", "採收期：文旦 8-9 月；椪柑 11-12 月；柳橙 12-1 月；桶柑 1-2 月",
          {"harvest_months_by_crop": {"文旦": [8, 9], "椪柑": [11, 12],
                                     "柳橙": [12, 1], "桶柑": [1, 2]},
           "crosses_year": ["柳橙"]})],
    25: [("production-timing", "強剪及控梢促長是產期調節的處理方法，在預估產期前約 2-3 個月處理",
          {"methods": ["強剪", "控梢促長"], "event": "預估產期", "offset_months": [-3, -2],
           "approximate": True})],
    75: [("climate", "年平均溫度在 12-15℃", {"annual_mean_temperature_c": [12, 15]})],
    32: [("site", "種植以南向為佳，受日照時數多，排水良好適合生育",
          {"aspect": "南向", "drainage": "良好"})],
    33: [("water-management", "易浸水的園區宜作高畦種植",
          {"condition": "園區易浸水", "method": "高畦種植"})],
    36: [("climate", "適於年均溫 15℃ 以上地區", {"annual_mean_temperature_c_min": 15})],
    80: [("temperature", "最適在 27℃ 左右", {"optimal_temperature_c": 27, "approximate": True})],
    146: [("pollination", "應考慮混植A、B兩種花型且開花期相近的品種",
           {"flower_types": ["A", "B"], "similar_flowering_windows": True, "method": "混植"})],
    145: [("water-risk", "長期乾旱後驟雨容易造成裂果",
           {"condition": "長期乾旱後驟雨", "risk": "裂果"})],
    124: [("earthing-up", "需培土為佳，高度以不超過母竹基部10-20cm為宜",
           {"action": "培土", "reference": "母竹基部", "height_ceiling_range_cm": [10, 20]})],
    127: [("season", "典型的夏季作物，需有充足的日照及水分",
           {"season": "夏季", "sunlight": "充足", "water": "充足"})],
    123: [("climate", "喜全日照、高溫、較耐旱及耐熱，不耐寒霜及長時間淹水",
           {"sunlight": "全日照", "temperature": "高溫", "avoid": ["寒霜", "長時間淹水"]})],
    11: [("planting-method", "適宜冷涼地區種植，以作畦栽培為主",
          {"climate": "冷涼", "method": "作畦"})],
    116: [("climate", "日照充足、溫暖及濕潤氣候下植株生長旺盛",
           {"sunlight": "充足", "climate": ["溫暖", "濕潤"]})],
    15: [("harvest-timing", "極早生種 (定植後約 40 天採收者)、早生種 (定植後約 60 天採收者)、中生種及晚生種 (定植後約 70 天採收者)",
          {"event": "定植", "harvest_days_by_variety": {"極早生種": 40, "早生種": 60,
                                                         "中生種及晚生種": 70}, "approximate": True})],
    117: [("season", "適於高溫多濕的夏季栽培", {"season": "夏季", "climate": ["高溫", "多濕"]})],
    18: [("site", "過分黏重土壤或地下水位高的田區，不適宜種植",
          {"avoid": ["過分黏重土壤", "地下水位高"]})],
    38: [("fertilizer-risk", "若氮肥施用過高，會導致植株發育快而不開花",
          {"condition": "氮肥施用過高", "risk": "不開花"})],
    74: [("planting-window", "約莫 1、2 月分株種植",
          {"planting_months": [1, 2], "method": "分株", "approximate": True})],
    73: [("propagation", "栽種方式有根莖栽培、分株栽培和扦插繁殖",
          {"methods": ["根莖栽培", "分株栽培", "扦插繁殖"]})],
    69: [("propagation", "都採扦插繁殖，種植約需 180 天生長時間",
          {"method": "扦插", "growth_days_approx": 180})],
    68: [("planting-window", "紅梗山葵通常於高海拔地區 (2,000 m) 9-10 月定植",
          {"variety": "紅梗山葵", "elevation_m_reference": 2000, "planting_months": [9, 10]})],
    152: [("harvest-window", "採收嫩葉適期為 12 月至翌年 5 月",
           {"harvest_part": "嫩葉", "start_month": 12, "end_month": 5, "crosses_year": True})],
    24: [("flower-bud", "秋冬季花芽分化期需低溫乾燥",
          {"season": "秋冬季", "stage": "花芽分化", "climate": ["低溫", "乾燥"]})],
    26: [("site", "坡地以海拔 300 公尺以下之南向緩坡地為宜",
          {"site": "緩坡地", "aspect": "南向", "elevation_m_max": 300})],
    83: [("production-window", "產期因不同品種而異，生產季在 3-8 月",
          {"production_months": [3, 8], "variety_dependent": True})],
    78: [("chilling", "冬季 7.2℃ 以下，低溫累積超過 1,400 小時",
          {"season": "冬季", "temperature_c_max": 7.2, "chilling_hours_gt": 1400})],
    77: [("temperature", "生育溫度以 15-32℃ 間最佳", {"growth_temperature_c": [15, 32]})],
    35: [("pruning", "落葉休眠後須整枝修剪", {"after": "落葉休眠", "action": "整枝修剪"})],
    8: [("water-management", "生長期應灌溉保持土壤充分濕潤，雨季需加強排水，近採收期應保持土壤稍乾燥",
         {"growing": "保持土壤充分濕潤", "rainy_season": "加強排水", "preharvest": "保持土壤稍乾燥"})],
    125: [("planting-window", "是秋播的植物", {"sowing_season": "秋季"})],
    139: [("spacing", "畦寬 2-4 公尺，一畦種植 3-6 行，行株距為 60 公分 × 50 公分",
           {"bed_width_m": [2, 4], "rows_per_bed": [3, 6], "row_spacing_cm": 60, "plant_spacing_cm": 50})],
    133: [("planting-window", "移植以 8-10 月間適宜", {"transplant_months": [8, 10]})],
    104: [("propagation", "多數以種植嫁接苗為主", {"planting_material": "嫁接苗"})],
    119: [("spacing", "畦寬 2.0-2.5 公尺，株距 60-100 公分",
           {"bed_width_m": [2, 2.5], "plant_spacing_cm": [60, 100]})],
    37: [("storage", "若為長期貯藏，設定在 0-2℃", {"stage": "長期貯藏", "temperature_c": [0, 2]})],
    39: [("photoperiod", "屬於短日照植物", {"photoperiod": "短日照"})],
    97: [("photoperiod", "屬於短日照植物", {"photoperiod": "短日照"})],
    92: [("photoperiod", "需有足夠長的夜晚才能進行花芽分化", {"stage": "花芽分化", "photoperiod": "長夜"})],
    96: [("humidity", "適宜生長空氣濕度為 60-80%", {"relative_humidity_percent": [60, 80]})],
    89: [("incorporation", "綠肥掩施後應盡量灌水", {"after": "掩施", "action": "灌水"})],
    85: [("incorporation", "油菜綠肥於盛花期掩施", {"stage": "盛花期", "action": "掩施"})],
    86: [("harvest-window", "播種後 90-110 天收割以供調製青貯料",
          {"event": "播種", "harvest_offset_days": [90, 110], "use": "青貯料"})],
    84: [("planting-window", "種植適期為 3 月中旬至 10 月底",
          {"planting_start": "3月中旬", "planting_end": "10月底"})],
    88: [("planting-window", "扦插期以 3-5 月較佳", {"propagation_months": [3, 5], "method": "扦插"})],
    148: [("harvest-window", "青刈收穫時間約在次年 2-3 月",
           {"harvest_months": [2, 3], "relative_year": "次年", "approximate": True})],
    6: [("planting-window", "春植(宿根甘蔗)約在 1-3 月種植，生長期約 12 個月",
         {"season": "春植（宿根甘蔗）", "planting_months": [1, 3], "growth_months_approx": 12}),
        ("planting-window", "秋植約在 7-9 月種植，生長期約 18 個月",
         {"season": "秋植", "planting_months": [7, 9], "growth_months_approx": 18})],
    27: [("planting-window", "秋植 (於 9-11 月定植)", {"season": "秋植", "planting_months": [9, 11]}),
         ("planting-window", "春植 (2-4 月定植)", {"season": "春植", "planting_months": [2, 4]})],
    108: [("irrigation", "維持15cm水深為宜，至少每星期需換流水",
           {"water_depth_cm": 15, "water_replacement_interval_days_max": 7})],
    134: [("harvest-window", "定植後 60-75 天採收，產期 9 月至 12 月",
           {"event": "定植", "offset_days": [60, 75], "production_months": [9, 12]})],
    100: [("seed-soak", "宜先行浸種 48 小時催芽", {"soak_hours": 48}),
          ("transplant", "待 3-4 片真葉後定植", {"true_leaf_count": [3, 4]})],
    98: [("temperature", "生育適溫日間 25-32℃，夜間 21-24℃",
          {"day_temperature_c": [25, 32], "night_temperature_c": [21, 24]})],
    40: [("cold-treatment", "球莖需經 3-5℃ 冷藏 40 天",
          {"material": "球莖", "temperature_c": [3, 5], "duration_days": 40})],
    90: [("planting-window", "通常於 3-10 月種植，但若有灌溉設備，全年皆可",
          {"planting_months": [3, 10], "year_round_if": "有灌溉設備"})],
}


SOIL_PASSAGES = {
    155: ("土壤的 pH 不宜強鹼性", {"avoid_reaction": "強鹼性"}),
    153: ("適合種植於疏鬆、排水性良好的土壤", {"structure": "疏鬆", "drainage": "良好"}),
    74: ("pH 7.9-8.8 仍能正常生長", {"ph_tolerated_range": [7.9, 8.8]}),
    69: ("適宜生長的土壤 pH 值為 5.6-7.0", {"ph_range": [5.6, 7.0]}),
    151: ("有機質高，pH 值為 5.5-6.5", {"organic_matter": "高", "ph_range": [5.5, 6.5]}),
    27: ("合適的土壤 pH 值為 4.5-6.0", {"ph_range": [4.5, 6.0]}),
    25: ("以中性或微酸性土壤較適合。以壤土為佳",
         {"preferred_reactions": ["中性", "微酸性"], "preferred_texture": "壤土"}),
    26: ("微酸性至微鹼性 (pH 5.5-7.8) 的砂壤土或紅壤土均宜",
         {"ph_range": [5.5, 7.8], "suitable_soils": ["砂壤土", "紅壤土"]}),
    83: ("在砂質壤土、壤土、黏質壤土都能栽植",
         {"suitable_textures": ["砂質壤土", "壤土", "黏質壤土"]}),
    78: ("適宜的土壤值為 pH 5.0-8.0", {"ph_range": [5.0, 8.0]}),
    98: ("適宜栽培介質 pH 值為 5.2-6.2，飽和抽出液的電導度值 2.0 分西門子/公尺 以下 (0.6-1.2 分西門子/公尺 最理想)",
         {"medium_ph_range": [5.2, 6.2], "ec_method": "飽和抽出液", "ec_unit": "dS/m",
          "ec_max": 2.0, "ec_preferred_range": [0.6, 1.2]}),
    97: ("適宜的栽培介質 pH 值為 5.0-6.2，飽和抽出液電導度值應在 2.3 分西門子/公尺以下",
         {"medium_ph_range": [5.0, 6.2], "ec_method": "飽和抽出液", "ec_unit": "dS/m", "ec_max": 2.3}),
    93: ("以肥沃疏鬆、保水力強及排水良好的壤土或砂質壤土較佳",
         {"preferred_textures": ["壤土", "砂質壤土"], "drainage": "良好", "water_retention": "強"}),
    92: ("適宜的栽培介質 pH 值為 5.5-6.5，電導度值 (EC 1:5) 建議直接扦插者應低於 1.0 分西門子/公尺，移植上盆者則應低於 2.0 分西門子/公尺",
         {"medium_ph_range": [5.5, 6.5], "ec_method": "1:5", "ec_unit": "dS/m",
          "ec_lt_by_stage": {"直接扦插": 1.0, "移植上盆": 2.0}}),
    91: ("介質以富含腐植質，且通氣與排水性良好者為佳",
         {"humus": "富含", "aeration": "良好", "drainage": "良好"}),
    95: ("適宜的栽培介質 pH 值為 6.0-7.0", {"medium_ph_range": [6.0, 7.0]}),
    96: ("適宜生長 pH 值為 5.0-5.6", {"ph_range": [5.0, 5.6]}),
    148: ("適合生長於土壤 pH 值為 5.0-8.0 的壤土、黏質壤土",
          {"ph_range": [5.0, 8.0], "suitable_textures": ["壤土", "黏質壤土"]}),
}


def build_explicit_conditions(entries):
    records = []
    for entry in entries:
        for field in ("cultivation_notes", "soil_adaptation"):
            source = entry[field]
            excerpts = []
            if field == "soil_adaptation" and entry["web_id"] in SOIL_PASSAGES:
                excerpt, rule = SOIL_PASSAGES[entry["web_id"]]
                if excerpt not in source:
                    raise ValueError(f"Changed soil passage for {entry['web_id']}")
                excerpts.append(("soil-conditions", excerpt, rule))
            if field == "cultivation_notes":
                for kind, excerpt, rule in CULTIVATION_PASSAGES.get(entry["web_id"], ()):
                    if excerpt not in source:
                        raise ValueError(f"Changed cultivation passage for {entry['web_id']}: {kind}")
                    excerpts.append((kind, excerpt, rule))
            for kind, pattern, unit in PATTERNS:
                for match in re.finditer(pattern, source, re.I):
                    excerpts.append((kind, match.group(), {
                        "min": float(match[1]), "max": float(match[2]), "unit": unit,
                    }))
            for sentence in re.split(r"[。\n]", source):
                for kind, pattern in (
                    ("rotation", r"避免連作|不宜連作|不耐連作|輪作為佳|忌連作"),
                    ("drainage", r"排水良好.{0,32}(?:為宜|為佳|最佳)|(?:應|須|需)注意排水"),
                    ("soil_texture", r"(砂質壤土|砂壤土|黏質壤土|坋質壤土)(?:最佳|為佳|為宜|最宜)"),
                ):
                    match = re.search(pattern, sentence)
                    if match:
                        rule = {"soil_texture": match[1]} if kind == "soil_texture" else {"condition": match[0]}
                        excerpts.append((kind, sentence.strip(), rule))
            if entry["web_id"] == 1:
                if field == "soil_adaptation":
                    for match in re.finditer(rf"(幼苗|本田)適宜土壤\s*pH\s*值為\s*{RANGE}", source):
                        excerpts.append(("ph-by-stage", match[0], {
                            "stage": match[1], "min": float(match[2]), "max": float(match[3]), "unit": "pH",
                        }))
                elif "當稻叢分蘗數在 20-25 支時,將稻田排水" in source:
                    excerpts.append(("field-drainage", "當稻叢分蘗數在 20-25 支時,將稻田排水",
                                     {"action": "排水曬田", "tiller_count": [20, 25]}))
            for index, (kind, excerpt, rule) in enumerate(excerpts):
                records.append({
                    "rule_id": f"explicit-{entry['web_id']}-{field}-{index}",
                    "web_id": entry["web_id"], "rule_type": kind, "source_field": field,
                    "source_excerpt": excerpt, "rule": rule,
                    "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
                    "verification_status": "pending_source_review",
                })
    return records


def coverage_report(entries, fertilizer, cultivation):
    fert = defaultdict(list)
    rules = defaultdict(list)
    for row in fertilizer:
        fert[row["web_id"]].append(row)
    for row in cultivation:
        rules[row["web_id"]].append(row)
    coverage, gaps = [], []
    for entry in entries:
        web_id = entry["web_id"]
        records = rules[web_id]
        structured_fertilizer = any(r["recommendation_type"] == "amount"
                                    and r["value_min"] is not None and r["unit"]
                                    for r in fert[web_id])
        row = {"web_id": web_id, "crop_name": entry["crop_name"]}
        if web_id in {85, 89}:
            row["fertilizer"] = "不適用：改查綠肥管理"
        elif structured_fertilizer or any(r["rule_type"] == "fertilizer-text" for r in records):
            row["fertilizer"] = "已欄位化"
        else:
            row["fertilizer"] = "僅有原文" if entry["fertilization_notes"] else "來源未記載"
        for key, field in (("cultivation", "cultivation_notes"), ("soil", "soil_adaptation")):
            if any(r["source_field"] == field and set(r["rule"]) - {"guidance"} for r in records):
                row[key] = "已欄位化"
            else:
                row[key] = "僅有原文" if entry[field] else "來源未記載"
        if web_id in {101, 112} and row["cultivation"] == "僅有原文":
            row["cultivation"] = "來源未記載"
        for r in fert[web_id]:
            reason = None
            if r["value_min"] is not None and not r["unit"]:
                reason = "缺單位，待核對"
            elif (r["value_min"] is None and not {"amount_upper_bound", "split_schedule", "reported_rate_range"}.intersection(r["conditions"])
                  and r["value_raw"].strip() not in {"", "--", "－", "—"}):
                reason = r["notes"] or "原表有內容，數值仍待整理"
            if reason:
                gaps.append({"web_id": web_id, "record_id": r["recommendation_id"],
                             "table_ordinal": r["source_table_ordinal"],
                             "row": r["source_row_index"], "column": r["source_column_index"],
                             "original": r["value_raw"], "reason": reason})
        statuses = {r["verification_status"] for r in fert[web_id] + records}
        row["verification_status"] = "partially_reviewed" if len(statuses) > 1 else next(iter(statuses))
        coverage.append(row)
    if not any(r["recommendation_id"].endswith("-a1b") for r in fert[6]):
        gaps.append({"web_id": 6, "record_id": "crop-6-management-table-2", "table_ordinal": 2,
                 "row": 3, "column": None, "original": "石灰性砂頁岩沖積土複合門檻",
                 "reason": "同一格含多個門檻，待回查"})
    return coverage, gaps
