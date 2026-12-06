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
        self.fail_add = False
        self.fail_remove = False

    def add(self, handler):
        if self.fail_add:
            return False
        self.handlers.append(handler)
        return True

    def remove(self, handler):
        if self.fail_remove:
            return False
        self.handlers.remove(handler)
        return True

    def fire(self, args=None):
        for handler in list(self.handlers):
            handler.notify(args)


class Timer:
    def __init__(self, interval, function, args=()):
        self.interval = interval
        self.function = function
        self.args = args
        self.canceled = False

    def start(self):
        pass

    def cancel(self):
        self.canceled = True


class EventTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.errors = []
        self.ui = SimpleNamespace(messageBox=self.messages.append, activeWorkspace=None)
        self.app = SimpleNamespace(
            userInterface=self.ui, version="test-build", activeProduct=None,
            activeDocument=None, log=self.errors.append,
        )
        self.events = {}
        for owner, names in (
            (self.ui, ("workspacePreActivate", "workspaceActivated",
                       "workspacePreDeactivate", "workspaceDeactivated")),
            (self.app, ("documentActivating", "documentActivated",
                        "documentDeactivating", "documentDeactivated", "documentClosing")),
        ):
            for name in names:
                self.events[name] = Event()
                setattr(owner, name, self.events[name])
        adsk = ModuleType("adsk")
        adsk.__path__ = []
        adsk.core = ModuleType("adsk.core")
        adsk.core.WorkspaceEventHandler = type("WorkspaceEventHandler", (), {})
        adsk.core.DocumentEventHandler = type("DocumentEventHandler", (), {})
        adsk.core.CustomEventHandler = type("CustomEventHandler", (), {})
        adsk.core.Application = SimpleNamespace(get=lambda: self.app)
        adsk.electron = ModuleType("adsk.electron")
        adsk.fusion = ModuleType("adsk.fusion")
        modules = {"adsk": adsk, "adsk.core": adsk.core,
                   "adsk.electron": adsk.electron, "adsk.fusion": adsk.fusion}
        self.module_patch = patch.dict(sys.modules, modules)
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.temp_patch = patch("tempfile.gettempdir", return_value=self.temp.name)
        self.temp_patch.start()
        self.addCleanup(self.temp_patch.stop)
        script = Path(__file__).resolve().parents[1] / "stage2" / "Stage2Events" / "Stage2Events.py"
        spec = importlib.util.spec_from_file_location("stage2_events", script)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.custom_events = {}
        self.queued = []
        self.queue_success = True
        self.app.registerCustomEvent = self.register_custom_event
        self.app.unregisterCustomEvent = self.unregister_custom_event
        self.app.fireCustomEvent = self.queue_custom_event
        timer_patch = patch.object(self.module.threading, "Timer", Timer)
        timer_patch.start()
        self.addCleanup(timer_patch.stop)
        self.now = 0.0
        clock_patch = patch.object(self.module.time, "monotonic", side_effect=lambda: self.now)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.addCleanup(self.module._stop_rechecks)

    def register_custom_event(self, event_id):
        self.custom_events[event_id] = Event()
        return self.custom_events[event_id]

    def unregister_custom_event(self, event_id):
        del self.custom_events[event_id]
        return True

    def queue_custom_event(self, event_id, token):
        self.queued.append((event_id, token))
        return self.queue_success

    def snapshot(self, context="pcb"):
        pair, expected = next(
            (pair, expected) for pair, expected in self.module._COMPATIBILITY.items()
            if expected[1] == context
        )
        return {
            "document_name": "fixture",
            "workspace": {"id": pair[0], "productType": pair[1], "name": "localized"},
            "active_product_type": expected[0],
            "classification": context,
            "casts": {},
            "errors": [],
        }

    def activate(self, snapshot=None):
        with patch.object(self.module._snapshot_module, "collect_snapshot",
                          return_value=snapshot or self.snapshot()):
            self.events["workspaceActivated"].fire()
        return self.module._pending["id"]

    def records(self):
        return [json.loads(line) for line in Path(self.module._log_path).read_text().splitlines()]

    def test_named_handlers_capture_fresh_state_in_observed_order_and_stop(self):
        self.module.run({})
        self.assertEqual(len(self.module.handlers), 10)
        for name, event in self.events.items():
            self.app.activeDocument = SimpleNamespace(name=name)
            event.fire()
        self.module.stop({})
        records = self.records()
        events = [record for record in records if record["kind"] == "event"]
        self.assertEqual([record["event"] for record in events], list(self.events))
        self.assertEqual(
            [record["snapshot"]["document_name"] for record in events], list(self.events)
        )
        self.assertEqual([record["sequence"] for record in records], list(range(1, len(records) + 1)))
        self.assertEqual(records[-1]["kind"], "stopped")
        self.assertFalse(self.module.handlers)
        self.assertTrue(all(not event.handlers for event in self.events.values()))
        self.assertFalse(self.custom_events)
        self.events["documentActivated"].fire()
        self.assertEqual(len(self.records()), len(records))

    def test_start_twice_does_not_duplicate_handlers_and_restart_is_clean(self):
        self.module.run({})
        first_path = self.module._log_path
        self.module.run({})
        self.assertTrue(all(len(event.handlers) == 1 for event in self.events.values()))
        self.module.stop({})
        self.module.run({})
        self.assertNotEqual(self.module._log_path, first_path)
        self.assertTrue(all(len(event.handlers) == 1 for event in self.events.values()))
        self.module.stop({})

    def test_record_callback_runs_without_startup_or_stop_notifications(self):
        records = []
        started = self.module._run(
            {}, record_callback=records.append, show_notifications=False
        )
        self.assertTrue(started)
        self.module.stop({})
        self.assertEqual([record["kind"] for record in records], ["started", "stopped"])
        self.assertFalse(self.messages)

    def test_snapshot_failure_keeps_event_and_traceback(self):
        self.module.run({})
        with patch.object(self.module._snapshot_module, "collect_snapshot",
                          side_effect=RuntimeError("snapshot failed")):
            self.events["documentActivated"].fire()
        record = next(record for record in self.records() if record.get("event") == "documentActivated")
        self.assertEqual(record["event"], "documentActivated")
        self.assertIn("snapshot failed", record["error"])
        self.assertTrue(self.errors)
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.module.stop({})

    def test_partial_registration_failure_removes_previous_handlers(self):
        self.events["documentActivating"].fail_add = True
        self.module.run({})
        self.assertFalse(self.module.handlers)
        self.assertTrue(all(not event.handlers for event in self.events.values()))
        record = self.records()[-1]
        self.assertEqual(record["kind"], "startup_failed")
        self.assertIn("documentActivating", record["error"])

    def test_failed_removal_is_retained_reported_and_can_be_retried(self):
        self.module.run({})
        self.events["documentActivated"].fail_remove = True
        self.module.stop({})
        self.assertEqual(len(self.module.handlers), 1)
        self.assertEqual(self.records()[-1]["kind"], "stop_failed")
        self.assertTrue(self.errors)
        self.events["documentActivated"].fail_remove = False
        self.module.stop({})
        self.assertFalse(self.module.handlers)
        self.assertEqual(self.records()[-1]["kind"], "stopped")

    def test_delayed_callback_retries_mismatch_then_settles_on_main_thread(self):
        self.module.run({})
        token = self.activate()
        pending = self.module._pending
        pending["timers"][-1].function(*pending["timers"][-1].args)
        self.assertEqual(self.queued[-1][1], token)
        stale = self.snapshot()
        stale["active_product_type"] = "adsk::fusion::Design"
        stale["classification"] = "mechanical_design"
        with patch.object(self.module._snapshot_module, "collect_snapshot",
                          side_effect=[stale, self.snapshot()]):
            self.now = 0.1
            self.custom_events[self.module._custom_event_id].fire(
                SimpleNamespace(additionalInfo=token)
            )
            self.assertIsNotNone(self.module._pending)
            self.now = 0.2
            self.module._recheck(token)
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "settled")
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["elapsed_seconds"], 0.2)
        attempts = [r for r in self.records() if r["kind"] == "recheck_attempt"]
        self.assertTrue(all(r["callback_thread_id"] == r["main_thread_id"] for r in attempts))
        self.assertTrue(all(timer.canceled for timer in pending["timers"]))
        self.module.stop({})

    def test_timeout_limits_and_no_idle_callback_are_bounded(self):
        self.module.run({})
        token = self.activate()
        self.now = self.module.RECHECK_TIMEOUT_SECONDS
        self.module._expire(token)
        self.assertEqual(self.records()[-1]["outcome"], "timed_out")
        self.assertEqual(self.records()[-1]["attempts"], 0)
        before = len(self.records())
        self.module._recheck(token)
        self.assertEqual(len(self.records()), before)
        self.now = 10.0
        token = self.activate()
        unknown = self.snapshot()
        unknown["workspace"]["id"] = "unverified-workspace"
        with patch.object(self.module._snapshot_module, "collect_snapshot", return_value=unknown):
            for _ in range(self.module.RECHECK_MAX_ATTEMPTS):
                self.module._recheck(token)
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "timed_out")
        self.assertEqual(result["attempts"], self.module.RECHECK_MAX_ATTEMPTS)
        self.assertEqual(result["context_state"], "unavailable")
        self.module.stop({})

    def test_supersession_closure_stop_and_restart_reject_stale_work(self):
        self.module.run({})
        old = self.activate()
        old_pending = self.module._pending
        current = self.activate()
        self.module._queue_recheck(self.app, self.module._custom_event_id, old)
        self.module._recheck(old)
        self.assertFalse(self.queued)
        self.assertEqual(self.module._pending["id"], current)
        self.assertTrue(all(timer.canceled for timer in old_pending["timers"]))
        self.events["documentClosing"].fire()
        self.assertIsNone(self.module._pending)
        token = self.activate()
        self.module.stop({})
        before = len(self.records())
        self.module._recheck(token)
        self.assertEqual(len(self.records()), before)
        self.module.run({})
        current = self.activate()
        self.module._recheck(token)
        self.assertEqual(self.module._pending["id"], current)
        self.module.stop({})

    def test_queue_failure_and_wrong_thread_fail_without_snapshot_access(self):
        self.module.run({})
        token = self.activate()
        with patch.object(self.app, "fireCustomEvent", side_effect=RuntimeError("queue exception")):
            self.module._queue_recheck(self.app, self.module._custom_event_id, token)
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        token = self.activate()
        with patch.object(self.module.threading, "get_ident", return_value=-1):
            with patch.object(self.module._snapshot_module, "collect_snapshot") as collect:
                self.module._recheck(token)
                collect.assert_not_called()
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.module.stop({})

    def test_false_queue_return_requires_callback_or_times_out(self):
        self.module.run({})
        self.queue_success = False
        token = self.activate()
        self.module._queue_recheck(self.app, self.module._custom_event_id, token)
        record = self.records()[-1]
        self.assertEqual(record["kind"], "recheck_queue_return")
        self.assertEqual(record["return_value_repr"], "False")
        self.assertEqual(record["return_type"], "bool")
        self.assertIsNotNone(self.module._pending)
        with patch.object(self.module._snapshot_module, "collect_snapshot", return_value=self.snapshot()):
            self.module._recheck(token)
        self.assertEqual(self.records()[-1]["outcome"], "settled")
        token = self.activate()
        self.module._queue_recheck(self.app, self.module._custom_event_id, token)
        self.now = self.module.RECHECK_TIMEOUT_SECONDS
        self.module._expire(token)
        self.assertEqual(self.records()[-1]["outcome"], "timed_out")
        self.assertEqual(self.records()[-1]["attempts"], 0)
        self.module.stop({})

    def test_compatibility_rejects_unknown_missing_and_cast_errors(self):
        snapshot = self.snapshot()
        target = (snapshot["workspace"]["id"], snapshot["workspace"]["productType"])
        self.assertTrue(self.module._compatible(snapshot, target))
        snapshot["errors"] = [{"error": "cast failed"}]
        self.assertFalse(self.module._compatible(snapshot, target))
        snapshot["errors"] = []
        snapshot["document_name"] = None
        self.assertFalse(self.module._compatible(snapshot, target))
        snapshot["workspace"] = None
        self.assertFalse(self.module._compatible(snapshot, target))

    def test_deadline_callback_does_not_read_state_or_accept_late_success(self):
        self.module.run({})
        token = self.activate()
        self.now = self.module.RECHECK_TIMEOUT_SECONDS
        with patch.object(self.module._snapshot_module, "collect_snapshot") as collect:
            self.module._recheck(token)
            collect.assert_not_called()
        self.assertEqual(self.records()[-1]["outcome"], "timed_out")
        self.now = 10.0
        token = self.activate()

        def slow_snapshot(*args):
            self.now += self.module.RECHECK_TIMEOUT_SECONDS
            return self.snapshot()

        with patch.object(self.module._snapshot_module, "collect_snapshot", side_effect=slow_snapshot):
            self.module._recheck(token)
        self.assertEqual(self.records()[-1]["outcome"], "timed_out")
        self.module.stop({})

    def test_delayed_snapshot_errors_and_timer_start_failure_are_terminal(self):
        self.module.run({})
        token = self.activate()
        snapshot = self.snapshot()
        snapshot["errors"] = [{"traceback": "simulated cast error"}]
        with patch.object(self.module._snapshot_module, "collect_snapshot", return_value=snapshot):
            self.module._recheck(token)
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertIsNone(self.module._pending)
        with patch.object(Timer, "start", side_effect=RuntimeError("timer start failed")):
            with patch.object(self.module._snapshot_module, "collect_snapshot",
                              return_value=self.snapshot()):
                self.events["workspaceActivated"].fire()
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertIn("timer start failed", self.records()[-1]["reason"])
        self.assertIsNone(self.module._pending)
        self.module.stop({})

    def test_transition_during_snapshot_cannot_settle_newer_pending_work(self):
        self.module.run({})
        old = self.activate()
        current = []

        def transition_during_read(*args):
            current.append(self.activate(self.snapshot("schematic")))
            return self.snapshot()

        with patch.object(self.module._snapshot_module, "collect_snapshot",
                          side_effect=transition_during_read):
            self.module._recheck(old)
        self.assertEqual(self.module._pending["id"], current[0])
        self.assertEqual(self.module._pending["attempts"], 0)
        self.assertFalse(any(
            r["kind"] == "recheck_result" and r["outcome"] == "settled"
            for r in self.records()
        ))
        self.module.stop({})

    def test_opt_in_stop_mode_cancels_initial_delay_and_normal_mode_is_unchanged(self):
        self.module._run({}, stop_test_mode=True)
        pending = self.module._pending
        self.assertIsNotNone(pending)
        self.assertEqual(self.records()[0]["mode"], "stop_test")
        self.assertEqual(pending["timers"][0].interval, 15.0)
        self.assertEqual(pending["timers"][1].interval, 10.0)
        self.now = 5.0
        self.module.stop({})
        result = self.records()[-2]
        self.assertEqual(result["outcome"], "superseded")
        self.assertEqual(result["reason"], "Add-in stopped")
        self.assertEqual(result["attempts"], 0)
        self.assertTrue(all(timer.canceled for timer in pending["timers"]))
        count = len(self.records())
        for timer in pending["timers"]:
            timer.function(*timer.args)
        self.module._recheck(pending["id"])
        self.assertEqual(len(self.records()), count)
        self.assertFalse(self.queued)
        self.module.run({})
        self.assertEqual(self.records()[0]["mode"], "normal")
        self.assertIsNone(self.module._pending)
        self.activate()
        self.assertEqual(self.module._pending["timers"][0].interval, 2.0)
        self.assertEqual(self.module._pending["timers"][1].interval, 0.1)
        self.module.stop({})

    def test_stop_test_entry_point_uses_observer_cleanup_and_restarts(self):
        script = Path(self.module.__file__).parent.parent / "Stage2StopTest" / "Stage2StopTest.py"
        spec = importlib.util.spec_from_file_location("stage2_stop_test", script)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        for _ in range(2):
            entry.run({})
            observer = entry._observer
            self.assertEqual(len(observer.handlers), 10)
            self.assertIsNotNone(observer._pending)
            entry.stop({})
            self.assertIsNone(entry._observer)
            self.assertFalse(observer.handlers)
            self.assertFalse(self.custom_events)
            records = [json.loads(line) for line in Path(observer._log_path).read_text().splitlines()]
            self.assertEqual(records[-2]["reason"], "Add-in stopped")
            self.assertEqual(records[-1]["kind"], "stopped")
