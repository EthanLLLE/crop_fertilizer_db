"""End-to-end checks for the local index and expert tool payload."""

import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from retrieve_evidence import expert_request
from search_rag_index import search_documents


class ExpertRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = ROOT / "output/data/rag_documents.jsonl"
        with cls.corpus.open(encoding="utf-8") as handle:
            cls.documents = {row["evidence_id"]: row for row in map(json.loads, handle)}
        path = ROOT / "output/db/fertilizer_handbook.sqlite"
        cls.database = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)

    @classmethod
    def tearDownClass(cls):
        cls.database.close()

    def test_all_entries_return_traceable_evidence(self):
        with (ROOT / "output/reports/structured_coverage.json").open(encoding="utf-8") as handle:
            coverage = json.load(handle)
        self.assertEqual(len(coverage), 127)
        for entry in coverage:
            web_id = entry["web_id"]
            with self.subTest(web_id=web_id):
                result = expert_request(self.database, {"web_id": web_id, "limit": 1})
                self.assertEqual(result["crop_coverage"], [entry])
                self.assertTrue(result["text_evidence"])
                self.assertTrue(result["cultivation_and_soil"])
                tables = {r["evidence_id"]: r for r in
                          result["table_evidence"] + result["additional_cited_tables"]}
                self.assertEqual(bool(result["fertilizer_amounts"]), web_id not in {85, 89})
                for row in result["text_evidence"]:
                    self.assertEqual(row["excerpt"], self.documents[row["evidence_id"]]["excerpt"])
                for row in result["fertilizer_amounts"] + result["fertilizer_distribution_rates"]:
                    if row["table_evidence_id"] is None:
                        self.assertTrue(row["source_excerpt"])
                        continue
                    table = tables[row["table_evidence_id"]]
                    value = table["grid"][row["source_row_index"]][row["source_column_index"]]
                    self.assertEqual(value.strip(), row["value_raw"].strip())

    def test_index_resolves_similar_crops_and_stale_version_fails(self):
        request = search_documents(self.corpus, "比較毛豆與黃豆氮肥", limit=2)
        response = expert_request(self.database, request)
        self.assertEqual(response["web_ids"], [137, 60])
        self.assertEqual(response["resolved_external_ids"], request["evidence_ids"])
        self.assertEqual(response["unresolved_external_ids"], [])
        request["evidence_revision"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "revision"):
            expert_request(self.database, request)

    def test_follow_up_checks_ph_boundary_and_preserves_review_gate(self):
        request = {"web_id": 132, "record_ids": ["onion-liming", "edamame-liming"]}
        response = expert_request(self.database, request)
        self.assertEqual(response["candidate_follow_up"][0]["missing"], ["pH"])
        self.assertEqual(response["unresolved_record_ids"], ["edamame-liming"])
        for ph, expected in ((5.9, "matches_supplied_context"), (6.0, "conflict")):
            request["context"] = {"soil_tests": [{"analyte": "pH", "value": ph}]}
            response = expert_request(self.database, request)
            rule, = response["cultivation_and_soil"]
            self.assertEqual(rule["condition_assessment"]["status"], expected)
            if rule["verification_status"] == "pending_source_review":
                self.assertFalse(rule["eligible_for_expert_review"])


if __name__ == "__main__":
    unittest.main()
