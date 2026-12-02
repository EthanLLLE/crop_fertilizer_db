"""Exercise a real local Ollama model with evidence from the expert tool."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess

from retrieve_evidence import expert_request
from search_rag_index import search_documents

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="gemma3:4b")
    args = parser.parse_args()
    query = "洋蔥田的土壤 pH 5.9，是否低於手冊列出的石灰施用門檻？"
    request = search_documents(ROOT / "output/data/rag_documents.jsonl", query, web_id=132)
    request.update(record_ids=["onion-liming"], context={
        "soil_tests": [{"analyte": "pH", "value": 5.9}]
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
        "欄位限 below_threshold（布林值）與 citation_id（字串）。"
        "below_threshold 只回答 pH 5.9 是否低於資料所列門檻。"
        f"問題：{query}\n證據：{json.dumps(evidence, ensure_ascii=False)}"
    )
    process = subprocess.run(
        ["ollama", "run", args.model, prompt], text=True, capture_output=True,
        timeout=180, check=True,
    )
    raw = process.stdout.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw.split("\n", 1)[1][:-3].strip()
    answer = json.loads(raw)
    if (answer.get("below_threshold") is not True
            or answer.get("citation_id") != rule["rule_id"]
            or not result["resolved_external_ids"]):
        raise SystemExit(f"Local model response did not meet the acceptance criteria: {answer}")
    answer = {
        "below_threshold": answer["below_threshold"],
        "citation_id": answer["citation_id"],
        "verification_status": rule["verification_status"],
        "eligible_for_expert_review": rule["eligible_for_expert_review"],
    }
    print(json.dumps({"model": args.model, "resolved_hits": len(result["resolved_external_ids"]),
                      "answer": answer}, ensure_ascii=False))


if __name__ == "__main__":
    main()
