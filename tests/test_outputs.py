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
        connection.close()


if __name__ == "__main__":
    unittest.main()
