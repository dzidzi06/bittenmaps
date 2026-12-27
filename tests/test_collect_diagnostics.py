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


if __name__ == "__main__":
    unittest.main()
