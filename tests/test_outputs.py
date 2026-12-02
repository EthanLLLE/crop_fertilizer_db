import json
import sqlite3
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output"


class OutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = {
            entry["web_id"]: entry
            for entry in json.loads((OUTPUT / "data/entries.json").read_text(encoding="utf-8"))
        }
        cls.tables = json.loads(
            (OUTPUT / "data/preferred_tables.json").read_text(encoding="utf-8")
        )
        cls.recommendations = json.loads(
            (OUTPUT / "data/fertilizer_recommendations.json").read_text(encoding="utf-8")
        )

    def test_expected_scope_and_complete_preferred_sections(self):
        self.assertEqual(len(self.entries), 127)
        for entry in self.entries.values():
            self.assertTrue(entry["cultivation_notes"])
            self.assertTrue(entry["soil_adaptation"])
            self.assertTrue(entry["fertilization_notes"])

    def test_six_targeted_entries_are_pdf_verified(self):
        verified = {web_id for web_id, entry in self.entries.items() if entry["review_status"] == "pdf_verified"}
        self.assertEqual(verified, {3, 34, 132, 137, 138, 156})

    def test_pdf_corrected_fertilizer_tables(self):
        grids = {
            table["web_id"]: json.dumps(table["grid"], ensure_ascii=False)
            for table in self.tables
            if table["web_id"] in {132, 137, 138}
        }
        self.assertIn("100-120", grids[138])
        self.assertIn("160-200", grids[132])
        self.assertIn("60-100", grids[137])
        self.assertIn("5-10", grids[137])

    def test_sweet_sorghum_typo_fixed_in_preferred_text(self):
        entry = self.entries[156]
        preferred = " ".join(
            [entry["content_text"], entry["cultivation_notes"], entry["soil_adaptation"], entry["fertilization_notes"]]
        )
        self.assertNotIn("基肥氮氣量", preferred)
        self.assertIn("基肥氮量", preferred)
        self.assertIn("基肥氮氣量", entry["raw_html"])

    def test_sqlite_integrity_and_issue_log(self):
        connection = sqlite3.connect(OUTPUT / "db/fertilizer_handbook.sqlite")
        self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM handbook_entries").fetchone()[0], 127)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM data_quality_issues").fetchone()[0], 6)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM preferred_tables").fetchone()[0], 159)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM fertilizer_recommendations").fetchone()[0], 3242)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM v_fertilizer_recommendations").fetchone()[0], 3242)
        connection.close()

    def test_rice_structured_recommendation_examples_keep_conditions_and_provenance(self):
        rows = self.recommendations
        main_field_n = next(r for r in rows if r["recommendation_id"] == "rice-t1-r5-c4-n")
        self.assertEqual((main_field_n["nutrient"], main_field_n["value_min"], main_field_n["value_max"]),
                         ("N", 110.0, 140.0))
        self.assertEqual(main_field_n["unit"], "kg/ha")
        self.assertIn("tydares.gov.tw", main_field_n["notes"])
        self.assertEqual(main_field_n["conditions"]["season"], "一期作")
        self.assertEqual(main_field_n["verification_status"], "pending_source_review")

        soil_p = next(r for r in rows if r["recommendation_id"] == "rice-t2-r2-c2-p2o5")
        self.assertEqual(soil_p["conditions"]["soil_tests"][0]["method"], "白雷氏第1法")
        self.assertEqual(soil_p["conditions"]["soil_tests"][0]["range"]["max"], 1.6)
        self.assertEqual((soil_p["value_min"], soil_p["value_max"], soil_p["unit"]),
                         (70.0, 80.0, "公斤/公頃"))

        unspecified = next(r for r in rows if r["recommendation_id"] == "rice-t4-r2-c3-n")
        self.assertEqual(unspecified["value_raw"], "--")
        self.assertEqual(unspecified["value_status"], "not_specified")
        self.assertIsNone(unspecified["value_min"])

        paired_rate = next(r for r in rows if r["recommendation_id"] == "rice-t4-r2-c2-n")
        self.assertEqual(paired_rate["value_raw"], "45-50")
        self.assertIsNone(paired_rate["value_min"])
        self.assertEqual(paired_rate["conditions"]["reported_rate_range"], [45, 50])
        self.assertNotIn("season", paired_rate["conditions"])

        yield_row = next(r for r in rows if r["recommendation_id"] == "rice-t6-r1-c3-n")
        self.assertEqual(yield_row["conditions"]["target_yield"]["value_raw"], "6,700")
        self.assertEqual(yield_row["conditions"]["target_yield"]["value"], 6700.0)
        self.assertEqual(yield_row["conditions"]["management_target"], "生產管理目標")

        paired = next(r for r in rows if r["recommendation_id"] == "rice-t7-r3-c2-k2o")
        self.assertEqual((paired["value_min"], paired["value_max"]), (100.0, 100.0))
        self.assertIn("20-100", paired["notes"])


if __name__ == "__main__":
    unittest.main()
