import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import test_stage3_commands as stage3_tests


class UpdateTests(unittest.TestCase):
    def setUp(self):
        stage3_tests.CommandTests.setUp(self)
        self.inputs = [("test-pcb", False), ("UPDATE", False)]
        script = Path(__file__).resolve().parents[1] / "stage4" / "Stage4Update" / "Stage4Update.py"
        spec = importlib.util.spec_from_file_location("stage4_update", script)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def report(self):
        path = sorted(Path(self.temp.name).rglob("stage-4-*.json"))[-1]
        return json.loads(path.read_text())

    def test_update_logs_results_without_claiming_library_change_or_capability(self):
        self.module.run({})
        report = self.report()
        self.assertEqual(self.board.executed, ["UPDATE;"])
        self.assertEqual(report["outcome"], "completed")
        self.assertTrue(report["disposable_pair_confirmed"])
        self.assertTrue(report["manual_noninteractive_confirmed"])
        self.assertEqual(report["library_change_effect"], "not_verified")
        self.assertEqual(report["capability_status"], "unverified")
        batch = report["batches"][0]
        self.assertTrue(batch["stopOnError"])
        self.assertTrue(batch["rollbackOnError"])
        self.assertEqual(batch["commandResults"][0]["messages"][0]["text"], "warning")
        self.assertEqual(batch["messages"][1]["commandIndex"], -1)
        self.assertEqual(report["post_snapshot"]["classification"], "pcb")

    def test_cancel_at_either_confirmation_never_executes(self):
        for answers in ([("", True)], [("test-pcb", False), ("", True)]):
            with self.subTest(answers=answers):
                self.inputs = list(answers)
                self.module.run({})
                self.assertEqual(self.report()["outcome"], "canceled")
                self.assertFalse(self.board.executed)

    def test_incorrect_authorization_never_executes(self):
        for answers in (
            [("production", False)],
            [("test-pcb", False), ("UPDATE;", False)],
        ):
            with self.subTest(answers=answers):
                self.inputs = list(answers)
                self.module.run({})
                self.assertEqual(self.report()["outcome"], "failed")
                self.assertFalse(self.board.executed)

    def test_context_is_rechecked_after_both_prompts(self):
        for changed_prompt in (1, 2):
            with self.subTest(changed_prompt=changed_prompt):
                self.app.activeDocument = SimpleNamespace(name="test-pcb")
                self.inputs = [("test-pcb", False), ("UPDATE", False)]
                calls = []

                def confirm(*args):
                    calls.append(args)
                    answer = self.inputs.pop(0)
                    if len(calls) == changed_prompt:
                        self.app.activeDocument = SimpleNamespace(name="production")
                    return answer

                self.ui.inputBox = confirm
                self.module.run({})
                self.assertEqual(self.report()["outcome"], "failed")
                self.assertFalse(self.board.executed)
                self.assertEqual(len(calls), changed_prompt)

    def test_non_board_is_refused_before_authorization(self):
        self.app.activeProduct = SimpleNamespace(objectType="adsk::fusion::Design")
        self.module.run({})
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(len(self.inputs), 2)
        self.assertFalse(self.board.executed)

    def test_failed_update_preserves_rollback_messages_and_error(self):
        self.board.fail = True
        self.module.run({})
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertEqual(self.board.executed, ["UPDATE;"])
        batch = report["batches"][0]
        self.assertFalse(batch["success"])
        self.assertTrue(batch["rolledBack"])
        self.assertEqual(batch["commandResults"][0]["status"], "2")
        self.assertIn("command batch failed", report["error"])
        self.assertTrue(self.messages)
