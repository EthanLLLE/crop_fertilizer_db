"""Search the exported handbook corpus and emit an expert tool request."""

import argparse
from contextlib import closing, nullcontext
import json
from pathlib import Path
import sqlite3
from urllib.request import Request, urlopen

from rag_documents import corpus_revision, mentioned_crop_ids
from retrieve_evidence import _terms


def ollama_embeddings(model, texts):
    request = Request(
        "http://127.0.0.1:11434/api/embed",
        data=json.dumps({"model": model, "input": texts, "truncate": False}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=60) as response:
        return json.load(response)["embeddings"]


def local_model_digest(model):
    name = model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"
    with urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as response:
        models = json.load(response)["models"]
    for item in models:
        if item["name"] == name and item.get("digest"):
            return item["digest"]
    raise ValueError(f"cannot resolve installed Ollama model digest: {model}")


def document_vectors(model, keys, documents, dimension, cache=None, namespace=None):
    vectors = {}
    if cache is not None:
        placeholders = ",".join("?" for _ in keys)
        vectors.update((key, json.loads(vector)) for key, vector in cache.execute(
            f"SELECT evidence_id, vector FROM embeddings WHERE namespace=? "
            f"AND evidence_id IN ({placeholders})", (namespace, *keys)
        ))
        vectors = {key: vector for key, vector in vectors.items() if len(vector) == dimension}
    missing = [key for key in keys if key not in vectors]
    if missing:
        fresh = ollama_embeddings(model, [f"search_document: {documents[key]}" for key in missing])
        if len(fresh) != len(missing) or any(len(vector) != dimension for vector in fresh):
            raise ValueError("embedding response did not match the candidates")
        vectors.update(zip(missing, fresh))
        if cache is not None:
            cache.executemany("INSERT OR REPLACE INTO embeddings VALUES (?, ?, ?)", [
                (namespace, key, json.dumps(vector, separators=(",", ":")))
                for key, vector in zip(missing, fresh)
            ])
    return vectors


def fuse_rankings(ranked, documents, query, model, limit, independent=False, cache_path=None, revision=None):
    by_id = {doc["evidence_id"]: doc["text"] for doc in documents}
    candidates = list(by_id) if independent else ranked[:max(32, limit)]
    if not candidates:
        return ranked
    query_vector, = ollama_embeddings(model, [f"search_query: {query}"])
    similarity = {}
    if not query_vector:
        raise ValueError("embedding response did not contain a query vector")
    namespace = f"nomic-search-prefix-v1:{model}:{local_model_digest(model)}:{revision}" if cache_path else None
    cache_context = closing(sqlite3.connect(cache_path)) if cache_path else nullcontext()
    with cache_context as cache:
        if cache is not None:
            cache.execute("""CREATE TABLE IF NOT EXISTS embeddings (
                namespace TEXT, evidence_id TEXT, vector TEXT,
                PRIMARY KEY (namespace, evidence_id)
            )""")
        for start in range(0, len(candidates), 32):
            batch = candidates[start:start + 32]
            vectors = document_vectors(model, batch, by_id, len(query_vector), cache, namespace)
            similarity.update((key, sum(a * b for a, b in zip(query_vector, vectors[key])))
                              for key in batch)
        if cache is not None:
            cache.commit()
    vector_rank = sorted(candidates, key=lambda key: (-similarity[key], key))[:max(32, limit)]
    lexical_rank = ranked[:max(32, limit)]
    scores = {}
    for ranking in (lexical_rank, vector_rank):
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
    fused = sorted(scores, key=lambda key: (-scores[key], key))
    # Preserve high-confidence lexical results while leaving room for semantic hits.
    anchors = lexical_rank[:max(1, 3 * limit // 4)]
    anchored = set(anchors)
    return anchors + [key for key in fused if key not in anchored] + [
        key for key in ranked if key not in scores
    ]


def search_documents(path, query, *, web_id=None, limit=8, embedding_model=None, independent_semantic=False, embedding_cache=None):
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if embedding_cache and not embedding_model:
        raise ValueError("embedding cache requires an embedding model")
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
    if independent_semantic and not embedding_model:
        raise ValueError("independent semantic search requires an embedding model")
    if independent_semantic and not selected and not embedding_cache:
        raise ValueError("full-corpus semantic search requires --embedding-cache")
    scoped_documents = [doc for doc in documents if not selected or doc["web_id"] in selected]
    by_id = {doc["evidence_id"]: doc["web_id"] for doc in scoped_documents}
    # Encode tokens as ASCII so FTS treats each Chinese bigram as one token.
    def token(term):
        return term.encode("utf-8").hex()

    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE evidence USING fts5(id UNINDEXED, tokens)")
        db.executemany("INSERT INTO evidence VALUES (?, ?)", (
            (doc["evidence_id"], " ".join(map(token, _terms(doc["text"]))))
            for doc in scoped_documents
        ))
        match = " OR ".join(map(token, terms))
        ranked = [row[0] for row in db.execute(
            "SELECT id FROM evidence WHERE evidence MATCH ? ORDER BY rank, id", (match,)
        )]
    if embedding_model:
        ranked = fuse_rankings(ranked, scoped_documents, query, embedding_model, limit,
                               independent=independent_semantic, cache_path=embedding_cache, revision=revision)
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
    parser.add_argument("--embedding-model", help="Rerank lexical candidates with a local Ollama embedding model")
    parser.add_argument("--independent-semantic", action="store_true",
                        help="Search all evidence in scope, or the full corpus with a cache")
    parser.add_argument("--embedding-cache", type=Path, help="SQLite file for reusable document vectors")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parents[1] /
                        "output/data/rag_documents.jsonl")
    args = parser.parse_args()
    print(json.dumps(search_documents(args.corpus, args.query, web_id=args.web_id,
                                      limit=args.limit, embedding_model=args.embedding_model,
                                      independent_semantic=args.independent_semantic,
                                      embedding_cache=args.embedding_cache), ensure_ascii=False))


if __name__ == "__main__":
    main()
