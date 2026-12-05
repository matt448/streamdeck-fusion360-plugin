import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from test_stage2_events import Event, Timer


class SchedulingDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.event = Event()
        self.messages = []
        self.return_value = None
        self.app = SimpleNamespace(
            version="test-build",
            userInterface=SimpleNamespace(messageBox=self.messages.append),
            registerCustomEvent=lambda event_id: self.event,
            unregisterCustomEvent=lambda event_id: True,
            fireCustomEvent=lambda event_id, payload: self.return_value,
        )
        adsk = ModuleType("adsk")
        adsk.__path__ = []
        adsk.core = ModuleType("adsk.core")
        adsk.core.CustomEventHandler = type("CustomEventHandler", (), {})
        adsk.core.Application = SimpleNamespace(get=lambda: self.app)
        modules = patch.dict(sys.modules, {"adsk": adsk, "adsk.core": adsk.core})
        modules.start()
        self.addCleanup(modules.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        temp_patch = patch("tempfile.gettempdir", return_value=self.temp.name)
        temp_patch.start()
        self.addCleanup(temp_patch.stop)
        script = (
            Path(__file__).resolve().parents[1] / "stage2" /
            "Stage2SchedulingDiagnostic" / "Stage2SchedulingDiagnostic.py"
        )
        spec = importlib.util.spec_from_file_location("scheduling_diagnostic", script)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        timers = patch.object(self.module.threading, "Timer", Timer)
        timers.start()
        self.addCleanup(timers.stop)
        self.addCleanup(self.module._cleanup)

    def records(self):
        return [json.loads(line) for line in Path(self.module._log_path).read_text().splitlines()]

    def test_falsey_return_does_not_suppress_delivery_evidence(self):
        for value in (None, False, True):
            with self.subTest(return_value=value):
                self.return_value = value
                self.module.run({})
                self.event.fire(SimpleNamespace(additionalInfo="main_thread"))
                worker = threading.Thread(
                    target=self.module._fire,
                    args=(self.app, self.module._event_id, "timer_thread"),
                )
                worker.start()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
                self.event.fire(SimpleNamespace(additionalInfo="timer_thread"))
                self.module._summary()
                records = self.records()
                returns = [r for r in records if r["kind"] == "queue_return"]
                self.assertEqual(len(returns), 2)
                self.assertTrue(all(r["return_value_repr"] == repr(value) for r in returns))
                self.assertTrue(all(r["return_type"] == type(value).__name__ for r in returns))
                self.assertNotEqual(returns[0]["caller_thread_id"], returns[1]["caller_thread_id"])
                callbacks = [r for r in records if r["kind"] == "callback"]
                self.assertEqual(len(callbacks), 2)
                self.assertTrue(all(r["on_main_thread"] for r in callbacks))
                self.assertEqual(records[-1]["probes"]["timer_thread"]["callbacks"], 1)
                self.module.stop({})
                self.assertFalse(self.event.handlers)

    def test_queue_exception_is_logged_separately_from_callback_absence(self):
        def queue_error(*args):
            raise RuntimeError("simulated queue error")

        self.app.fireCustomEvent = queue_error
        self.module.run({})
        self.module._summary()
        records = self.records()
        self.assertTrue(any(
            r["kind"] == "queue_error" and "simulated queue error" in r["error"]
            for r in records
        ))
        self.assertEqual(records[-1]["probes"]["main_thread"]["callbacks"], 0)
        self.module.stop({})

    def test_stop_blocks_late_queue_calls_and_callbacks(self):
        self.module.run({})
        event_id = self.module._event_id
        handler = self.event.handlers[0]
        timers = list(self.module._timers)
        self.module.stop({})
        count = len(self.records())
        with patch.object(self.app, "fireCustomEvent") as fire:
            self.module._fire(self.app, event_id, "timer_thread")
            fire.assert_not_called()
        handler.notify(SimpleNamespace(additionalInfo="main_thread"))
        self.assertEqual(len(self.records()), count)
        self.assertTrue(all(timer.canceled for timer in timers))
