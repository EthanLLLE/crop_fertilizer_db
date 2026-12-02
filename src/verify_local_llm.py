"""Exercise a real local Ollama model with evidence from the expert tool."""

import argparse
import json
from pathlib import Path
import sqlite3

from local_model import model_json
from retrieve_evidence import expert_request
from search_rag_index import search_documents

ROOT = Path(__file__).resolve().parents[1]


def verify_case(model, ph, expected):
    query = f"洋蔥田的土壤 pH {ph:.1f}，是否低於手冊列出的石灰施用門檻？"
    request = search_documents(ROOT / "output/data/rag_documents.jsonl", query, web_id=132)
    request.update(record_ids=["onion-liming"], context={
        "soil_tests": [{"analyte": "pH", "value": ph}]
    })
    path = ROOT / "output/db/fertilizer_handbook.sqlite"
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        result = expert_request(db, request)
    rule, = result["cultivation_and_soil"]
    evidence = {key: rule[key] for key in (
        "rule_id", "source_excerpt", "condition_assessment",
        "verification_status", "eligible_for_expert_review",
    )}
    prompt = (
        "依證據回答，輸出單一 JSON 物件，不含其他文字。"
        "欄位限 citation_id（字串），填入這項判定所引用的 rule_id。數值判定由程式提供。"
        f"問題：{query}\n證據：{json.dumps(evidence, ensure_ascii=False)}"
    )
    answer = model_json(model, prompt)
    if (answer.get("citation_id") != rule["rule_id"]
            or not result["resolved_external_ids"]
            or result["unresolved_external_ids"]
            or rule["condition_assessment"]["status"] != (
                "matches_supplied_context" if expected else "conflict"
            )):
        raise SystemExit(f"Local model response did not meet the acceptance criteria at pH {ph}: {answer}")
    answer = {
        "below_threshold": rule["condition_assessment"]["status"] == "matches_supplied_context",
        "citation_id": answer["citation_id"],
        "verification_status": rule["verification_status"],
        "eligible_for_expert_review": rule["eligible_for_expert_review"],
    }
    return {"ph": ph, "resolved_hits": len(result["resolved_external_ids"]), "answer": answer}


def verify_amount(model, query, web_id, expected_id, expected_values):
    request = search_documents(ROOT / "output/data/rag_documents.jsonl", query, web_id=web_id)
    path = ROOT / "output/db/fertilizer_handbook.sqlite"
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        result = expert_request(db, request)
    fields = ("record_id", "nutrient", "value_min", "value_max", "unit")
    amounts = {row["record_id"]: row for row in result["fertilizer_amounts"]}
    candidates = [{key: row[key] for key in fields} for row in amounts.values()]
    answer = model_json(model, (
        "依問題從候選選一筆，輸出單一 JSON 物件，僅含 citation_id，值為該筆 record_id。"
        f"問題：{query}\n候選：{json.dumps(candidates, ensure_ascii=False)}"
    ))
    citation = answer.get("citation_id")
    if (citation != expected_id or not result["resolved_external_ids"]
            or result["unresolved_external_ids"]):
        raise SystemExit(f"Unexpected model citation for {query}: {answer}")
    row = amounts[citation]
    if tuple(row[key] for key in fields[2:]) != expected_values:
        raise SystemExit(f"Unexpected source value for {citation}")
    if not (row["table_evidence_id"] or row["source_excerpt"]):
        raise SystemExit(f"Missing source evidence for {citation}")
    return {"query": query, "resolved_hits": len(result["resolved_external_ids"]),
            "answer": {key: row[key] for key in fields + (
                "table_evidence_id", "source_field", "verification_status", "eligible_for_expert_review",
            )}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gemma3:4b")
    args = parser.parse_args()
    results = [verify_case(args.model, ph, expected)
               for ph, expected in ((5.9, True), (6.0, False), (6.1, False))]
    results.extend([
        verify_amount(args.model, "洋蔥氧化鉀全期推薦量", 132,
                      "onion-t1-r3-c1-k2o", (160, 200, "kg/ha")),
        verify_amount(args.model, "蝴蝶蘭液肥的氮濃度", 96,
                      "crop-96-fertilizer-text-N", (150, 250, "mg/L")),
    ])
    print(json.dumps({"model": args.model, "cases": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
