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
serializer_namespace = {"math": __import__("math"), "DISPLAY_HOLDERS": 1000}
exec(compile(SERIALIZER_MODULE, "collect.py", "exec"), serializer_namespace)
serialize_holders = serializer_namespace["serialize_holders"]


class HolderSerializationTests(unittest.TestCase):
    def test_keeps_real_holders_individually_below_display_limit(self):
        holders, summary = serialize_holders({"coldkey-a": 50.0, "coldkey-b": 30.0, "coldkey-c": 20.0})
        self.assertEqual(len(holders), 3)
        self.assertEqual([h["address"] for h in holders], ["coldkey-a", "coldkey-b", "coldkey-c"])
        self.assertEqual(summary["count"], 3)
        self.assertEqual(summary["displayed_count"], 3)
        self.assertEqual(summary["other_count"], 0)

    def test_displays_up_to_1000_real_holders_and_aggregates_the_remainder(self):
        stakes = {f"coldkey-{i:04d}": float(2000 - i) for i in range(1500)}
        holders, summary = serialize_holders(stakes)
        self.assertEqual(len(holders), 1001)
        self.assertEqual(summary["count"], 1500)
        self.assertEqual(summary["displayed_count"], 1000)
        self.assertEqual(summary["other_count"], 500)
        self.assertEqual(holders[-1]["kind"], "aggregate")
        self.assertEqual(holders[-1]["count"], 500)
        self.assertEqual(holders[-1]["address"], "__OTHER_HOLDERS__")

    def test_does_not_create_aggregate_when_all_holders_fit(self):
        stakes = {f"coldkey-{i:04d}": float(1000 - i) for i in range(600)}
        holders, summary = serialize_holders(stakes)
        self.assertEqual(len(holders), 600)
        self.assertEqual(summary["count"], 600)
        self.assertEqual(summary["displayed_count"], 600)
        self.assertEqual(summary["other_count"], 0)

    def test_discards_invalid_or_non_positive_stakes(self):
        holders, summary = serialize_holders({"valid": 10.0, "zero": 0.0, "negative": -2.0, "nan": float("nan"), "invalid": "bad"})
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
    def test_map_uses_an_organic_circular_field(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn('<canvas id="map"', html)
        self.assertIn('id="holder-list"', html)
        self.assertIn('id="selection"', html)
        self.assertIn('id="holder-filter"', html)
        self.assertIn('id="holder-sort"', html)
        self.assertIn("const golden=Math.PI*(3-Math.sqrt(5))", html)
        self.assertIn("const cx=w/2,cy=height/2,R=", html)
        self.assertIn("window.__bittenMapsDebug", html)
        self.assertNotRegex(html, r"#map\\s*\\{[^}]*border-radius:50%")

    def test_map_uses_physics_layout_and_visible_transfer_edges(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn("function clusterize(holders,data,netuid)", html)
        self.assertIn("function layout()", html)
        self.assertIn("pass<70", html)
        self.assertIn("grille spatiale", html)
        self.assertIn("ctx.globalAlpha=taoOnly?.12", html)
        self.assertIn("function startIntroAnimation()", html)
        self.assertIn("introFrame=requestAnimationFrame(tick)", html)
        self.assertIn("Dérive légère et permanente", html)
        self.assertIn("Carte affichée ; chargement des relations de transfert en arrière-plan", html)
        self.assertNotIn("ctx.roundRect", html)
        self.assertIn("ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);", html)
        self.assertIn("if(!data||data.complete!==true", html)
        self.assertIn("cumulative depuis le début observé, pas depuis la genèse", html)
        self.assertIn("Les liens indiquent des transferts observés, pas une preuve de contrôle commun.", html)

    def test_map_displays_tao_and_alpha_edges_but_clusters_only_alpha(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn("e.assets.some(a=>a==='alpha'||a==='tao')", html)
        self.assertIn("edges.push({from:e.from,to:e.to,count:Number(e.transfer_count)||1,assets})", html)
        self.assertIn("if(assets.includes('alpha'))union(e.from,e.to)", html)
        self.assertIn("Transfert TAO · pointillé", html)
        self.assertIn("Transfert Alpha · cluster", html)

    def test_transfer_data_uses_versioned_urls_and_fresh_index_headers(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        headers = Path("public/_headers").read_text(encoding="utf-8")
        self.assertIn("json('/data/transfers/index.json')", html)
        self.assertIn("encodeURIComponent(transferIndex.updated)", html)
        self.assertIn("/data/transfers/index.json", headers)
        self.assertIn("no-store, must-revalidate", headers)

    def test_map_keeps_alpha_clusters_readable_and_exposes_tao_as_a_separate_layer(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn('id="toggle-tao"', html)
        self.assertIn("showTaoLinks=false", html)
        self.assertIn("allEdges.filter(e=>e.assets.includes('alpha')||(showTaoLinks&&e.assets.includes('tao')))", html)
        self.assertIn("function rebuildDetail()", html)
        self.assertIn("clusters Alpha", html)
        self.assertIn("Afficher les relations TAO", html)

    def test_map_has_search_selection_pan_and_zoom(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        for feature in ("function selectedDetails(n)", "function renderList()", "function zoomAt(sx,sy,k)",
                        "pointerdown", "pointermove", "pointerup", "addEventListener('wheel'",
                        "wallet-index/", "holder-filter", "holder-sort"):
            self.assertIn(feature, html)

    def test_intermediate_addresses_are_visually_distinct_from_holders(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertIn("unknown_counterparty", html)
        self.assertIn("transfer_only", html)
        self.assertIn("Adresse intermédiaire", html)
        self.assertIn("hidden_holder", html)

    def test_map_does_not_use_radial_layout_or_animated_physics(self):
        html = Path("public/index.html").read_text(encoding="utf-8")
        self.assertNotIn("requestAnimationFrame(animateMap)", html)
        self.assertNotIn("function makeSpatialGrid(nodes,cellSize)", html)
        self.assertNotRegex(html, r"#map\s*\{[^}]*border-radius:50%")


if __name__ == "__main__":
    unittest.main()


class FullHolderKnowledgeTests(unittest.TestCase):
    def test_full_holder_addresses_include_small_holders_beyond_display_limit(self):
        source = Path("collect.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "full_holder_addresses")
        namespace = {"math": __import__("math")}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "collect.py", "exec"), namespace)
        rows = {f"holder-{i}": 1001-i for i in range(1001)}
        rows.update({"zero": 0, "invalid": float("nan")})
        holders = namespace["full_holder_addresses"](rows)
        self.assertEqual(len(holders), 1001)
        self.assertIn("holder-1000", holders)
        self.assertNotIn("zero", holders)
        self.assertNotIn("invalid", holders)
        self.assertEqual(holders, sorted(holders))
