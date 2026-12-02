"""Source-linked edamame fertilizer and cultivation records."""

from structure_onion import build_timed_fertilizer


def build_edamame_fertilizer(tables):
    return build_timed_fertilizer(tables, 137, "edamame", "發芽", (20, 40))


def build_edamame_cultivation(entries):
    entry = next(row for row in entries if row["web_id"] == 137)
    specs = [
        ("sowing-weather", "cultivation_notes", "播種時最怕下雨",
         {"stage": "播種", "avoid_weather": "下雨"}),
        ("growing-period", "cultivation_notes", "生育期65–85天",
         {"duration_days": [65, 85]}),
        ("soil", "soil_adaptation", "適宜土壤pH值為5.5–7.0，以排水良好、富含有機質的砂質壤土最佳",
         {"ph_min": 5.5, "ph_max": 7.0, "soil_texture": "砂質壤土",
          "drainage": "良好", "organic_matter": "富含有機質"}),
        ("liming", "soil_adaptation", "pH低於5.5時，在第一次整地前施用石灰資材1–2 ton/ha",
         {"ph_lt": 5.5, "before": "第一次整地", "material": "石灰資材",
          "amount_min": 1, "amount_max": 2, "unit": "ton/ha"}),
        ("inoculation", "fertilization_notes",
         "播種時可用根瘤菌接種劑2 L/ha與豆種混合，晾乾後播種；氮施用0–10 kg/ha即可。接種根瘤菌時避免施用氰氮化鈣。",
         {"stage": "播種", "material": "根瘤菌接種劑", "amount": 2, "unit": "L/ha",
          "conditional_nitrogen": {"condition": "使用根瘤菌接種", "min": 0,
                                   "max": 10, "unit": "kg/ha"},
          "avoid_material_when_inoculated": "氰氮化鈣"}),
    ]
    records = []
    for kind, field, excerpt, rule in specs:
        if excerpt not in entry[field]:
            raise ValueError(f"Edamame source changed for {kind}")
        records.append({
            "rule_id": f"edamame-{kind}", "web_id": 137, "rule_type": kind,
            "source_field": field, "source_excerpt": excerpt, "rule": rule,
            "pdf_page": entry["pdf_page"], "printed_page": entry["manual_printed_page"],
            "verification_status": "pending_source_review",
        })
    return records
