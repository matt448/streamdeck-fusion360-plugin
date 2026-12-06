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


_lock = threading.RLock()
_sequence = 0
_session_id = None
_log_path = None
_running = False
_app = None
_stage2 = None
_stage6 = None
_stage7 = None
_stage3 = None
_dispatcher = None
_transport = None
_state = None
_requests = None
_custom_event_id = None
_action_handler = None
_active_recheck_id = None
_last_snapshot = None


def _write(record):
    global _sequence
    if _log_path is None:
        raise RuntimeError("Stage 8 log is not initialized")
    with _lock:
        _sequence += 1
        record["sequence"] = _sequence
        record["timestamp_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        record["session_id"] = _session_id
        with open(_log_path, "a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, ensure_ascii=True) + "\n")


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("Could not load {}".format(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_dependencies():
    global _stage2, _stage6, _stage7, _stage3
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    _stage2 = _load_module(
        "stage8_context_engine",
        os.path.join(root, "stage2", "Stage2Events", "Stage2Events.py"),
    )
    _stage6 = _load_module(
        "stage8_context_identity",
        os.path.join(root, "stage6", "Stage6Context", "Stage6Context.py"),
    )
    _stage7 = _load_module(
        "stage8_dispatch_adapter",
        os.path.join(root, "stage7", "Stage7Dispatch", "Stage7Dispatch.py"),
    )
    _stage3 = _load_module(
        "stage8_command_helpers",
        os.path.join(root, "stage3", "Stage3Commands", "Stage3Commands.py"),
    )
    _stage6._engine = _stage2


def _has_registered_runtime_resources():
    return (
        _custom_event_id is not None
        or (
            _stage2 is not None
            and (_stage2.handlers or _stage2._custom_event_id is not None)
        )
        or (
            _transport is not None
            and getattr(_transport, "_thread", None) is not None
            and _transport._thread.is_alive()
        )
    )


def _current_context():
    return _stage7._current_context()


def _schedule(request_id):
    result = _app.fireCustomEvent(_custom_event_id, request_id)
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
        _stage3._execute_batch(context["board"], batch, save)
    except Exception:
        return {
            "success": False,
            "batch": batch,
            "error": traceback.format_exc(),
        }
    return {"success": bool(batch.get("success")), "batch": batch}


def _report_action(result):
    if _requests is not None:
        _requests.update(result)
    if _state is not None:
        _state.publish_action_result(result)
    _write({"kind": "action_result", **result})


def _reject_action(body, reason):
    result = {
        "request_id": body["request_id"],
        "action": body["action"],
        "status": "rejected",
        "reason": reason,
    }
    _report_action(result)
    return result


def _submit_action(body):
    state = _state.snapshot()
    if (
        body["session_id"] != state["session_id"]
        or body["transition_id"] != state["transition_id"]
        or body["generation"] != state["generation"]
        or body["document_id"] != (state.get("context") or {}).get("document_id")
        or state["context_state"] != "settled"
        or not state["capabilities"]["ratsnest"]["available"]
    ):
        return _reject_action(body, "Fusion context changed before request dispatch")
    return _dispatcher.submit(
        request_id=body["request_id"],
        action=body["action"],
        expected_document_id=body["document_id"],
        expected_generation=body["generation"],
    )


def _on_context_record(record):
    global _active_recheck_id, _last_snapshot
    if record.get("snapshot") is not None:
        _last_snapshot = record["snapshot"]
    kind = record.get("kind")
    if kind == "started":
        _active_recheck_id = None
        _dispatcher.invalidate("Context observer started")
        _state.update_context(
            "transitioning", _last_snapshot, uuid.uuid4().hex, _dispatcher.generation,
            "Initial context is being verified",
        )
    elif kind == "event":
        event_name = record.get("event", "unknown")
        _active_recheck_id = None
        _dispatcher.invalidate("Fusion context changed: " + event_name)
        terminal_events = {"documentClosed", "documentDeactivated", "workspaceDeactivated"}
        context_state = "unknown" if event_name in terminal_events else "transitioning"
        transition_id = uuid.uuid4().hex
        snapshot = None if context_state == "unknown" else _last_snapshot
        reason = "No active context after " + event_name if context_state == "unknown" else (
            "Fusion context transition: " + event_name
        )
        _state.update_context(
            context_state, snapshot, transition_id, _dispatcher.generation, reason
        )
    elif kind == "recheck_started":
        _active_recheck_id = record.get("transition_id")
        _state.update_context(
            "transitioning",
            _last_snapshot,
            _active_recheck_id or uuid.uuid4().hex,
            _dispatcher.generation,
            "Waiting for a fresh compatible Fusion context",
        )
    elif kind == "recheck_result":
        transition_id = record.get("transition_id")
        if transition_id != _active_recheck_id:
            return
        _active_recheck_id = None
        if record.get("outcome") == "settled":
            snapshot = record.get("snapshot") or {}
            identity = snapshot.get("document_identity") or {}
            product_identity = snapshot.get("product_document_identity") or {}
            document_id = identity.get("creation_id")
            is_disposable_pcb = (
                snapshot.get("classification") == "pcb"
                and snapshot.get("document_name") == "test-pcb"
                and identity.get("status") == "unique"
                and product_identity.get("status") == "unique"
                and product_identity.get("creation_id") == document_id
                and not snapshot.get("errors")
            )
            _dispatcher.set_context(document_id if is_disposable_pcb else None, is_disposable_pcb)
            _last_snapshot = snapshot
            _state.update_context(
                "settled", snapshot, transition_id, _dispatcher.generation, None
            )
        else:
            _dispatcher.set_context(None, False)
            _state.update_context(
                "unknown",
                None,
                transition_id or uuid.uuid4().hex,
                _dispatcher.generation,
                record.get("reason", "Fusion context did not settle"),
            )
    elif kind in ("stopped", "stop_failed", "startup_failed"):
        _active_recheck_id = None
        _dispatcher.invalidate("Context observer stopped")
        _state.update_context(
            "unknown", None, uuid.uuid4().hex, _dispatcher.generation,
            "Context observer stopped",
        )
    if kind in {
        "started", "event", "recheck_started", "recheck_result",
        "stopped", "stop_failed", "startup_failed",
    }:
        _write({
            "kind": "context_observer",
            "observer_kind": kind,
            "event": record.get("event"),
            "outcome": record.get("outcome"),
            "transition_id": record.get("transition_id"),
            "reason": record.get("reason"),
        })


class ActionRequestHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        if _dispatcher is not None:
            _dispatcher.dispatch(args.additionalInfo)


def _initialize_log(app):
    global _log_path, _sequence, _session_id
    directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
    os.makedirs(directory, exist_ok=True)
    timestamp = datetime.datetime.now(datetime.timezone.utc)
    timestamp_text = timestamp.strftime("%Y%m%dT%H%M%S%fZ")
    filename = "stage-8-{}.jsonl".format(timestamp_text)
    _log_path = os.path.join(directory, filename)
    if os.path.exists(_log_path):
        filename = "stage-8-{}-{}.jsonl".format(timestamp_text, uuid.uuid4().hex)
        _log_path = os.path.join(directory, filename)
    _sequence = 0
    _session_id = uuid.uuid4().hex


def run(context):
    global _running, _app, _dispatcher, _transport, _state, _requests
    global _custom_event_id, _action_handler, _stage2, _stage6, _stage7, _stage3
    if _running:
        adsk.core.Application.get().userInterface.messageBox(
            "Stage 8 transport is already running"
        )
        return
    _app = adsk.core.Application.get()
    ui = _app.userInterface
    if _has_registered_runtime_resources():
        ui.messageBox(
            "Stage 8 has resources left from an earlier cleanup failure. "
            "Resolve that failure or restart Fusion before running again."
        )
        return
    _running = True
    cleanup_errors = []
    try:
        _initialize_log(_app)
        _write({
            "kind": "starting",
            "fusion_version": _app.version,
            "os": platform.platform(),
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
        })
        _load_dependencies()
        stage8_directory = os.path.dirname(__file__)
        dependency_directory = os.path.join(stage8_directory, "lib")
        if dependency_directory not in sys.path:
            sys.path.insert(0, dependency_directory)
        security = _load_module(
            "stage8_security", os.path.join(stage8_directory, "security.py")
        )
        transport = _load_module(
            "stage8_transport", os.path.join(stage8_directory, "transport.py")
        )

        token_path = security.auth_token_path()
        token = security.load_or_create_auth_token(token_path)
        _state = transport.BridgeState(_session_id)
        _requests = transport.ActionRequestStore()

        dispatcher_module = _load_module(
            "stage8_dispatcher",
            os.path.join(os.path.dirname(__file__), "..", "..", "stage7",
                         "Stage7Dispatch", "dispatcher.py"),
        )
        _dispatcher = dispatcher_module.ActionDispatcher(
            schedule=_schedule,
            read_context=_current_context,
            execute=_execute,
            report=_report_action,
            main_thread_id=threading.get_ident(),
        )
        custom_event_id = "FusionDeck.Stage8." + uuid.uuid4().hex
        custom_event = _app.registerCustomEvent(custom_event_id)
        if custom_event is None:
            raise RuntimeError("Could not register the Stage 8 action event")
        _custom_event_id = custom_event_id
        _action_handler = ActionRequestHandler()
        if not custom_event.add(_action_handler):
            raise RuntimeError("Could not register the Stage 8 action handler")

        port = transport.DEFAULT_PORT
        _transport = transport.TransportServer(
            token=token,
            state=_state,
            requests=_requests,
            submit_action=_submit_action,
            port=port,
        )
        _transport.start()
        _write({
            "kind": "transport_started",
            "address": "127.0.0.1",
            "port": port,
            "token_file": token_path,
            "protocol_version": transport.PROTOCOL_VERSION,
        })
        _stage2._run(
            context,
            context_observer=_stage6.ContextObserver(),
            record_callback=_on_context_record,
            show_notifications=False,
        )
        if not _stage2._running:
            raise RuntimeError("The Stage 6 context observer did not start")
        _running = True
        sys.stderr.write(
            "Stage 8 listening on http://127.0.0.1:{}; log: {}\n".format(
                port, _log_path
            )
        )
    except Exception:
        message = "Stage 8 startup failed:\n" + traceback.format_exc()
        if _stage2 is not None and (_stage2.handlers or _stage2._custom_event_id is not None):
            try:
                _stage2.stop({})
                if _stage2.handlers or _stage2._custom_event_id is not None:
                    raise RuntimeError(
                        "Context observer retained registered handlers after cleanup"
                    )
            except Exception:
                cleanup_errors.append({
                    "component": "context_observer",
                    "error": traceback.format_exc(),
                })
        if _transport is not None:
            try:
                _transport.stop()
            except Exception:
                cleanup_errors.append({
                    "component": "transport",
                    "error": traceback.format_exc(),
                })
        if _custom_event_id is not None:
            try:
                if not _app.unregisterCustomEvent(_custom_event_id):
                    raise RuntimeError("unregisterCustomEvent returned false")
                _custom_event_id = None
                _action_handler = None
            except Exception:
                cleanup_errors.append({
                    "component": "action_event",
                    "error": traceback.format_exc(),
                })
        _running = False
        if not _has_registered_runtime_resources():
            if _stage6 is not None:
                _stage6._engine = None
            _stage2 = None
            _stage6 = None
            _stage7 = None
            _stage3 = None
            _dispatcher = None
            _transport = None
            _state = None
            _requests = None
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
    global _running, _dispatcher, _transport, _state, _requests
    global _custom_event_id, _action_handler, _stage2, _stage6, _stage7, _stage3
    errors = []
    if _stage2 is not None:
        try:
            _stage2.stop(context)
            if _stage2.handlers or _stage2._custom_event_id is not None:
                raise RuntimeError("Context observer retained registered handlers")
            if _stage6 is not None:
                _stage6._engine = None
            _stage2 = None
            _stage6 = None
            _stage7 = None
            _stage3 = None
        except Exception:
            errors.append({
                "component": "context_observer",
                "error": traceback.format_exc(),
            })
    if _dispatcher is not None:
        try:
            _dispatcher.invalidate("Stage 8 stopped")
        except Exception:
            errors.append({"component": "dispatcher", "error": traceback.format_exc()})
    if _transport is not None:
        try:
            _transport.stop()
            _transport = None
        except Exception:
            errors.append({"component": "transport", "error": traceback.format_exc()})
    if _custom_event_id is not None:
        try:
            if not _app.unregisterCustomEvent(_custom_event_id):
                raise RuntimeError("unregisterCustomEvent returned false")
            _custom_event_id = None
            _action_handler = None
        except Exception:
            errors.append({"component": "action_event", "error": traceback.format_exc()})
    _running = False
    if _log_path is not None:
        _write({"kind": "stopped", "cleanup_errors": errors})
    if errors:
        adsk.core.Application.get().userInterface.messageBox(
            "Stage 8 stop reported cleanup errors:\n" + json.dumps(errors, indent=2)
        )
    if not _has_registered_runtime_resources():
        _dispatcher = None
        _state = None
        _requests = None
