import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class Collection:
    def __init__(self, items):
        self.items = items

    @property
    def count(self):
        return len(self.items)

    def item(self, index):
        return self.items[index]


class CommandInput(Collection):
    def __init__(self):
        super().__init__([])
        self.stopOnError = False
        self.rollbackOnError = False
        self.add_success = True

    def add(self, command):
        if self.add_success:
            self.items.append(command)
        return self.add_success


class Board:
    isValid = True
    objectType = "adsk::electron::Board"

    def __init__(self):
        self.executed = []
        self.fail = False
        self.input = None

    def createCommandInput(self):
        self.input = CommandInput()
        return self.input

    def executeCommands(self, command_input):
        self.executed.extend(command_input.items)
        command = command_input.items[0]
        message = SimpleNamespace(commandIndex=0, command=command, severity=1, text="warning")
        batch_message = SimpleNamespace(commandIndex=-1, command="", severity=0, text="batch info")
        return SimpleNamespace(
            success=not self.fail, rolledBack=self.fail, startedCommandCount=1,
            commandResults=Collection([SimpleNamespace(
                commandIndex=0, command=command, status=2 if self.fail else 1,
                messages=Collection([message]),
            )]),
            messages=Collection([message, batch_message]),
        )


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.messages = []
        self.inputs = [("test-pcb", False), ("RATSNEST", False)]
        self.ui = SimpleNamespace(
            messageBox=self.messages.append, inputBox=lambda *args: self.inputs.pop(0),
            activeWorkspace=SimpleNamespace(id="pcb-id", name="PCB", productType="pcb-type"),
        )
        self.app = SimpleNamespace(
            activeProduct=self.board, activeDocument=SimpleNamespace(name="test-pcb"),
            userInterface=self.ui, version="test-build",
        )
        adsk = ModuleType("adsk")
        adsk.__path__ = []
        adsk.core = ModuleType("adsk.core")
        adsk.core.Application = SimpleNamespace(get=lambda: self.app)
        adsk.electron = ModuleType("adsk.electron")
        adsk.electron.Board = SimpleNamespace(
            cast=lambda product: product if isinstance(product, Board) else None
        )
        for name in ("Schematic", "Library", "EcadDesign"):
            setattr(adsk.electron, name, SimpleNamespace(cast=lambda product: None))
        adsk.electron.EcadCommandStatuses = SimpleNamespace(**{
            name: i for i, name in enumerate((
                "SucceededEcadCommandStatus", "SucceededWithWarningEcadCommandStatus",
                "FailedEcadCommandStatus", "NotExecutedEcadCommandStatus",
            ))
        })
        adsk.electron.EcadCommandMessageSeverities = SimpleNamespace(**{
            name: i for i, name in enumerate((
                "InfoEcadCommandMessageSeverity", "WarningEcadCommandMessageSeverity",
                "ErrorEcadCommandMessageSeverity",
            ))
        })
        adsk.fusion = ModuleType("adsk.fusion")
        adsk.fusion.Design = SimpleNamespace(cast=lambda product: None)
        self.electronics = adsk.electron
        modules = patch.dict(sys.modules, {
            "adsk": adsk, "adsk.core": adsk.core,
            "adsk.electron": adsk.electron, "adsk.fusion": adsk.fusion,
        })
        modules.start()
        self.addCleanup(modules.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        temp_patch = patch("tempfile.gettempdir", return_value=self.temp.name)
        temp_patch.start()
        self.addCleanup(temp_patch.stop)
        script = Path(__file__).resolve().parents[1] / "stage3" / "Stage3Commands" / "Stage3Commands.py"
        spec = importlib.util.spec_from_file_location("stage3_commands", script)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def report(self):
        path = sorted(Path(self.temp.name).rglob("stage-3-*.json"))[-1]
        return json.loads(path.read_text())

    def test_both_batches_preserve_policies_statuses_and_all_messages(self):
        self.module.run({})
        report = self.report()
        self.assertEqual(self.board.executed, ["DISPLAY ALL;", "RATSNEST;"])
        self.assertEqual(report["outcome"], "completed")
        for batch in report["batches"]:
            self.assertTrue(batch["stopOnError"])
            self.assertTrue(batch["rollbackOnError"])
            self.assertTrue(batch["success"])
            self.assertFalse(batch["rolledBack"])
            self.assertEqual(batch["startedCommandCount"], 1)
            self.assertEqual(batch["commandResults"][0]["status"], "1")
            self.assertEqual(batch["commandResults"][0]["messages"][0]["text"], "warning")
            self.assertEqual(batch["messages"][1]["commandIndex"], -1)
            self.assertEqual(batch["messages"][1]["text"], "batch info")

    def test_wrong_fixture_missing_product_and_invalid_board_do_not_execute(self):
        for case in ("wrong_name", "no_document", "no_product", "not_board", "invalid"):
            with self.subTest(case=case):
                self.app.activeDocument = SimpleNamespace(name="test-pcb")
                self.app.activeProduct = self.board
                self.board.isValid = True
                if case == "wrong_name":
                    self.app.activeDocument.name = "production"
                elif case == "no_document":
                    self.app.activeDocument = None
                elif case == "no_product":
                    self.app.activeProduct = None
                elif case == "not_board":
                    self.app.activeProduct = SimpleNamespace(objectType="adsk::fusion::Design")
                else:
                    self.board.isValid = False
                self.module.run({})
                self.assertEqual(self.report()["outcome"], "failed")
                self.assertFalse(self.board.executed)

    def test_cancel_before_execution_and_cancel_ratsnest_are_explicit(self):
        self.inputs = [("", True)]
        self.module.run({})
        self.assertEqual(self.report()["outcome"], "canceled")
        self.assertFalse(self.board.executed)
        self.inputs = [("test-pcb", False), ("", True)]
        self.module.run({})
        self.assertEqual(self.report()["outcome"], "display_only")
        self.assertEqual(self.board.executed, ["DISPLAY ALL;"])

    def test_failed_display_logs_rollback_and_does_not_offer_ratsnest(self):
        self.board.fail = True
        self.module.run({})
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertTrue(report["batches"][0]["rolledBack"])
        self.assertFalse(report["batches"][0]["success"])
        self.assertEqual(self.board.executed, ["DISPLAY ALL;"])
        self.assertEqual(len(self.inputs), 1)

    def test_state_change_during_confirmation_prevents_execution(self):
        def confirm(*args):
            self.app.activeDocument = SimpleNamespace(name="production")
            return "test-pcb", False

        self.ui.inputBox = confirm
        self.module.run({})
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertFalse(self.board.executed)

    def test_failed_add_never_executes_batch(self):
        command_input = CommandInput()
        command_input.add_success = False
        self.board.createCommandInput = lambda: command_input
        with self.assertRaisesRegex(RuntimeError, "add failed"):
            self.module._execute_batch(self.board, {"input_commands": ["DISPLAY ALL;"]}, lambda: None)
        self.assertFalse(self.board.executed)

    def test_state_is_rechecked_before_ratsnest_too(self):
        def confirm(*args):
            answer = self.inputs.pop(0)
            if answer[0] == "RATSNEST":
                self.app.activeProduct = None
            return answer

        self.ui.inputBox = confirm
        self.module.run({})
        self.assertEqual(self.report()["outcome"], "failed")
        self.assertEqual(self.board.executed, ["DISPLAY ALL;"])

    def test_incomplete_result_shape_is_not_reported_as_success(self):
        execute = self.board.executeCommands

        def incomplete_result(command_input):
            result = execute(command_input)
            result.commandResults = Collection([])
            return result

        self.board.executeCommands = incomplete_result
        self.module.run({})
        report = self.report()
        self.assertEqual(report["outcome"], "failed")
        self.assertIn("result count differs", report["error"])
        self.assertEqual(self.board.executed, ["DISPLAY ALL;"])
