import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest


script = Path(__file__).resolve().parents[1] / "stage1" / "Stage1Snapshot" / "Stage1Snapshot.py"
spec = importlib.util.spec_from_file_location("stage1_snapshot", script)
snapshot_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot_module)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.app = SimpleNamespace(
            version="test-build",
            activeProduct=SimpleNamespace(objectType="test::Product"),
            activeDocument=SimpleNamespace(name="Fixture"),
            userInterface=SimpleNamespace(activeWorkspace=SimpleNamespace(
                id="raw-workspace-id", name="PCB", productType="raw-product-type"
            )),
        )

    def electronics(self, matches=(), failure=None):
        def caster(name):
            def cast(product):
                self.assertIs(product, self.app.activeProduct)
                self.calls.append(name)
                if name == failure:
                    raise RuntimeError("simulated cast failure")
                return object() if name in matches else None
            return SimpleNamespace(cast=cast)
        return SimpleNamespace(**{
            name: caster(name) for name in ("Board", "Schematic", "Library", "EcadDesign", "Design")
        })

    def test_classifies_each_cast_and_records_raw_identifiers(self):
        for name, expected in (
            ("Board", "pcb"), ("Schematic", "schematic"),
            ("Library", "library"), ("EcadDesign", "ecad_design"),
            ("Design", "mechanical_design"),
        ):
            with self.subTest(name=name):
                self.calls.clear()
                result = snapshot_module.collect_snapshot(
                    self.app, self.electronics((name,)), self.electronics((name,))
                )
                self.assertEqual(result["classification"], expected)
                self.assertEqual(len(self.calls), 5)
                self.assertEqual(result["casts"][name]["status"], "matched")
                self.assertEqual(result["active_product_type"], "test::Product")
                self.assertEqual(result["workspace"]["id"], "raw-workspace-id")
                self.assertEqual(result["workspace"]["productType"], "raw-product-type")
                self.assertEqual(result["document_name"], "Fixture")

    def test_workspace_label_does_not_classify_product(self):
        result = snapshot_module.collect_snapshot(self.app, self.electronics(), self.electronics())
        self.assertEqual(result["classification"], "unknown")
        self.assertEqual(result["workspace"]["name"], "PCB")

    def test_no_active_product_workspace_or_document(self):
        self.app.activeProduct = None
        self.app.activeDocument = None
        self.app.userInterface.activeWorkspace = None
        result = snapshot_module.collect_snapshot(self.app, self.electronics(), self.electronics())
        self.assertEqual(result["classification"], "unknown")
        self.assertIsNone(result["workspace"])
        self.assertIsNone(result["active_product_type"])
        self.assertIsNone(result["document_name"])
        self.assertFalse(self.calls)
        self.assertTrue(all(cast["status"] == "not_attempted" for cast in result["casts"].values()))

    def test_cast_error_is_visible_and_other_casts_are_attempted(self):
        result = snapshot_module.collect_snapshot(
            self.app, self.electronics(("Board",), failure="Schematic"), self.electronics()
        )
        self.assertEqual(result["classification"], "unknown")
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(result["casts"]["Schematic"]["status"], "error")
        self.assertIn("simulated cast failure", result["errors"][0]["traceback"])

    def test_ambiguous_casts_are_reported_not_classified(self):
        result = snapshot_module.collect_snapshot(
            self.app, self.electronics(("Board", "EcadDesign")), self.electronics()
        )
        self.assertEqual(result["classification"], "unknown")
        self.assertEqual(result["errors"][0]["operation"], "classification")

    def test_design_and_electronics_match_is_ambiguous(self):
        result = snapshot_module.collect_snapshot(
            self.app, self.electronics(("Board",)), self.electronics(("Design",))
        )
        self.assertEqual(result["classification"], "unknown")
        self.assertEqual(result["casts"]["Design"]["status"], "matched")
        self.assertEqual(result["errors"][0]["operation"], "classification")

    def test_design_cast_failure_prevents_electronics_classification(self):
        result = snapshot_module.collect_snapshot(
            self.app, self.electronics(("Board",)), self.electronics(failure="Design")
        )
        self.assertEqual(result["classification"], "unknown")
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(result["casts"]["Design"]["status"], "error")
        self.assertIn("simulated cast failure", result["errors"][0]["traceback"])
