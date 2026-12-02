"""Produce source-linked text and table documents for retrieval indexes."""

import hashlib
import json
import re

FIELDS = ("cultivation_notes", "soil_adaptation", "fertilization_notes")


def iter_passages(entry):
    for field in FIELDS:
        for index, excerpt in enumerate(re.split(r"(?<=[。！？])|\n", entry[field] or "")):
            excerpt = excerpt.strip()
            if excerpt:
                yield {
                    "evidence_id": f"crop-{entry['web_id']}-{field}-{index}",
                    "web_id": entry["web_id"], "crop_name": entry["crop_name"],
                    "field": field, "segment_index": index, "excerpt": excerpt,
                    "source_url": entry["source_url"], "review_status": entry["review_status"],
                }


def table_evidence_id(web_id, ordinal):
    return f"crop-{web_id}-table-{ordinal}"


def iter_documents(entries, tables):
    by_id = {entry["web_id"]: entry for entry in entries}
    for entry in entries:
        for passage in iter_passages(entry):
            yield {**passage, "kind": "passage",
                   "text": f"{passage['crop_name']}｜{passage['excerpt']}"}
    for table in tables:
        entry = by_id[table["web_id"]]
        lines = [" | ".join(row) for row in table["grid"]]
        yield {
            "evidence_id": table_evidence_id(table["web_id"], table["ordinal"]),
            "kind": "table", "web_id": table["web_id"], "crop_name": entry["crop_name"],
            "source_url": entry["source_url"], "entry_review_status": entry["review_status"],
            "source": table["source"], "source_table_ordinal": table["ordinal"],
            "caption": table["caption"], "grid": table["grid"],
            "text": "\n".join([entry["crop_name"], table["caption"] or "", *lines]),
        }


def corpus_revision(documents):
    """Fingerprint the canonical evidence payload, independent of build time."""
    payload = json.dumps(documents, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def mentioned_crop_ids(query, entries):
    """Match handbook names and aliases, preferring primary names on ties."""
    matches = set()
    query = query.casefold()
    names = {(entry["web_id"], entry["crop_name"]) for entry in entries}
    for web_id, full_name in names:
        primary, _, alias_text = full_name.replace("（", "(").replace("）", ")").partition("(")
        aliases = re.split(r"[、，,]", alias_text.rstrip(")"))
        for is_alias, name in [(False, primary), *((True, alias) for alias in aliases)]:
            name = name.strip().casefold()
            if name:
                matches.update((match.start(), match.end(), web_id, is_alias)
                               for match in re.finditer(re.escape(name), query))
    occupied = set()
    mentions = []
    for start, end, web_id, _ in sorted(
        matches, key=lambda m: (-(m[1] - m[0]), m[3], m[0], m[2])
    ):
        span = set(range(start, end))
        if not occupied.intersection(span):
            occupied.update(span)
            mentions.append((start, web_id))
    return list(dict.fromkeys(web_id for _, web_id in sorted(mentions)))
