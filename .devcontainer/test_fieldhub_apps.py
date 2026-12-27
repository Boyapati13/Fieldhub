"""Run directly with Python. No live database or Odoo service is needed."""
import ast
import unittest
from pathlib import Path

from fieldhub_apps import OPTIONS, PHASE1, resolve


class TestFieldHubApps(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(set(resolve("")), {
            "purchase_alternative", "purchase_requisition", "attachment_indexation",
            "auth_password_policy", "auth_timeout",
        })

    def test_construction_keeps_login_policy(self):
        self.assertNotIn('auth_timeout', resolve('fieldhub_operations'))
        self.assertIn('auth_timeout', resolve('fieldhub_operations,auth_timeout'))

    def test_additive(self):
        self.assertEqual(resolve("website, survey,website,"), sorted((*PHASE1, "website", "survey")))
        self.assertNotIn("website_sale", resolve("website"))

    def test_reject_unknown(self):
        for value in ("all", "website;echo", "test_base", "--update", "website,unknown"):
            with self.assertRaises(ValueError):
                resolve(value)

    def test_repository_options(self):
        root = Path(__file__).resolve().parents[1]
        for name in resolve(",".join(item for group in OPTIONS.values() for item in group)):
            with self.subTest(name=name):
                manifest = root / "addons" / name / "__manifest__.py"
                self.assertTrue(ast.literal_eval(manifest.read_text(encoding="utf-8")).get("installable", True))


if __name__ == "__main__":
    unittest.main()
