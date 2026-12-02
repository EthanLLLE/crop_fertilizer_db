"""Search the exported handbook corpus and emit an expert tool request."""

import argparse
import json
from pathlib import Path
import sqlite3

from rag_documents import corpus_revision, mentioned_crop_ids
from retrieve_evidence import _terms


def search_documents(path, query, *, web_id=None, limit=8):
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    terms = _terms(query)
    if not terms:
        raise ValueError("query must contain searchable text")
    with path.open(encoding="utf-8") as handle:
        documents = [json.loads(line) for line in handle]
    revisions = {doc.pop("corpus_revision") for doc in documents}
    revision = corpus_revision(documents)
    if revisions != {revision}:
        raise ValueError("corpus is empty, inconsistent, or changed")
    if len({doc["evidence_id"] for doc in documents}) != len(documents):
        raise ValueError("duplicate evidence ID")
    named = mentioned_crop_ids(query, documents)
    selected = {web_id} if web_id is not None else set(named)
    by_id = {doc["evidence_id"]: doc["web_id"] for doc in documents}
    # Encode tokens as ASCII so FTS treats each Chinese bigram as one token.
    def token(term):
        return term.encode("utf-8").hex()

    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE evidence USING fts5(id UNINDEXED, tokens)")
        db.executemany("INSERT INTO evidence VALUES (?, ?)", (
            (doc["evidence_id"], " ".join(map(token, _terms(doc["text"]))))
            for doc in documents if not selected or doc["web_id"] in selected
        ))
        match = " OR ".join(map(token, terms))
        ranked = [row[0] for row in db.execute(
            "SELECT id FROM evidence WHERE evidence MATCH ? ORDER BY rank, id", (match,)
        )]
    if web_id is None and len(named) > 1:
        first_by_crop = {}
        for hit in ranked:
            first_by_crop.setdefault(by_id[hit], hit)
        first_hits = [first_by_crop[crop] for crop in named if crop in first_by_crop]
        first_set = set(first_hits)
        ranked = first_hits + [hit for hit in ranked if hit not in first_set]
    hits = ranked[:limit]
    return {"query": query, "evidence_ids": hits, "evidence_revision": revision, "limit": limit,
            **({"web_id": web_id} if web_id is not None else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--web-id", type=int)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parents[1] /
                        "output/data/rag_documents.jsonl")
    args = parser.parse_args()
    print(json.dumps(search_documents(args.corpus, args.query, web_id=args.web_id,
                                      limit=args.limit), ensure_ascii=False))


if __name__ == "__main__":
    main()
