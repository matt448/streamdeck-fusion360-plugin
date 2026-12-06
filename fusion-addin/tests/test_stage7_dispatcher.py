import importlib.util
from pathlib import Path
import threading
import unittest


script = (
    Path(__file__).resolve().parents[1]
    / "stage7" / "Stage7Dispatch" / "dispatcher.py"
)
spec = importlib.util.spec_from_file_location("stage7_dispatcher", script)
dispatcher_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatcher_module)


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.queued = []
        self.results = []
        self.executions = []
        self.context = {"document_id": "pcb-a", "is_pcb": True}
        self.dispatcher = dispatcher_module.ActionDispatcher(
            schedule=lambda request_id: self.queued.append(request_id) or False,
            read_context=lambda: self.context,
            execute=lambda context, command: self.execute(context, command),
            report=self.results.append,
        )
        self.dispatcher.set_context("pcb-a", True)

    def execute(self, context, command):
        self.executions.append((context["document_id"], command))
        return {"success": True, "command": command}

    def submit(self, request_id="request-1", action="ratsnest", document_id="pcb-a",
               generation=0):
        return self.dispatcher.submit(
            request_id=request_id,
            action=action,
            expected_document_id=document_id,
            expected_generation=generation,
        )

    def test_fixed_action_executes_after_fresh_context_check(self):
        result = self.submit()
        self.assertEqual(result["status"], "queued")
        self.assertEqual(result["queue_return"], "False")
        self.assertEqual(self.queued, ["request-1"])
        completed = self.dispatcher.dispatch("request-1")
        self.assertEqual(completed["status"], "succeeded")
        self.assertEqual(self.executions, [("pcb-a", "RATSNEST;")])

    def test_document_switch_cancels_queued_request_before_callback(self):
        self.submit()
        self.dispatcher.invalidate("documentActivating")
        self.assertEqual(self.results[-1]["status"], "cancelled")
        self.assertIsNone(self.dispatcher.dispatch("request-1"))
        self.assertFalse(self.executions)

    def test_fresh_document_mismatch_rejects_without_execution(self):
        self.submit()
        self.context = {"document_id": "pcb-b", "is_pcb": True}
        result = self.dispatcher.dispatch("request-1")
        self.assertEqual(result["status"], "rejected")
        self.assertFalse(self.executions)

    def test_wrong_context_and_unsupported_action_are_rejected(self):
        self.assertEqual(
            self.submit(action="arbitrary-command")["status"], "rejected"
        )
        self.assertEqual(self.submit(document_id="pcb-b")["status"], "rejected")
        self.assertFalse(self.queued)
        self.assertFalse(self.executions)

    def test_schedule_exception_is_reported(self):
        def fail_schedule(request_id):
            raise RuntimeError("queue unavailable")

        self.dispatcher._schedule = fail_schedule
        result = self.submit()
        self.assertEqual(result["status"], "failed")
        self.assertIn("queue unavailable", result["error"])
        self.assertIsNone(self.dispatcher.dispatch("request-1"))

    def test_queued_callback_timeout_cancels_without_executing(self):
        self.submit()
        self.dispatcher._expire("request-1")
        self.assertEqual(self.results[-1]["status"], "timed_out")
        self.assertIsNone(self.dispatcher.dispatch("request-1"))
        self.assertFalse(self.executions)

    def test_non_main_thread_callback_does_not_read_or_execute_fusion_context(self):
        self.submit()
        results = []
        thread = threading.Thread(
            target=lambda: results.append(self.dispatcher.dispatch("request-1"))
        )
        thread.start()
        thread.join()
        self.assertEqual(results[0]["status"], "failed")
        self.assertIn("main thread", results[0]["reason"])
        self.assertFalse(self.executions)

    def test_command_error_is_reported_as_failure(self):
        self.submit()

        def fail_execution(context, command):
            raise RuntimeError("batch failed")

        self.dispatcher._execute = fail_execution
        result = self.dispatcher.dispatch("request-1")
        self.assertEqual(result["status"], "failed")
        self.assertIn("batch failed", result["error"])
