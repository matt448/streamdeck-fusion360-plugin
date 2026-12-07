import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class Event:
    def __init__(self):
        self.handlers = []

    def add(self, handler):
        self.handlers.append(handler)
        return True

    def remove(self, handler):
        self.handlers.remove(handler)
        return True

    def fire(self, args=None):
        for handler in list(self.handlers):
            handler.notify(args)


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

    def add(self, command):
        self.items.append(command)
        return True


class Board:
    isValid = True
    objectType = "adsk::electron::Board"

    def __init__(self):
        self.executed = []

    def createCommandInput(self):
        self.command_input = CommandInput()
        return self.command_input

    def executeCommands(self, command_input):
        self.executed.extend(command_input.items)
        command = command_input.items[0]
        message = SimpleNamespace(
            commandIndex=0, command=command, severity=1, text="ok"
        )
        return SimpleNamespace(
            success=True,
            rolledBack=False,
            startedCommandCount=1,
            commandResults=Collection([SimpleNamespace(
                commandIndex=0,
                command=command,
                status=1,
                messages=Collection([message]),
            )]),
            messages=Collection([message]),
        )


class Stage7AddinTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.document = SimpleNamespace(
            name="test-pcb",
            creationId="pcb-a",
            isValid=True,
            board=self.board,
        )
        self.board.parentDocument = self.document
        self.messages = []
        self.ui = SimpleNamespace(
            activeWorkspace=SimpleNamespace(
                id="BoardLayoutEnvironement",
                productType="ElectronPcbDocProductType",
            ),
            messageBox=self.messages.append,
        )
        self.app = SimpleNamespace(
            activeDocument=self.document,
            activeProduct=self.board,
            documents=SimpleNamespace(
                count=1,
                item=lambda index: (self.document,)[index],
            ),
            userInterface=self.ui,
            version="test-build",
        )
        self.events = {}
        for owner, names in (
            (self.app, (
                "documentActivating", "documentActivated", "documentDeactivating",
                "documentDeactivated", "documentClosing", "documentClosed",
            )),
            (self.ui, (
                "workspacePreActivate", "workspaceActivated",
                "workspacePreDeactivate", "workspaceDeactivated",
            )),
        ):
            for name in names:
                event = Event()
                self.events[name] = event
                setattr(owner, name, event)
        self.custom_events = {}
        self.queued = []
        self.app.registerCustomEvent = self.register_custom_event
        self.app.unregisterCustomEvent = self.unregister_custom_event
        self.app.fireCustomEvent = self.queue_custom_event

        adsk = ModuleType("adsk")
        adsk.__path__ = []
        adsk.core = ModuleType("adsk.core")
        adsk.core.Application = SimpleNamespace(get=lambda: self.app)
        adsk.core.DocumentEventHandler = type("DocumentEventHandler", (), {})
        adsk.core.WorkspaceEventHandler = type("WorkspaceEventHandler", (), {})
        adsk.core.CustomEventHandler = type("CustomEventHandler", (), {})
        adsk.electron = ModuleType("adsk.electron")
        adsk.electron.BoardDocument = SimpleNamespace(
            cast=lambda document: document if hasattr(document, "board") else None
        )
        adsk.electron.Board = SimpleNamespace(
            cast=lambda product: product if isinstance(product, Board) else None
        )
        self.modules = patch.dict(sys.modules, {
            "adsk": adsk,
            "adsk.core": adsk.core,
            "adsk.electron": adsk.electron,
        })
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        temp_patch = patch("tempfile.gettempdir", return_value=self.temp.name)
        temp_patch.start()
        self.addCleanup(temp_patch.stop)

        path = (
            Path(__file__).resolve().parents[1]
            / "stage7" / "Stage7Dispatch" / "Stage7Dispatch.py"
        )
        spec = importlib.util.spec_from_file_location("stage7_addin", path)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def register_custom_event(self, event_id):
        event = Event()
        self.custom_events[event_id] = event
        return event

    def unregister_custom_event(self, event_id):
        del self.custom_events[event_id]
        return True

    def queue_custom_event(self, event_id, request_id):
        self.queued.append((event_id, request_id))
        return False

    def records(self):
        path = Path(self.module._log_path)
        return [json.loads(line) for line in path.read_text().splitlines()]

    def fire_queued_action(self):
        event_id, request_id = self.queued[0]
        self.custom_events[event_id].fire(SimpleNamespace(additionalInfo=request_id))

    def tearDown(self):
        if self.module._running:
            self.module.stop({})

    def test_fixed_ratsnest_executes_on_the_current_disposable_board(self):
        self.module.run({})
        self.assertEqual(self.messages, [])
        self.fire_queued_action()
        self.assertEqual(self.board.executed, ["RATSNEST;"])
        self.assertEqual(len(self.messages), 1)
        self.assertIn("succeeded", self.messages[0])
        results = [
            record for record in self.records()
            if record.get("kind") == "action_result"
            and record.get("status") == "succeeded"
        ]
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["execution"]["batch"]["success"])

    def test_context_reader_accepts_other_board_names_but_standalone_stays_fixture_only(self):
        self.document.name = "another-pcb"
        context = self.module._current_context()
        self.assertEqual(context["document_id"], "pcb-a")
        self.assertEqual(context["document_name"], "another-pcb")
        self.module.run({})
        self.assertFalse(self.queued)
        self.assertFalse(self.board.executed)
        self.assertIn("test-pcb", self.records()[-1]["error"])

    def test_document_switch_cancels_before_custom_event_callback(self):
        self.module.run({})
        self.events["documentActivating"].fire(SimpleNamespace(document=None))
        self.fire_queued_action()
        self.assertFalse(self.board.executed)
        results = [
            record for record in self.records()
            if record.get("kind") == "action_result"
            and record.get("status") == "cancelled"
        ]
        self.assertEqual(len(results), 1)

    def test_missing_document_owned_board_uses_matching_active_board(self):
        self.document.board = None
        self.module.run({})
        self.assertEqual(len(self.queued), 1)
        context_records = [
            record for record in self.records()
            if record.get("kind") == "context_ready"
        ]
        self.assertEqual(len(context_records), 1)
        self.assertEqual(context_records[0]["board_source"], "active_product")
        self.assertEqual(
            context_records[0]["board_source_reason"], "BoardDocument.board returned None"
        )
        self.fire_queued_action()
        self.assertEqual(self.board.executed, ["RATSNEST;"])

    def test_invalid_document_board_uses_matching_active_board(self):
        invalid_board = Board()
        invalid_board.isValid = False
        self.document.board = invalid_board
        self.module.run({})
        self.assertEqual(len(self.queued), 1)
        self.fire_queued_action()
        self.assertEqual(self.board.executed, ["RATSNEST;"])

    def test_active_board_from_different_document_is_rejected(self):
        invalid_board = Board()
        invalid_board.isValid = False
        self.document.board = invalid_board
        self.board.parentDocument = SimpleNamespace(
            creationId="other-document",
            isValid=True,
        )
        self.module.run({})
        self.assertFalse(self.queued)
        failures = [
            record for record in self.records()
            if record.get("kind") == "startup_failed"
        ]
        self.assertEqual(len(failures), 1)
        self.assertIn(
            "The active Board belongs to a different document", failures[0]["error"]
        )
        self.assertEqual(failures[0]["cleanup_errors"], [])
