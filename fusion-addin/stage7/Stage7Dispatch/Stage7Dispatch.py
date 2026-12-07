import datetime
import importlib.util
import json
import os
import platform
import sys
import tempfile
import threading
import traceback
import uuid

import adsk.core
import adsk.electron


_dispatcher = None
_event_id = None
_handlers = []
_log_path = None
_sequence = 0
_session_id = None
_running = False
_main_thread_id = None
_stage3_module = None
_log_lock = threading.RLock()

FIXTURE_NAME = "test-pcb"
PCB_WORKSPACE = ("BoardLayoutEnvironement", "ElectronPcbDocProductType")


def _write(record):
    global _sequence
    if _log_path is None:
        raise RuntimeError("Stage 7 log is not initialized")
    with _log_lock:
        _sequence += 1
        record["sequence"] = _sequence
        record["timestamp_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        record["session_id"] = _session_id
        with open(_log_path, "a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, ensure_ascii=True) + "\n")


def _current_context():
    app = adsk.core.Application.get()
    ui = app.userInterface
    document = app.activeDocument
    if document is None or not document.isValid:
        raise RuntimeError("There is no valid active document")
    workspace = ui.activeWorkspace
    if workspace is None or (workspace.id, workspace.productType) != PCB_WORKSPACE:
        raise RuntimeError("Activate the PCB editor")
    creation_id = document.creationId
    if not isinstance(creation_id, str) or not creation_id:
        raise RuntimeError("The active document has no usable creationId")
    open_ids = []
    for index in range(app.documents.count):
        open_document = app.documents.item(index)
        if open_document is None or not open_document.isValid:
            raise RuntimeError("An open document is missing or invalid")
        open_ids.append(open_document.creationId)
    if open_ids.count(creation_id) != 1:
        raise RuntimeError("The active document identity is ambiguous")
    board_document = adsk.electron.BoardDocument.cast(document)
    if board_document is None or not board_document.isValid:
        raise RuntimeError("The active document is not a valid BoardDocument")
    document_board = board_document.board
    active_board = adsk.electron.Board.cast(app.activeProduct)
    if active_board is None or not active_board.isValid:
        raise RuntimeError("The active product is not a valid Board")
    board_source = "board_document"
    board_source_reason = None
    if document_board is None or not document_board.isValid:
        active_board_document = active_board.parentDocument
        if active_board_document is None or not active_board_document.isValid:
            raise RuntimeError("The active Board has no valid parent document")
        if active_board_document.creationId != creation_id:
            raise RuntimeError(
                "The active Board belongs to a different document than the active document"
            )
        board_source = "active_product"
        board_source_reason = (
            "BoardDocument.board returned None"
            if document_board is None
            else "BoardDocument.board was invalid"
        )
        document_board = active_board
    return {
        "document_id": creation_id,
        "document_name": document.name,
        "is_pcb": True,
        "board": document_board,
        "board_source": board_source,
        "board_source_reason": board_source_reason,
        "workspace_id": workspace.id,
        "workspace_product_type": workspace.productType,
    }


def _load_dispatcher_module():
    path = os.path.join(os.path.dirname(__file__), "dispatcher.py")
    spec = importlib.util.spec_from_file_location("stage7_dispatcher_core", path)
    if spec is None or spec.loader is None:
        raise ImportError("Could not load the Stage 7 dispatcher")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_stage3_module():
    global _stage3_module
    if _stage3_module is None:
        path = os.path.join(
            os.path.dirname(__file__), "..", "..", "stage3", "Stage3Commands",
            "Stage3Commands.py",
        )
        spec = importlib.util.spec_from_file_location("stage3_command_helpers", path)
        if spec is None or spec.loader is None:
            raise ImportError("Could not load the tested Electronics batch helper")
        _stage3_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_stage3_module)
    return _stage3_module


def _schedule(request_id):
    if _event_id is None:
        raise RuntimeError("Stage 7 custom event is not registered")
    result = adsk.core.Application.get().fireCustomEvent(_event_id, request_id)
    _write({
        "kind": "queue_return",
        "request_id": request_id,
        "return_value": repr(result),
        "return_type": type(result).__name__,
    })
    return result


def _execute(context, command):
    batch = {"input_commands": [command], "status": "prepared"}

    def save():
        _write({"kind": "batch_update", "batch": batch})

    try:
        _load_stage3_module()._execute_batch(context["board"], batch, save)
    except Exception:
        return {
            "success": False,
            "batch": batch,
            "error": traceback.format_exc(),
        }
    return {"success": bool(batch.get("success")), "batch": batch}


def _report(result):
    _write({"kind": "action_result", **result})
    if result["status"] == "timed_out":
        sys.stderr.write(
            "Stage 7 action callback timed out; no command was started. Log: {}\n".format(
                _log_path
            )
        )
    if result["status"] in ("succeeded", "failed", "rejected"):
        try:
            adsk.core.Application.get().userInterface.messageBox(
                "Stage 7 RATSNEST: {}.\nLog: {}".format(result["status"], _log_path)
            )
        except Exception:
            sys.stderr.write("Could not show Stage 7 result:\n" + traceback.format_exc())


def _invalidate(event_name):
    if _dispatcher is not None:
        _dispatcher.invalidate("Fusion context changed: " + event_name)
    _write({"kind": "context_invalidated", "event": event_name})


class DocumentTransitionHandler(adsk.core.DocumentEventHandler):
    def __init__(self, event_name):
        super().__init__()
        self.event_name = event_name

    def notify(self, args):
        _invalidate(self.event_name)


class WorkspaceTransitionHandler(adsk.core.WorkspaceEventHandler):
    def __init__(self, event_name):
        super().__init__()
        self.event_name = event_name

    def notify(self, args):
        _invalidate(self.event_name)


class ActionRequestHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        if _dispatcher is not None:
            _dispatcher.dispatch(args.additionalInfo)


def _register(owner, event_name, handler_type):
    event = getattr(owner, event_name)
    handler = handler_type(event_name)
    if not event.add(handler):
        raise RuntimeError("Could not register {}".format(event_name))
    _handlers.append((event, handler, event_name))


def _remove_handlers():
    errors = []
    for event, handler, event_name in list(reversed(_handlers)):
        try:
            if not event.remove(handler):
                raise RuntimeError("Event.remove returned false")
            _handlers.remove((event, handler, event_name))
        except Exception:
            errors.append({"event": event_name, "error": traceback.format_exc()})
    return errors


def _cleanup():
    global _dispatcher, _event_id
    errors = []
    if _dispatcher is not None:
        try:
            _dispatcher.invalidate("Add-in stopped")
        except Exception:
            errors.append({"event": "dispatcher", "error": traceback.format_exc()})
    errors.extend(_remove_handlers())
    if _event_id is not None:
        try:
            if not adsk.core.Application.get().unregisterCustomEvent(_event_id):
                raise RuntimeError("unregisterCustomEvent returned false")
            _event_id = None
        except Exception:
            errors.append({"event": "stage7Action", "error": traceback.format_exc()})
    return errors


def run(context):
    global _dispatcher, _event_id, _log_path, _sequence, _session_id
    global _running, _main_thread_id
    if _running:
        adsk.core.Application.get().userInterface.messageBox("Stage 7 is already running")
        return
    app = adsk.core.Application.get()
    ui = app.userInterface
    _sequence = 0
    _session_id = uuid.uuid4().hex
    _main_thread_id = threading.get_ident()
    _running = True
    try:
        directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
        os.makedirs(directory, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc)
        _log_path = os.path.join(
            directory, "stage-7-{}.jsonl".format(timestamp.strftime("%Y%m%dT%H%M%S%fZ"))
        )
        _write({
            "kind": "started",
            "fusion_version": app.version,
            "os": platform.platform(),
            "action": "ratsnest",
        })
        custom_event_id = "FusionDeck.Stage7." + uuid.uuid4().hex
        custom_event = app.registerCustomEvent(custom_event_id)
        if custom_event is None:
            raise RuntimeError("Could not register the Stage 7 action event")
        _event_id = custom_event_id
        action_handler = ActionRequestHandler()
        if not custom_event.add(action_handler):
            raise RuntimeError("Could not register the Stage 7 action handler")
        _handlers.append((custom_event, action_handler, "stage7Action"))

        for event_name in (
            "documentActivating", "documentActivated", "documentDeactivating",
            "documentDeactivated", "documentClosing", "documentClosed",
        ):
            _register(app, event_name, DocumentTransitionHandler)
        for event_name in (
            "workspacePreActivate", "workspaceActivated",
            "workspacePreDeactivate", "workspaceDeactivated",
        ):
            _register(ui, event_name, WorkspaceTransitionHandler)

        dispatcher_module = _load_dispatcher_module()
        _dispatcher = dispatcher_module.ActionDispatcher(
            schedule=_schedule,
            read_context=_current_context,
            execute=_execute,
            report=_report,
            main_thread_id=_main_thread_id,
        )
        initial_context = _current_context()
        if initial_context["document_name"] != FIXTURE_NAME:
            raise RuntimeError(
                "The standalone Stage 7 experiment requires the disposable '{}' document".format(
                    FIXTURE_NAME
                )
            )
        _dispatcher.set_context(initial_context["document_id"], initial_context["is_pcb"])
        _write({
            "kind": "context_ready",
            "action": "ratsnest",
            "document_id": initial_context["document_id"],
            "document_name": initial_context["document_name"],
            "workspace_id": initial_context["workspace_id"],
            "workspace_product_type": initial_context["workspace_product_type"],
            "board_source": initial_context["board_source"],
            "board_source_reason": initial_context["board_source_reason"],
            "generation": _dispatcher.generation,
        })
        _dispatcher.submit(
            request_id=uuid.uuid4().hex,
            action="ratsnest",
            expected_document_id=initial_context["document_id"],
            expected_generation=_dispatcher.generation,
        )
    except Exception:
        message = "Stage 7 startup failed:\n" + traceback.format_exc()
        cleanup_errors = _cleanup()
        _running = False
        _dispatcher = None
        try:
            _write({
                "kind": "startup_failed",
                "error": message,
                "cleanup_errors": cleanup_errors,
            })
        except Exception:
            message += "\nCould not write log:\n" + traceback.format_exc()
        if cleanup_errors:
            message += "\nCleanup errors:\n" + json.dumps(cleanup_errors, indent=2)
        try:
            ui.messageBox(message)
        except Exception:
            sys.stderr.write(message + "\n" + traceback.format_exc())


def stop(context):
    global _dispatcher, _running
    errors = _cleanup()
    _running = False
    _dispatcher = None
    if _log_path is not None:
        _write({"kind": "stopped", "cleanup_errors": errors})
    if errors:
        adsk.core.Application.get().userInterface.messageBox(
            "Stage 7 stop reported cleanup errors:\n" + json.dumps(errors, indent=2)
        )
