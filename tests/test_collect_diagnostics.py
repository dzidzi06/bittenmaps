import ast
import unittest
from pathlib import Path


SOURCE = Path("collect.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
FUNCTION = next(
    node for node in TREE.body
    if isinstance(node, ast.FunctionDef) and node.name == "stake_diagnostic"
)
MODULE = ast.Module(body=[FUNCTION], type_ignores=[])
namespace = {}
exec(compile(MODULE, "collect.py", "exec"), namespace)
stake_diagnostic = namespace["stake_diagnostic"]


class StakeDiagnosticTests(unittest.TestCase):
    def test_zero_expected_alpha_is_not_claimed_as_confirmed_zero_stake(self):
        result = stake_diagnostic(0, 0)
        self.assertEqual(result["status"], "no_expected_alpha")
        self.assertIsNone(result["coverage_percent"])
        self.assertIn("non confirmee", result["message"])

    def test_valid_coverage_is_reported(self):
        result = stake_diagnostic(100, 99.5)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["coverage_percent"], 99.5)

    def test_rejected_coverage_is_reported(self):
        result = stake_diagnostic(100, 70, rejected=True)
        self.assertEqual(result["status"], "coverage_rejected")
        self.assertEqual(result["coverage_percent"], 70.0)


# Test the bounded holder serialization independently from the blockchain client.
SERIALIZER = next(
    node for node in TREE.body
    if isinstance(node, ast.FunctionDef) and node.name == "serialize_holders"
)
SERIALIZER_MODULE = ast.Module(body=[SERIALIZER], type_ignores=[])
serializer_namespace = {"math": __import__("math"), "DISPLAY_HOLDERS": 2}
exec(compile(SERIALIZER_MODULE, "collect.py", "exec"), serializer_namespace)
serialize_holders = serializer_namespace["serialize_holders"]


class HolderSerializationTests(unittest.TestCase):
    def test_keeps_top_holders_and_aggregates_the_rest(self):
        holders, summary = serialize_holders({
            "coldkey-a": 50.0,
            "coldkey-b": 30.0,
            "coldkey-c": 20.0,
        })
        self.assertEqual(len(holders), 3)
        self.assertEqual([h["address"] for h in holders[:2]], ["coldkey-a", "coldkey-b"])
        self.assertEqual(holders[2]["kind"], "aggregate")
        self.assertEqual(holders[2]["count"], 1)
        self.assertEqual(holders[2]["stake"], 20.0)
        self.assertEqual(summary["count"], 3)
        self.assertEqual(summary["total_stake"], 100.0)
        self.assertEqual(summary["displayed_count"], 2)

    def test_discards_invalid_or_non_positive_stakes(self):
        holders, summary = serialize_holders({
            "valid": 10.0,
            "zero": 0.0,
            "negative": -2.0,
            "nan": float("nan"),
            "invalid": "bad",
        })
        self.assertEqual(len(holders), 1)
        self.assertEqual(holders[0]["address"], "valid")
        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["total_stake"], 10.0)


class WorkflowConfigurationTests(unittest.TestCase):
    def test_collection_runs_daily_and_has_manual_trigger(self):
        workflow = Path(".github/workflows/collect.yml").read_text(encoding="utf-8")
        self.assertIn('schedule:', workflow)
        self.assertIn('cron: "17 5 * * *"', workflow)
        self.assertIn("workflow_dispatch:", workflow)

    def test_collection_does_not_deploy_twice(self):
        workflow = Path(".github/workflows/collect.yml").read_text(encoding="utf-8")
        self.assertNotIn("wrangler", workflow)
        self.assertNotIn("CLOUDFLARE_API_TOKEN", workflow)

    def test_collection_rebases_generated_data_onto_latest_main_safely(self):
        workflow = Path(".github/workflows/collect.yml").read_text(encoding="utf-8")
        self.assertIn("git fetch origin main", workflow)
        self.assertIn("git reset --mixed origin/main", workflow)
        self.assertIn("for attempt in 1 2 3", workflow)
        self.assertIn("git push origin HEAD:main", workflow)
        self.assertNotIn("git pull --rebase", workflow)

    def test_production_deploy_fails_when_credentials_are_missing(self):
        workflow = Path(".github/workflows/deploy.yml").read_text(encoding="utf-8")
        self.assertIn("Cloudflare deployment credentials are missing", workflow)
        self.assertIn("exit 1", workflow)



class MapRenderingTests(unittest.TestCase):
    def test_bubble_collision_layout_uses_spatial_grid_not_all_pairs(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn("const cellSize=Math.max(28,maxR*2+4)", html)
        self.assertIn("for(let pass=0;pass<48;pass++)", html)
        self.assertNotIn("pass<180", html)

    def test_map_supports_zoom_pan_and_zoom_dependent_clusters(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn("function renderMapClusters()", html)
        self.assertIn("mapTransform.k<.72", html)
        self.assertIn("pointerdown", html)
        self.assertIn("zoom-in", html)
        self.assertIn("zoom-reset", html)


if __name__ == "__main__":
    unittest.main()
