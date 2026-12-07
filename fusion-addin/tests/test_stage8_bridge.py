import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from test_stage8_transport import transport as real_transport


ROOT = Path(__file__).resolve().parents[1]
BRIDGE_PATH = ROOT / "stage8" / "Stage8Bridge" / "Stage8Bridge.py"
DISPATCHER_PATH = ROOT / "stage7" / "Stage7Dispatch" / "dispatcher.py"


class Event:
    def __init__(self):
        self.handlers = []

    def add(self, handler):
        self.handlers.append(handler)
        return True

    def fire(self, args):
        for handler in list(self.handlers):
            handler.notify(args)


def load_dispatcher():
    spec = importlib.util.spec_from_file_location(
        "stage8_bridge_dispatcher", DISPATCHER_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.messages = []
        self.events = {}
        self.queued = []
        self.executed = []
        self.fail_transport_start = False
        self.app = SimpleNamespace(
            version="test-build",
            userInterface=SimpleNamespace(messageBox=self.messages.append),
            registerCustomEvent=self.register_custom_event,
            unregisterCustomEvent=self.unregister_custom_event,
            fireCustomEvent=self.fire_custom_event,
        )
        self.custom_events = {}

        adsk = ModuleType("adsk")
        adsk.__path__ = []
        adsk.core = ModuleType("adsk.core")
        adsk.core.Application = SimpleNamespace(get=lambda: self.app)
        adsk.core.CustomEventHandler = type("CustomEventHandler", (), {})
        adsk.electron = ModuleType("adsk.electron")
        self.adsk_patch = patch.dict(sys.modules, {
            "adsk": adsk,
            "adsk.core": adsk.core,
            "adsk.electron": adsk.electron,
        })
        self.adsk_patch.start()
        self.addCleanup(self.adsk_patch.stop)

        spec = importlib.util.spec_from_file_location(
            "stage8_bridge_test_{}".format(uuid.uuid4().hex), BRIDGE_PATH
        )
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

        self.log_dir = Path(self.temp.name)
        self.original_initialize_log = self.module._initialize_log
        self.module._initialize_log = lambda app: self.initialize_log()
        self.addCleanup(setattr, self.module, "_initialize_log", self.original_initialize_log)
        self.module._write = self.original_write

        self.snapshot = {
            "classification": "pcb",
            "document_name": "test-pcb",
            "active_product_type": "adsk::electron::Board",
            "workspace": {
                "id": "BoardLayoutEnvironement",
                "name": "PCB",
                "productType": "ElectronPcbDocProductType",
            },
            "document_identity": {"status": "unique", "creation_id": "pcb-1"},
            "product_document_identity": {
                "status": "unique",
                "creation_id": "pcb-1",
            },
            "errors": [],
        }
        self.stage2 = SimpleNamespace(
            handlers=[],
            _custom_event_id=None,
            _running=False,
        )
        self.stage2._run = self.start_observer
        self.stage2.stop = self.stop_observer

        self.stage6 = SimpleNamespace(ContextObserver=lambda: object(), _engine=None)
        self.stage7 = SimpleNamespace(
            _current_context=lambda: {
                "document_id": "pcb-1",
                "is_pcb": True,
                "board": "fake-board",
            }
        )
        self.stage3 = SimpleNamespace(_execute_batch=self.execute_batch)
        self.dispatcher_module = load_dispatcher()
        self.transport_module = ModuleType("stage8_transport_mock")
        self.transport_module.DEFAULT_PORT = 47653
        self.transport_module.PROTOCOL_VERSION = 1
        self.transport_module.BridgeState = real_transport.BridgeState
        self.transport_module.ActionRequestStore = real_transport.ActionRequestStore
        self.transport_module.TransportServer = self.make_transport_server
        self.security_module = SimpleNamespace(
            auth_token_path=lambda: "test-token-path",
            load_or_create_auth_token=lambda path: "t" * 43,
        )

        self.load_dependencies_patch = patch.object(
            self.module, "_load_dependencies", side_effect=self.load_dependencies
        )
        self.load_dependencies_patch.start()
        self.addCleanup(self.load_dependencies_patch.stop)
        self.load_module_patch = patch.object(
            self.module, "_load_module", side_effect=self.load_module
        )
        self.load_module_patch.start()
        self.addCleanup(self.load_module_patch.stop)

    def initialize_log(self):
        self.module._log_path = str(self.log_dir / "stage-8-test.jsonl")
        self.module._sequence = 0
        self.module._session_id = "session-1"

    def original_write(self, record):
        self.module._sequence += 1
        record["sequence"] = self.module._sequence
        record["session_id"] = self.module._session_id
        with open(self.module._log_path, "a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record) + "\n")

    def load_dependencies(self):
        self.module._stage2 = self.stage2
        self.module._stage6 = self.stage6
        self.module._stage7 = self.stage7
        self.module._stage3 = self.stage3

    def load_module(self, name, path):
        if name == "stage8_security":
            return self.security_module
        if name == "stage8_transport":
            return self.transport_module
        if name == "stage8_dispatcher":
            return self.dispatcher_module
        raise AssertionError("Unexpected module load: " + name)

    def make_transport_server(self, **kwargs):
        self.server = SimpleNamespace(
            state=kwargs["state"],
            requests=kwargs["requests"],
            submit_action=kwargs["submit_action"],
            started=False,
            stopped=False,
        )

        def start():
            if self.fail_transport_start:
                raise OSError("port is occupied")
            self.server.started = True
            self.server.state.bind_publisher(lambda event: None)

        def stop():
            self.server.stopped = True

        self.server.start = start
        self.server.stop = stop
        return self.server

    def register_custom_event(self, event_id):
        event = Event()
        self.custom_events[event_id] = event
        return event

    def unregister_custom_event(self, event_id):
        del self.custom_events[event_id]
        return True

    def fire_custom_event(self, event_id, request_id):
        self.queued.append((event_id, request_id))
        return False

    def start_observer(
        self, context, context_observer, record_callback, show_notifications
    ):
        self.assertFalse(show_notifications)
        self.stage2._running = True
        self.stage2.record_callback = record_callback
        record_callback({"kind": "started", "snapshot": self.snapshot})
        record_callback({
            "kind": "recheck_started",
            "transition_id": "transition-1",
        })
        record_callback({
            "kind": "recheck_result",
            "transition_id": "transition-1",
            "outcome": "settled",
            "snapshot": self.snapshot,
        })

    def stop_observer(self, context):
        self.stage2._running = False
        self.stage2.record_callback({"kind": "stopped"})

    def execute_batch(self, board, batch, save):
        self.executed.append(board)
        batch.update(success=True, status="complete", board=board)
        save()

    def records(self):
        return [
            json.loads(line)
            for line in Path(self.module._log_path).read_text().splitlines()
        ]

    def test_timed_out_context_stays_unavailable_until_fresh_recovery_settles(self):
        self.module.run({})
        callback = self.stage2.record_callback
        callback({"kind": "event", "event": "commandTerminated", "snapshot": self.snapshot})
        callback({"kind": "recheck_started", "transition_id": "timed-out"})
        callback({
            "kind": "recheck_result", "transition_id": "timed-out",
            "outcome": "timed_out", "reason": "Fusion did not become idle",
        })
        state = self.module._state.snapshot()
        self.assertEqual(state["context_state"], "unknown")
        self.assertFalse(state["capabilities"]["ratsnest"]["available"])
        callback({"kind": "recheck_started", "transition_id": "fresh-recovery"})
        state = self.module._state.snapshot()
        self.assertEqual(state["context_state"], "transitioning")
        self.assertFalse(state["capabilities"]["ratsnest"]["available"])
        callback({
            "kind": "recheck_result", "transition_id": "fresh-recovery",
            "outcome": "settled", "snapshot": self.snapshot,
        })
        state = self.module._state.snapshot()
        self.assertEqual(state["context_state"], "settled")
        self.assertTrue(state["capabilities"]["ratsnest"]["available"])

    def test_another_board_name_can_dispatch_guarded_ratsnest(self):
        self.snapshot["document_name"] = "another-pcb"
        self.module.run({})
        state = self.module._state.snapshot()
        self.assertTrue(state["capabilities"]["ratsnest"]["available"])
        request = {
            "request_id": str(uuid.uuid4()), "action": "ratsnest",
            "session_id": state["session_id"], "transition_id": state["transition_id"],
            "document_id": state["context"]["document_id"], "generation": state["generation"],
        }
        self.module._requests.reserve(request)
        self.assertEqual(self.server.submit_action(request)["status"], "queued")
        event_id, request_id = self.queued[0]
        self.custom_events[event_id].fire(SimpleNamespace(additionalInfo=request_id))
        self.assertEqual(self.executed, ["fake-board"])

    def test_settled_context_accepts_only_guarded_action_and_stops_cleanly(self):
        self.module.run({})
        self.assertTrue(self.server.started)
        state = self.module._state.snapshot()
        self.assertTrue(state["capabilities"]["ratsnest"]["available"])
        self.assertFalse(self.messages)

        request = {
            "request_id": str(uuid.uuid4()),
            "action": "ratsnest",
            "session_id": state["session_id"],
            "transition_id": state["transition_id"],
            "document_id": state["context"]["document_id"],
            "generation": state["generation"],
        }
        self.module._requests.reserve(request)
        queued = self.server.submit_action(request)
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(self.queued[0][1], request["request_id"])

        event_id, request_id = self.queued[0]
        self.custom_events[event_id].fire(
            SimpleNamespace(additionalInfo=request_id)
        )
        result = self.module._requests.get(request_id)["result"]
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["execution"]["batch"]["input_commands"], ["RATSNEST;"])
        self.assertEqual(self.executed, ["fake-board"])
        self.assertNotIn("t" * 43, Path(self.module._log_path).read_text())

        self.module.stop({})
        self.assertTrue(self.server.stopped)
        self.assertFalse(self.custom_events)
        self.assertIsNone(self.module._state)
        self.assertEqual(self.records()[-1]["kind"], "stopped")

    def test_context_transition_cancels_queued_action_before_callback(self):
        self.module.run({})
        state = self.module._state.snapshot()
        request = {
            "request_id": str(uuid.uuid4()),
            "action": "ratsnest",
            "session_id": state["session_id"],
            "transition_id": state["transition_id"],
            "document_id": state["context"]["document_id"],
            "generation": state["generation"],
        }
        self.module._requests.reserve(request)
        self.server.submit_action(request)

        self.stage2.record_callback({
            "kind": "event",
            "event": "documentActivating",
            "snapshot": self.snapshot,
        })
        event_id, request_id = self.queued[0]
        self.custom_events[event_id].fire(
            SimpleNamespace(additionalInfo=request_id)
        )

        result = self.module._requests.get(request_id)["result"]
        self.assertEqual(result["status"], "cancelled")
        self.assertFalse(self.executed)
        current = self.module._state.snapshot()
        self.assertEqual(current["context_state"], "transitioning")
        self.assertFalse(current["capabilities"]["ratsnest"]["available"])
        self.module.stop({})

    def test_port_startup_failure_unregisters_event_and_reports_error(self):
        self.fail_transport_start = True
        self.module.run({})
        self.assertFalse(self.custom_events)
        self.assertFalse(self.module._running)
        self.assertTrue(self.server.stopped)
        failures = [
            record for record in self.records()
            if record["kind"] == "startup_failed"
        ]
        self.assertEqual(len(failures), 1)
        self.assertIn("port is occupied", failures[0]["error"])
        self.assertTrue(self.messages)


if __name__ == "__main__":
    unittest.main()
