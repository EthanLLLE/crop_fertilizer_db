"""Compare lexical and hybrid evidence ranks on handbook reference cases."""

import argparse
import json
from pathlib import Path
import sqlite3

from retrieve_evidence import expert_request
from search_rag_index import search_documents

ROOT = Path(__file__).resolve().parents[1]
CASES = (
    ("洋蔥氧化鉀推薦量", 132, ("crop-132-table-1",)),
    ("bulb nutrient management", 132, ("crop-132-table-1",)),
    ("比較甘藷與葉用甘藷施肥", None, ("crop-3-table-1", "crop-123-table-1")),
    ("水稻一般水田氮肥分配率", 1, ("crop-1-table-4",)),
)

VALIDATION_CASES = (
    ("甜柿樹齡與堆肥條件如何影響推薦量", 34, ("crop-34-table-1",)),
    ("油用向日葵春作與秋作氧化鉀用量", 42, ("crop-42-table-1",)),
    ("油菜綠肥何時掩施與播種量", 85, ("crop-85-table-1",)),
    ("比較蝴蝶蘭與聖誕紅的液肥濃度", None, (
        "crop-96-fertilization_notes-0", "crop-92-table-1")),
)


def audit_crop_scope(db, corpus):
    crops = db.execute("SELECT web_id, crop_name FROM handbook_entries ORDER BY web_id").fetchall()
    failures = []
    for web_id, name in crops:
        request = search_documents(corpus, f"{name} 施肥 栽培", web_id=web_id)
        result = expert_request(db, request)
        hits = request["evidence_ids"]
        if (not hits or result["web_ids"] != [web_id] or
                result["resolved_external_ids"] != hits or result["unresolved_external_ids"]):
            failures.append({"web_id": web_id, "crop_name": name})
    return {"entries": len(crops), "passed": len(crops) - len(failures), "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embedding-model", default="nomic-embed-text")
    parser.add_argument("--embedding-cache", type=Path)
    parser.add_argument("--all-crops", action="store_true",
                        help="Audit lexical evidence retrieval and ID resolution for each crop entry")
    args = parser.parse_args()
    if not args.all_crops and args.embedding_cache is None:
        parser.error("--embedding-cache is required for the lexical and hybrid comparison")
    corpus = ROOT / "output/data/rag_documents.jsonl"
    database = ROOT / "output/db/fertilizer_handbook.sqlite"
    results = []
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        if args.all_crops:
            audit = audit_crop_scope(db, corpus)
            print(json.dumps(audit, ensure_ascii=False, indent=2))
            if audit["failures"]:
                raise SystemExit(1)
            return
        for query, web_id, expected in CASES + VALIDATION_CASES:
            result = {"query": query, "expected": expected,
                      "suite": "development" if (query, web_id, expected) in CASES else "validation"}
            for mode, options in (
                ("lexical", {}),
                ("hybrid", {"embedding_model": args.embedding_model,
                            "embedding_cache": args.embedding_cache, "independent_semantic": True}),
            ):
                request = search_documents(corpus, query, web_id=web_id, limit=8, **options)
                evidence = expert_request(db, request)
                hits = request["evidence_ids"]
                if evidence["resolved_external_ids"] != hits or evidence["unresolved_external_ids"]:
                    raise RuntimeError(f"Unresolved evidence for {mode}: {query}")
                result[mode] = {key: hits.index(key) + 1 if key in hits else None for key in expected}
            results.append(result)
    summary = {}
    for suite in ("development", "validation"):
        rows = [row for row in results if row["suite"] == suite]
        summary[suite] = {
            "targets": sum(len(row["expected"]) for row in rows),
            **{mode: sum(rank is not None for row in rows for rank in row[mode].values())
               for mode in ("lexical", "hybrid")},
        }
    print(json.dumps({"summary_at_8": summary, "cases": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
