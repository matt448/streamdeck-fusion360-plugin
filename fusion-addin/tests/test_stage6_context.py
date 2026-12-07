import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_stage2_events as stage2_tests


class MockBoard(SimpleNamespace):
    def __eq__(self, other):
        return isinstance(other, MockBoard) and self.handle == other.handle


class ContextTests(unittest.TestCase):
    register_custom_event = stage2_tests.EventTests.register_custom_event
    unregister_custom_event = stage2_tests.EventTests.unregister_custom_event
    queue_custom_event = stage2_tests.EventTests.queue_custom_event

    def setUp(self):
        stage2_tests.EventTests.setUp(self)
        self.engine = self.module
        core = sys.modules["adsk.core"]
        core.ApplicationCommandEventHandler = type("ApplicationCommandEventHandler", (), {})
        electronics = sys.modules["adsk.electron"]
        electronics.BoardDocument = SimpleNamespace(
            cast=lambda document: document if hasattr(document, "board") else None
        )
        electronics.SchematicDocument = SimpleNamespace(
            cast=lambda document: document if hasattr(document, "schematic") else None
        )
        for name, kind in (
            ("Board", "pcb"), ("Schematic", "schematic"),
            ("Library", "library"), ("EcadDesign", "ecad_design"),
        ):
            setattr(electronics, name, SimpleNamespace(
                cast=lambda product, kind=kind: product if product.kind == kind else None
            ))
        fusion = sys.modules["adsk.fusion"]
        fusion.Design = SimpleNamespace(
            cast=lambda product: product if product.kind == "mechanical_design" else None
        )
        fusion.Sketch = SimpleNamespace(
            cast=lambda obj: obj if obj.objectType == "adsk::fusion::Sketch" else None
        )
        for owner, names in (
            (self.app, ("documentClosed",)),
            (self.ui, ("commandStarting", "commandCreated", "commandTerminated")),
        ):
            for name in names:
                self.events[name] = stage2_tests.Event()
                setattr(owner, name, self.events[name])
        self.first = SimpleNamespace(name="same-name", creationId="first", isValid=True)
        self.second = SimpleNamespace(name="same-name", creationId="second", isValid=True)
        self.set_documents(self.first, self.second)
        self.set_active(self.first)
        script = Path(__file__).resolve().parents[1] / "stage6" / "Stage6Context" / "Stage6Context.py"
        spec = importlib.util.spec_from_file_location("stage6_context", script)
        self.context = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.context)
        self.context._engine = self.engine
        self.addCleanup(lambda: self.context.stop({}))

    def records(self):
        return stage2_tests.EventTests.records(self)

    def set_documents(self, *documents):
        self.app.documents = SimpleNamespace(count=len(documents), item=documents.__getitem__)

    def set_active(self, document, kind="mechanical_design", product_document=None):
        pair, expected = next(
            (pair, expected) for pair, expected in self.engine._COMPATIBILITY.items()
            if expected[1] == kind
        )
        self.ui.activeWorkspace = SimpleNamespace(
            id=pair[0], name="localized", productType=pair[1]
        )
        self.app.activeDocument = document
        self.app.activeProduct = SimpleNamespace(
            kind=kind, objectType=expected[0], isValid=True,
            parentDocument=product_document if product_document is not None else document,
            activeEditObject=SimpleNamespace(objectType="adsk::fusion::Component", isValid=True),
        )
        if kind == "pcb":
            owner = product_document if product_document is not None else document
            owner.objectType = "adsk::electron::BoardDocument"
            self.app.activeProduct = MockBoard(
                **vars(self.app.activeProduct), handle=owner.creationId
            )
            owner.board = MockBoard(
                handle=owner.creationId,
                objectType="adsk::electron::Board",
                isValid=True,
            )

    def start(self):
        self.context.run({})
        self.engine = self.context._engine
        self.module = self.engine
        self.assertTrue(self.engine._running)

    def activate_document(self, document):
        self.events["documentDeactivating"].fire(
            SimpleNamespace(document=self.app.activeDocument)
        )
        self.events["documentActivating"].fire(SimpleNamespace(document=document))
        self.events["documentActivated"].fire(SimpleNamespace(document=document))
        self.events["workspacePreActivate"].fire()
        self.events["workspaceActivated"].fire()
        return self.engine._pending["id"] if self.engine._pending is not None else None

    def test_same_type_and_same_name_old_document_cannot_settle(self):
        for kind in ("mechanical_design", "pcb"):
            with self.subTest(kind=kind):
                self.set_active(self.first, kind)
                self.start()
                token = self.activate_document(self.second)
                self.now += 0.1
                self.engine._recheck(token)
                self.assertEqual(self.engine._pending["id"], token)
                self.assertEqual(self.records()[-1]["snapshot"]["document_identity"]["creation_id"],
                                 "first")
                self.set_active(self.second, kind)
                self.engine._recheck(token)
                result = self.records()[-1]
                self.assertEqual(result["outcome"], "settled")
                self.assertEqual(result["target_document"], "second")
                self.assertEqual(result["attempts"], 2)
                self.assertFalse(result["actions_available"])
                self.context.stop({})
                self.context._engine = self.engine

    def test_old_product_parent_cannot_settle_even_when_active_document_is_target(self):
        self.start()
        token = self.activate_document(self.second)
        self.set_active(self.second, product_document=self.first)
        self.engine._recheck(token)
        self.assertIsNotNone(self.engine._pending)
        self.set_active(self.second)
        self.engine._recheck(token)
        self.assertEqual(self.records()[-1]["outcome"], "settled")
        self.assertEqual(self.records()[-1]["attempts"], 2)

    def test_board_identity_comes_from_active_document_not_active_product(self):
        class GenericProduct(MockBoard):
            def _get_parentDocument(self):
                raise RuntimeError("2 : InternalValidationError : adapter")

            parentDocument = property(_get_parentDocument)

        self.set_active(self.first, "pcb")
        board = GenericProduct(
            kind="pcb", objectType="adsk::electron::Board", isValid=True,
            handle=self.first.creationId,
        )
        self.app.activeProduct = board
        self.second.objectType = "adsk::electron::BoardDocument"
        self.second.board = MockBoard(
            handle=self.second.creationId,
            objectType="adsk::electron::Board",
            isValid=True,
        )
        self.start()
        self.assertIsNotNone(self.engine._pending)
        self.engine._recheck(self.engine._pending["id"])
        self.assertEqual(self.records()[-1]["outcome"], "settled")
        token = self.activate_document(self.second)
        self.app.activeDocument = self.second
        self.engine._recheck(token)
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "settled")
        self.assertEqual(result["target_document"], "second")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(board.handle, "first")
        self.assertEqual(result["snapshot"]["errors"], [])
        self.assertEqual(
            result["snapshot"]["product_document_identity"]["source"],
            "active_document_board",
        )
        ownership = result["snapshot"]["product_document_identity"]["ownership_check"]
        self.assertEqual(ownership["active_document_object_type"],
                         "adsk::electron::BoardDocument")
        self.assertTrue(ownership["board_document_cast_matched"])
        self.assertEqual(ownership["document_board_object_type"],
                         "adsk::electron::Board")

    def test_schematic_identity_comes_from_active_document_when_parent_getter_fails(self):
        class SchematicProduct:
            kind = "schematic"
            objectType = "adsk::electron::Schematic"
            isValid = True

            @property
            def parentDocument(self):
                raise RuntimeError("2 : InternalValidationError : adapter")

        self.set_active(self.first, "schematic")
        self.app.activeProduct = SchematicProduct()
        for document in (self.first, self.second):
            document.objectType = "adsk::electron::SchematicDocument"
            document.schematic = SimpleNamespace(
                objectType="adsk::electron::Schematic", isValid=True
            )
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.assertEqual(self.records()[-1]["outcome"], "settled")
        token = self.activate_document(self.second)
        self.engine._recheck(token)
        self.assertIsNotNone(self.engine._pending)
        self.app.activeDocument = self.second
        self.engine._recheck(token)
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "settled")
        self.assertEqual(result["target_document"], "second")
        self.assertEqual(result["snapshot"]["errors"], [])
        self.assertEqual(
            result["snapshot"]["product_document_identity"]["source"],
            "active_document_schematic",
        )

    def test_missing_or_invalid_document_schematic_cannot_establish_identity(self):
        self.set_active(self.first, "schematic")
        observer = self.context.ContextObserver()
        for schematic in (None, SimpleNamespace(isValid=False)):
            with self.subTest(schematic=schematic):
                self.first.objectType = "adsk::electron::SchematicDocument"
                self.first.schematic = schematic
                snapshot = {"classification": "schematic", "errors": []}
                observer.enrich_snapshot(self.app, snapshot)
                self.assertEqual(snapshot["product_document_identity"]["status"], "unknown")
                self.assertEqual(snapshot["errors"][0]["operation"], "document_identity")
                self.assertFalse(observer.compatible(snapshot, self.first.creationId))
        del self.first.schematic
        snapshot = {"classification": "schematic", "errors": []}
        observer.enrich_snapshot(self.app, snapshot)
        self.assertEqual(snapshot["product_document_identity"]["status"], "mismatch")
        self.assertFalse(observer.compatible(snapshot, self.first.creationId))

    def test_missing_or_invalid_concrete_cast_leaves_product_identity_unknown(self):
        self.set_active(self.first, "pcb")
        observer = self.context.ContextObserver()
        for cast_result in (None, SimpleNamespace(isValid=False)):
            with self.subTest(cast_result=cast_result):
                snapshot = {"classification": "pcb", "errors": []}
                with patch.object(
                    sys.modules["adsk.electron"].Board, "cast", return_value=cast_result
                ):
                    observer.enrich_snapshot(self.app, snapshot)
                self.assertEqual(snapshot["product_document_identity"]["status"], "unknown")
                self.assertEqual(snapshot["errors"][0]["operation"], "document_identity")
                self.assertFalse(observer.compatible(snapshot, self.first.creationId))

    def test_missing_invalid_or_failing_document_board_never_establishes_identity(self):
        class BrokenDocument:
            isValid = True

            @property
            def board(self):
                raise RuntimeError("Board read failed")

        class BrokenBoard(MockBoard):
            @property
            def objectType(self):
                raise RuntimeError("Board metadata failed")

        self.set_active(self.first, "pcb")
        observer = self.context.ContextObserver()
        for document in (
            SimpleNamespace(isValid=True, board=None),
            SimpleNamespace(isValid=True, board=SimpleNamespace(isValid=False)),
            BrokenDocument(),
            SimpleNamespace(isValid=True, board=BrokenBoard(isValid=True)),
        ):
            with self.subTest(document=document):
                snapshot = {"classification": "pcb", "errors": []}
                with patch.object(
                    sys.modules["adsk.electron"].BoardDocument, "cast", return_value=document
                ):
                    observer.enrich_snapshot(self.app, snapshot)
                self.assertEqual(snapshot["product_document_identity"]["status"], "unknown")
                self.assertEqual(snapshot["errors"][0]["operation"], "document_identity")
                self.assertFalse(observer.compatible(snapshot, self.first.creationId))

    def test_invalid_active_product_or_document_cannot_settle(self):
        for invalid_reference in ("product", "document"):
            with self.subTest(invalid_reference=invalid_reference):
                self.first.isValid = True
                self.set_active(self.first)
                if invalid_reference == "product":
                    self.app.activeProduct.isValid = False
                else:
                    self.first.isValid = False
                self.start()
                self.assertEqual(self.records()[-1]["outcome"], "failed")
                self.assertFalse(any(
                    record.get("outcome") == "settled" for record in self.records()
                ))
                self.context.stop({})
                self.context._engine = self.engine

    def test_duplicate_creation_ids_and_missing_activation_arguments_fail_closed(self):
        self.second.creationId = self.first.creationId
        self.start()
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertEqual(self.records()[0]["snapshot"]["document_identity"]["status"], "ambiguous")
        self.assertIsNone(self.activate_document(self.second))
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.second.creationId = "second"
        self.events["documentActivating"].fire(SimpleNamespace(document=None))
        event = self.records()[-1]
        self.assertIn("Activation event document", event["error"])
        self.assertIn("snapshot", event)
        self.events["workspaceActivated"].fire()
        self.assertEqual(self.records()[-1]["outcome"], "failed")

    def test_rapid_reversal_and_already_queued_callback_cannot_publish_old_target(self):
        self.start()
        old = self.activate_document(self.second)
        pending = self.engine._pending
        self.engine._queue_recheck(self.app, self.engine._custom_event_id, old)
        current = self.activate_document(self.first)
        with patch.object(self.engine, "_capture_snapshot") as capture:
            self.engine._recheck(old)
            capture.assert_not_called()
        self.assertEqual(self.engine._pending["id"], current)
        self.assertTrue(all(timer.canceled for timer in pending["timers"]))
        self.engine._recheck(current)
        self.assertEqual(self.records()[-1]["target_document"], "first")
        self.assertEqual(self.records()[-1]["outcome"], "settled")

    def test_old_activation_event_cannot_replace_new_intended_target(self):
        self.start()
        self.activate_document(self.second)
        self.events["documentActivated"].fire(SimpleNamespace(document=self.first))
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.events["workspaceActivated"].fire()
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertFalse(any(
            record.get("outcome") == "settled" for record in self.records()
        ))

    def test_closure_missing_document_and_reactivation_reject_stale_work(self):
        self.start()
        old = self.engine._pending["id"]
        self.events["documentClosing"].fire(SimpleNamespace(document=self.first))
        self.app.activeDocument = None
        self.app.activeProduct = None
        self.ui.activeWorkspace = None
        self.set_documents(self.second)
        self.events["documentClosed"].fire(SimpleNamespace(document=None))
        before = len(self.records())
        self.engine._recheck(old)
        self.assertEqual(len(self.records()), before)
        self.assertIsNone(self.engine._pending)
        self.set_active(self.second)
        token = self.activate_document(self.second)
        self.engine._recheck(token)
        self.assertEqual(self.records()[-1]["target_document"], "second")
        self.assertEqual(self.records()[-1]["outcome"], "settled")

    def test_closed_old_document_rechecks_the_newly_activated_document(self):
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.events["documentClosing"].fire(SimpleNamespace(document=self.first))
        old = self.activate_document(self.second)
        self.set_active(self.second)
        self.set_documents(self.second)
        self.events["documentClosed"].fire(SimpleNamespace(document=self.first))
        current = self.engine._pending["id"]
        self.assertNotEqual(current, old)
        self.engine._recheck(old)
        self.assertEqual(self.engine._pending["id"], current)
        self.engine._recheck(current)
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "settled")
        self.assertEqual(result["target_document"], "second")
        self.assertEqual(result["snapshot"]["document_identity"]["creation_id"], "second")

    def test_closed_target_or_missing_closed_identity_cannot_restore_context(self):
        for closed in ("target", "missing", "invalid"):
            with self.subTest(closed=closed):
                self.start()
                self.engine._recheck(self.engine._pending["id"])
                document = {
                    "target": self.first,
                    "missing": None,
                    "invalid": SimpleNamespace(isValid=False),
                }[closed]
                self.events["documentClosed"].fire(SimpleNamespace(document=document))
                self.assertIsNone(self.engine._pending)
                self.assertEqual(self.records()[-1]["outcome"], "failed")
                self.assertIsNone(self.context._engine._context_observer.target_document)
                self.context.stop({})
                self.context._engine = self.engine

    def test_closed_old_document_cannot_recover_ambiguous_target(self):
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.second.creationId = self.first.creationId
        unrelated = SimpleNamespace(creationId="closed", name="closed", isValid=True)
        self.events["documentClosed"].fire(SimpleNamespace(document=unrelated))
        self.assertIsNone(self.engine._pending)
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertIsNone(self.context._engine._context_observer.target_document)

    def test_identity_mismatch_ends_at_attempt_or_elapsed_limit(self):
        self.start()
        token = self.activate_document(self.second)
        for _ in range(self.engine.RECHECK_MAX_ATTEMPTS):
            self.engine._recheck(token)
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "timed_out")
        self.assertEqual(result["attempts"], 20)
        self.assertEqual(result["context_state"], "unavailable")
        token = self.activate_document(self.second)
        self.now = self.engine.RECHECK_TIMEOUT_SECONDS
        self.engine._expire(token)
        self.assertEqual(self.records()[-1]["outcome"], "timed_out")
        with patch.object(self.engine, "_capture_snapshot") as capture:
            self.engine._recheck(token)
            capture.assert_not_called()

    def test_stop_restart_changes_session_and_rejects_queued_callbacks(self):
        self.start()
        old = self.engine._pending["id"]
        session = self.records()[0]["session_id"]
        handler = self.events["commandCreated"].handlers[0]
        self.context.stop({})
        count = len(self.records())
        handler.notify(SimpleNamespace(commandId="stale"))
        self.engine._recheck(old)
        self.assertEqual(len(self.records()), count)
        self.start()
        self.assertNotEqual(self.records()[0]["session_id"], session)
        current = self.engine._pending["id"]
        count = len(self.records())
        handler.notify(SimpleNamespace(commandId="stale"))
        self.assertEqual(len(self.records()), count)
        self.engine._recheck(old)
        self.assertEqual(self.engine._pending["id"], current)
        self.context.stop({})
        self.assertFalse(self.engine.handlers)

    def test_command_start_without_created_or_terminated_event_settles(self):
        self.set_active(self.first, "pcb")
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.events["commandStarting"].fire(
            SimpleNamespace(commandId="Electron::FocusEagleCommandLine")
        )
        self.assertIsNotNone(self.engine._pending)
        self.engine._recheck(self.engine._pending["id"])
        result = self.records()[-1]
        self.assertEqual(result["outcome"], "settled")
        self.assertEqual(result["target_document"], "first")
        self.assertEqual(result["snapshot"]["classification"], "pcb")

    def test_new_document_supersedes_command_start_recheck(self):
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.events["commandStarting"].fire(SimpleNamespace(commandId="focus-command-line"))
        self.assertIsNotNone(self.engine._pending)
        old = self.engine._pending["id"]
        current = self.activate_document(self.second)
        self.engine._recheck(old)
        self.assertEqual(self.engine._pending["id"], current)
        self.set_active(self.second)
        self.engine._recheck(current)
        self.assertEqual(self.records()[-1]["outcome"], "settled")
        self.assertEqual(self.records()[-1]["target_document"], "second")

    def test_late_command_callback_starts_one_fresh_bounded_recheck(self):
        self.set_active(self.first, "pcb")
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.events["commandTerminated"].fire(
            SimpleNamespace(commandId="NewDocumentCommand", terminationReason=0)
        )
        old = self.engine._pending["id"]
        self.engine._queue_recheck(self.app, self.engine._custom_event_id, old)
        self.now += self.engine.RECHECK_TIMEOUT_SECONDS
        self.engine._expire(old)
        self.assertEqual(self.records()[-1]["outcome"], "timed_out")
        self.engine._recheck(old)
        current = self.engine._pending["id"]
        self.assertNotEqual(current, old)
        self.assertEqual(self.records()[-1]["kind"], "recheck_started")
        self.engine._recheck(current)
        self.assertEqual(self.records()[-1]["outcome"], "settled")
        self.assertEqual(self.records()[-1]["target_document"], "first")

    def test_late_command_callback_cannot_outlive_a_new_transition_or_stop(self):
        for action in ("transition", "stop"):
            with self.subTest(action=action):
                self.start()
                self.engine._recheck(self.engine._pending["id"])
                self.events["commandTerminated"].fire(
                    SimpleNamespace(commandId="NewDocumentCommand", terminationReason=0)
                )
                old = self.engine._pending["id"]
                self.engine._queue_recheck(self.app, self.engine._custom_event_id, old)
                self.now += self.engine.RECHECK_TIMEOUT_SECONDS
                self.engine._expire(old)
                if action == "transition":
                    current = self.activate_document(self.second)
                else:
                    self.context.stop({})
                    current = None
                with patch.object(self.engine, "_capture_snapshot") as capture:
                    self.engine._recheck(old)
                    capture.assert_not_called()
                self.assertEqual(
                    self.engine._pending["id"] if self.engine._pending else None, current
                )
                if action == "transition":
                    self.context.stop({})
                self.context._engine = self.engine

    def test_late_recovery_cannot_settle_a_changed_document_or_repeat(self):
        self.start()
        self.engine._recheck(self.engine._pending["id"])
        self.events["commandTerminated"].fire(
            SimpleNamespace(commandId="NewDocumentCommand", terminationReason=0)
        )
        old = self.engine._pending["id"]
        self.engine._queue_recheck(self.app, self.engine._custom_event_id, old)
        self.now += self.engine.RECHECK_TIMEOUT_SECONDS
        self.engine._expire(old)
        self.engine._recheck(old)
        recovery = self.engine._pending["id"]
        self.set_active(self.second)
        self.engine._recheck(recovery)
        self.assertEqual(self.engine._pending["id"], recovery)
        self.engine._queue_recheck(self.app, self.engine._custom_event_id, recovery)
        self.now += self.engine.RECHECK_TIMEOUT_SECONDS
        self.engine._expire(recovery)
        self.engine._recheck(recovery)
        self.assertIsNone(self.engine._pending)

    def test_sketch_cast_entry_exit_is_logged_without_promoting_switching(self):
        self.start()
        self.events["commandStarting"].fire(SimpleNamespace(commandId="start-edit"))
        self.app.activeProduct.activeEditObject = SimpleNamespace(
            objectType="adsk::fusion::Sketch", isValid=True
        )
        self.events["commandCreated"].fire(SimpleNamespace(commandId="start-edit"))
        token = self.engine._pending["id"]
        self.engine._recheck(token)
        entry = self.records()[-1]["snapshot"]
        self.assertTrue(entry["sketch_observation"]["sketch_cast_matched"])
        self.assertEqual(entry["classification"], "mechanical_design")
        self.assertFalse(entry["sketch_observation"]["switching_available"])
        self.app.activeProduct.activeEditObject = SimpleNamespace(
            objectType="adsk::fusion::Component", isValid=True
        )
        self.events["commandTerminated"].fire(
            SimpleNamespace(commandId="finish-edit", terminationReason=0)
        )
        self.engine._recheck(self.engine._pending["id"])
        exit_snapshot = self.records()[-1]["snapshot"]
        self.assertFalse(exit_snapshot["sketch_observation"]["sketch_cast_matched"])
        self.assertFalse(exit_snapshot["sketch_observation"]["switching_available"])

    def test_identity_or_sketch_property_exception_is_logged_and_never_settles(self):
        self.start()
        token = self.activate_document(self.second)
        with patch.object(self.context, "_open_creation_ids", side_effect=RuntimeError("ID failure")):
            self.engine._recheck(token)
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertIn("ID failure", self.records()[-1]["snapshot"]["errors"][0]["traceback"])
        self.set_active(self.second)
        token = self.activate_document(self.second)
        with patch.object(sys.modules["adsk.fusion"].Sketch, "cast",
                          side_effect=RuntimeError("sketch failure")):
            self.engine._recheck(token)
        self.assertEqual(self.records()[-1]["outcome"], "failed")
        self.assertIn("sketch failure", self.records()[-1]["snapshot"]["errors"][0]["traceback"])

    def test_wrong_thread_does_not_read_identity_or_snapshot(self):
        self.start()
        token = self.engine._pending["id"]
        with patch.object(self.engine.threading, "get_ident", return_value=-1):
            with patch.object(self.engine, "_capture_snapshot") as capture:
                self.engine._recheck(token)
                capture.assert_not_called()
        self.assertEqual(self.records()[-1]["outcome"], "failed")

    def test_failed_extra_handler_removal_keeps_engine_for_cleanup_retry(self):
        self.start()
        self.events["commandCreated"].fail_remove = True
        self.context.stop({})
        self.assertIs(self.context._engine, self.engine)
        self.assertEqual(self.records()[-1]["kind"], "stop_failed")
        self.events["commandCreated"].fail_remove = False
        self.context.stop({})
        self.assertIsNone(self.context._engine)
        self.assertEqual(self.records()[-1]["kind"], "stopped")
