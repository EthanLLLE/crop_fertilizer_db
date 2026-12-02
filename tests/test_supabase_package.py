import json
import unittest
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from configure_maiagent_reader import build_reader_url


class SupabasePackageTests(unittest.TestCase):
    def test_postgres_schema_has_expected_private_objects(self):
        schema = (ROOT / "database/001_schema.sql").read_text(encoding="utf-8")
        self.assertIn("CREATE SCHEMA IF NOT EXISTS fertilizer", schema)
        self.assertIn("jsonb", schema.lower())
        for view in (
            "v_agent_categories", "v_agent_crop_knowledge",
            "v_agent_fertilizer_tables", "v_agent_data_quality",
            "v_agent_fertilizer_recommendations",
        ):
            self.assertIn(view, schema)
        for sqlite_only in ("PRAGMA", "fts5", "AUTOINCREMENT"):
            self.assertNotIn(sqlite_only, schema)

    def test_no_secret_is_committed(self):
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("YOUR_ADMIN_PASSWORD", example)
        self.assertNotIn("MAIAGENT_DB_PASSWORD", example)
        self.assertFalse((ROOT / ".env").exists())
        self.assertIn(".env", (ROOT / ".gitignore").read_text(encoding="utf-8"))

    def test_local_import_counts_match_deployment_contract(self):
        entries = json.loads((ROOT / "output/data/entries.json").read_text(encoding="utf-8"))
        source = json.loads((ROOT / "output/data/tables.json").read_text(encoding="utf-8"))
        preferred = json.loads((ROOT / "output/data/preferred_tables.json").read_text(encoding="utf-8"))
        issues = json.loads((ROOT / "output/reports/source_differences.json").read_text(encoding="utf-8"))
        recommendations = json.loads((ROOT / "output/data/fertilizer_recommendations.json").read_text(encoding="utf-8"))
        self.assertEqual((len(entries), len(source), len(preferred), len(issues)), (127, 158, 159, 6))
        self.assertEqual(len(recommendations), 3242)
        self.assertEqual(len({row["web_id"] for row in recommendations}), 123)

    def test_reader_configuration_has_no_write_grants(self):
        script = (ROOT / "src/configure_maiagent_reader.py").read_text(encoding="utf-8")
        self.assertIn("GRANT SELECT", script)
        self.assertIn("REVOKE ALL PRIVILEGES", script)
        for privilege in ("GRANT INSERT", "GRANT UPDATE", "GRANT DELETE", "GRANT CREATE"):
            self.assertNotIn(privilege, script)

    def test_main_deploy_does_not_configure_maiagent(self):
        deploy = (ROOT / "scripts/deploy_supabase.ps1").read_text(encoding="utf-8")
        later = (ROOT / "scripts/prepare_maiagent_connection.ps1").read_text(encoding="utf-8")
        self.assertNotIn("configure_maiagent_reader.py", deploy)
        self.assertIn("configure_maiagent_reader.py", later)
        self.assertIn("v_agent_fertilizer_recommendations", (ROOT / "src/configure_maiagent_reader.py").read_text(encoding="utf-8"))

    def test_powershell_scripts_are_ascii_for_windows_powershell_51(self):
        for path in (ROOT / "scripts").glob("*.ps1"):
            path.read_bytes().decode("ascii")

    def test_deploy_detects_windows_python_launcher(self):
        deploy = (ROOT / "scripts/deploy_supabase.ps1").read_text(encoding="ascii")
        self.assertIn("Get-Command py", deploy)
        self.assertIn("py -3 -m venv", deploy)
        self.assertIn("Python 3 is not installed", deploy)

    def test_reader_connection_string_uses_separate_role(self):
        result = build_reader_url(
            "postgresql://postgres.abc123:admin@pooler.example:5432/postgres?sslmode=require",
            "reader pass/word=1234567890",
        )
        self.assertIn("maiagent_reader.abc123", result)
        self.assertIn("reader%20pass%2Fword%3D1234567890", result)
        self.assertNotIn(":admin@", result)


if __name__ == "__main__":
    unittest.main()
