"""Query the handbook with local RAG evidence and a constrained LLM selector."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from local_model import model_json
from retrieve_evidence import expert_request
from search_rag_index import search_documents

ROOT = Path(__file__).resolve().parents[1]
AMOUNTS = "fertilizer_amounts"
RATES = "fertilizer_distribution_rates"


def choose_citations(summaries, query, model, limit, category_label=""):
    if not summaries:
        return []
    allowed = {row["id"] for row in summaries}
    prompt = (
        f"問題：{query}\n候選：{json.dumps(summaries, ensure_ascii=False)}\n"
        f"選出最切題的{category_label}證據，最多 {limit} 筆。"
        "依問題要求的資料類別、養分和適用條件選擇。"
        "缺少條件（needs_context）的候選可用於追問。"
        "只輸出 JSON 物件，格式為 "
        '{"citation_ids":["候選中的id"]}。若沒有相關候選，回傳空陣列。'
    )
    answer = model_json(model, prompt)
    ids = answer.get("citation_ids") if isinstance(answer, dict) else None
    if not isinstance(ids, list) or len(ids) > limit or any(
        not isinstance(key, str) or key not in allowed for key in ids
    ):
        raise ValueError("model returned an invalid citation")
    return list(dict.fromkeys(ids))


def select_evidence(result, query, model):
    if result["needs_crop_confirmation"]:
        return {"status": "confirm_crop", "crops": result["crop_coverage"]}

    candidates = {}
    candidate_groups = {}
    for group, field in (
        (AMOUNTS, "record_id"),
        (RATES, "recommendation_id"),
        ("cultivation_and_soil", "rule_id"),
        ("text_evidence", "evidence_id"),
        ("table_evidence", "evidence_id"),
    ):
        for row in result[group]:
            if row.get("condition_assessment", {}).get("status") == "conflict":
                continue
            candidates[row[field]] = row
            candidate_groups[row[field]] = group
    summaries = []
    for key, row in candidates.items():
        fields = ("crop_name", "nutrient", "stage", "unit", "value_min", "value_max",
                  "rule_type", "conditions", "rule", "condition_assessment",
                  "verification_status", "excerpt", "source_excerpt", "caption")
        summary = {name: row[name] for name in fields if row.get(name) is not None}
        for name in ("excerpt", "source_excerpt"):
            if name in summary:
                summary[name] = summary[name][:240]
        summaries.append({"id": key, "category": candidate_groups[key], **summary})
    requested_groups = []
    if any(term in query for term in ("施用量", "推薦量", "施肥量", "用量", "總量")):
        requested_groups.append((AMOUNTS, "施用量"))
    if any(term in query for term in ("分配", "配比", "分施比例")):
        requested_groups.append((RATES, "分配率"))
    missing_groups = []
    if len(requested_groups) == 2:
        ids = []
        for group, label in requested_groups:
            matching = [row for row in summaries if row["category"] == group]
            chosen = choose_citations(matching, query, model, 1, label)
            ids.extend(chosen)
            if not chosen:
                missing_groups.append(group)
    else:
        ids = choose_citations(summaries, query, model, 3)
    selected = [candidates[key] for key in ids]
    sources = dict.fromkeys(row.get("table_evidence_id") for row in selected)
    return {
        "status": "evidence_found" if ids else "no_evidence",
        "crops": result["crop_coverage"],
        "corpus_revision": result["corpus_revision"],
        "missing_requested_categories": missing_groups,
        "citations": [{"id": key, **candidates[key]} for key in ids],
        "source_tables": [row for row in result["table_evidence"] + result["additional_cited_tables"]
                          if row["evidence_id"] in sources],
        "candidate_follow_up": [row for row in result["candidate_follow_up"] if row["record_id"] in ids],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--web-id", type=int)
    parser.add_argument("--nutrient")
    parser.add_argument("--context", type=json.loads)
    parser.add_argument("--model", default="gemma3:4b")
    parser.add_argument("--embedding-model")
    parser.add_argument("--embedding-cache", type=Path)
    args = parser.parse_args()
    request = search_documents(
        ROOT / "output/data/rag_documents.jsonl", args.query, web_id=args.web_id,
        embedding_model=args.embedding_model, embedding_cache=args.embedding_cache,
        independent_semantic=bool(args.embedding_model),
    )
    if args.nutrient:
        request["nutrient"] = args.nutrient
    if args.context is not None:
        request["context"] = args.context
    path = ROOT / "output/db/fertilizer_handbook.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        result = expert_request(db, request)
    print(json.dumps(select_evidence(result, args.query, args.model), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
