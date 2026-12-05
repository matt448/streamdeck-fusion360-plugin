import datetime
import importlib.util
import json
import os
import platform
import sys
import tempfile
import threading
import time
import traceback
import uuid

import adsk.core
import adsk.electron
import adsk.fusion


handlers = []
_snapshot_module = None
_log_path = None
_sequence = 0
RECHECK_INTERVAL_SECONDS = 0.1
RECHECK_TIMEOUT_SECONDS = 2.0
RECHECK_MAX_ATTEMPTS = 20
_lock = threading.RLock()
_running = False
_main_thread_id = None
_custom_event_id = None
_pending = None
_initial_delay_seconds = RECHECK_INTERVAL_SECONDS
_timeout_seconds = RECHECK_TIMEOUT_SECONDS

# These workspace/product pairs were observed on Fusion 2707.1.23.
_COMPATIBILITY = {
    ("FusionSolidEnvironment", "DesignProductType"):
        ("adsk::fusion::Design", "mechanical_design"),
    ("SchEditorEnvironement", "ElectronSchDocProductType"):
        ("adsk::electron::Schematic", "schematic"),
    ("BoardLayoutEnvironement", "ElectronPcbDocProductType"):
        ("adsk::electron::Board", "pcb"),
    ("CAMEnvironment", "CAMProductType"):
        ("adsk::cam::CAM", "unknown"),
}


def _write_record(record):
    global _sequence
    with _lock:
        _sequence += 1
        record["sequence"] = _sequence
        record["timestamp_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with open(_log_path, "a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, ensure_ascii=True) + "\n")


def _compatible(snapshot, target):
    workspace = snapshot["workspace"]
    if workspace is None or snapshot["document_name"] is None or snapshot["errors"]:
        return False
    pair = (workspace["id"], workspace["productType"])
    expected = _COMPATIBILITY.get(pair)
    return (
        pair == target and expected is not None
        and (snapshot["active_product_type"], snapshot["classification"]) == expected
    )


def _finish(outcome, reason):
    global _pending
    if _pending is None:
        return
    pending = _pending
    _pending = None
    for timer in pending["timers"]:
        timer.cancel()
    record = {
        "kind": "recheck_result",
        "transition_id": pending["id"],
        "trigger_event_sequence": pending["trigger"],
        "outcome": outcome,
        "reason": reason,
        "attempts": pending["attempts"],
        "elapsed_seconds": time.monotonic() - pending["started"],
        "context_state": "settled" if outcome == "settled" else "unavailable",
        "actions_available": False,
        "snapshot": pending["snapshot"],
        "initial_delay_seconds": pending["initial_delay_seconds"],
        "timeout_seconds": pending["timeout_seconds"],
    }
    try:
        _write_record(record)
    except Exception:
        sys.stderr.write("Stage 2 could not log recheck outcome:\n" + traceback.format_exc())
    if outcome in ("timed_out", "failed"):
        # This path can run on a timer thread: never call Autodesk logging here.
        sys.stderr.write("Stage 2 recheck {}: {}\n".format(outcome, reason))


def _expire(transition_id):
    with _lock:
        if _running and _pending is not None and _pending["id"] == transition_id:
            _finish("timed_out", "Elapsed-time limit reached; Fusion may not have become idle")


def _queue_recheck(app, event_id, transition_id):
    with _lock:
        if not _running or _pending is None or _pending["id"] != transition_id:
            return
        try:
            # This is the only Autodesk call permitted on the timer thread.
            result = app.fireCustomEvent(event_id, transition_id)
            _write_record({
                "kind": "recheck_queue_return",
                "transition_id": transition_id,
                "caller_thread_id": threading.get_ident(),
                "return_value_repr": repr(result),
                "return_type": type(result).__name__,
                "return_truthy": bool(result),
            })
            if not result:
                # Build 2707.1.23 delivered callbacks despite returning False.
                sys.stderr.write(
                    "Stage 2 queue returned {!r} ({}); awaiting actual callback "
                    "until the deadline.\n".format(result, type(result).__name__)
                )
        except Exception:
            _finish("failed", "Could not queue custom event:\n" + traceback.format_exc())


def _schedule(app):
    timer = threading.Timer(
        _pending["initial_delay_seconds"] if _pending["attempts"] == 0 else RECHECK_INTERVAL_SECONDS,
        _queue_recheck,
        args=(app, _custom_event_id, _pending["id"]),
    )
    timer.daemon = True
    _pending["timers"].append(timer)
    timer.start()


def _begin_recheck(record):
    global _pending
    with _lock:
        if not _running:
            return
        _finish("superseded", "A newer activation arrived")
        snapshot = record.get("snapshot")
        workspace = snapshot["workspace"] if snapshot is not None else None
        _pending = {
            "id": uuid.uuid4().hex,
            "trigger": record["sequence"],
            "started": time.monotonic(),
            "attempts": 0,
            "target": (workspace["id"], workspace["productType"]) if workspace else None,
            "snapshot": snapshot,
            "timers": [],
            "initial_delay_seconds": _initial_delay_seconds,
            "timeout_seconds": _timeout_seconds,
        }
        try:
            _write_record({
                "kind": "recheck_started",
                "transition_id": _pending["id"],
                "trigger_event_sequence": record["sequence"],
                "context_state": "transitioning",
                "actions_available": False,
                "target_workspace": _pending["target"],
                "initial_delay_seconds": _pending["initial_delay_seconds"],
                "timeout_seconds": _pending["timeout_seconds"],
            })
            if record.get("error") or (snapshot is not None and snapshot["errors"]):
                _finish("failed", "Activation snapshot failed; see triggering event")
                return
            watchdog = threading.Timer(
                _pending["timeout_seconds"], _expire, args=(_pending["id"],)
            )
            watchdog.daemon = True
            _pending["timers"].append(watchdog)
            watchdog.start()
            _schedule(adsk.core.Application.get())
        except Exception:
            _finish("failed", "Could not schedule recheck:\n" + traceback.format_exc())


def _recheck(transition_id):
    with _lock:
        if not _running or _pending is None or _pending["id"] != transition_id:
            return
        if threading.get_ident() != _main_thread_id:
            _finish("failed", "Custom event did not execute on the add-in's main thread")
            return
        if time.monotonic() - _pending["started"] >= _pending["timeout_seconds"]:
            _finish("timed_out", "Elapsed-time limit reached before callback")
            return
        try:
            _pending["attempts"] += 1
            app = adsk.core.Application.get()
            snapshot = _snapshot_module.collect_snapshot(app, adsk.electron, adsk.fusion)
            if _pending is None or _pending["id"] != transition_id:
                return
            _pending["snapshot"] = snapshot
            _write_record({
                "kind": "recheck_attempt",
                "transition_id": transition_id,
                "trigger_event_sequence": _pending["trigger"],
                "attempt": _pending["attempts"],
                "elapsed_seconds": time.monotonic() - _pending["started"],
                "callback_thread_id": threading.get_ident(),
                "main_thread_id": _main_thread_id,
                "snapshot": snapshot,
            })
            if snapshot["errors"]:
                _finish("failed", "Snapshot contains cast errors")
            elif time.monotonic() - _pending["started"] >= _pending["timeout_seconds"]:
                _finish("timed_out", "Snapshot completed after elapsed-time limit")
            elif _compatible(snapshot, _pending["target"]):
                _finish("settled", "Workspace/product pair agrees with observed compatibility")
            elif _pending["attempts"] >= RECHECK_MAX_ATTEMPTS:
                _finish("timed_out", "Attempt limit reached without compatible context")
            else:
                _schedule(app)
        except Exception:
            _finish("failed", "Recheck failed:\n" + traceback.format_exc())


def _report_error(message):
    sys.stderr.write(message + "\n")
    try:
        adsk.core.Application.get().log(message)
    except Exception:
        sys.stderr.write("Could not log to Fusion:\n" + traceback.format_exc())


def _observe(event_name):
    if not _running:
        return
    if event_name not in ("documentActivated", "workspaceActivated"):
        with _lock:
            _finish("superseded", "Transition or closure event: " + event_name)
    record = {
        "kind": "event", "event": event_name,
        "context_state": "transitioning", "actions_available": False,
    }
    try:
        app = adsk.core.Application.get()
        record["snapshot"] = _snapshot_module.collect_snapshot(
            app, adsk.electron, adsk.fusion
        )
    except Exception:
        record["error"] = traceback.format_exc()
        _report_error("Stage 2 {} snapshot failed:\n{}".format(event_name, record["error"]))
    else:
        if record["snapshot"]["errors"]:
            _report_error("Stage 2 {} cast errors:\n{}".format(
                event_name, json.dumps(record["snapshot"]["errors"], indent=2)
            ))
    try:
        _write_record(record)
    except Exception:
        _report_error("Stage 2 event log failed:\n" + traceback.format_exc())
        with _lock:
            _finish("failed", "Could not log activation event")
        return
    if event_name in ("documentActivated", "workspaceActivated"):
        _begin_recheck(record)


class WorkspacePreActivateHandler(adsk.core.WorkspaceEventHandler):
    def notify(self, args):
        _observe("workspacePreActivate")


class WorkspaceActivatedHandler(adsk.core.WorkspaceEventHandler):
    def notify(self, args):
        _observe("workspaceActivated")


class WorkspacePreDeactivateHandler(adsk.core.WorkspaceEventHandler):
    def notify(self, args):
        _observe("workspacePreDeactivate")


class WorkspaceDeactivatedHandler(adsk.core.WorkspaceEventHandler):
    def notify(self, args):
        _observe("workspaceDeactivated")


class DocumentActivatingHandler(adsk.core.DocumentEventHandler):
    def notify(self, args):
        _observe("documentActivating")


class DocumentActivatedHandler(adsk.core.DocumentEventHandler):
    def notify(self, args):
        _observe("documentActivated")


class DocumentDeactivatingHandler(adsk.core.DocumentEventHandler):
    def notify(self, args):
        _observe("documentDeactivating")


class DocumentDeactivatedHandler(adsk.core.DocumentEventHandler):
    def notify(self, args):
        _observe("documentDeactivated")


class DocumentClosingHandler(adsk.core.DocumentEventHandler):
    def notify(self, args):
        _observe("documentClosing")


class RecheckHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            _recheck(args.additionalInfo)
        except Exception:
            with _lock:
                _finish("failed", "Custom event handler failed:\n" + traceback.format_exc())


def _stop_rechecks():
    global _running
    with _lock:
        _running = False
        _finish("superseded", "Add-in stopped")


def _unregister_custom_event():
    global _custom_event_id
    errors = []
    if _custom_event_id is not None and not any(
        name == "settledContextRecheck" for _, _, name in handlers
    ):
        try:
            if not adsk.core.Application.get().unregisterCustomEvent(_custom_event_id):
                raise RuntimeError("unregisterCustomEvent returned false")
            _custom_event_id = None
        except Exception:
            errors.append({"event": "settledContextRecheck", "error": traceback.format_exc()})
    return errors


def _remove_handlers():
    errors = []
    for event, handler, event_name in list(reversed(handlers)):
        try:
            if not event.remove(handler):
                raise RuntimeError("Event.remove returned false")
            handlers.remove((event, handler, event_name))
        except Exception:
            errors.append({
                "event": event_name,
                "error": traceback.format_exc(),
            })
    return errors


def _notify(message):
    try:
        adsk.core.Application.get().userInterface.messageBox(message)
    except Exception:
        _report_error(message + "\nCould not display message:\n" + traceback.format_exc())


def _run(context, stop_test_mode=False):
    global _snapshot_module, _log_path, _sequence, _running, _main_thread_id, _custom_event_id
    global _initial_delay_seconds, _timeout_seconds
    if handlers or _custom_event_id is not None:
        _notify("Stage 2 still has registered handlers. Stop it before running again.")
        return
    _log_path = None
    _sequence = 0
    _initial_delay_seconds = 10.0 if stop_test_mode else RECHECK_INTERVAL_SECONDS
    _timeout_seconds = 15.0 if stop_test_mode else RECHECK_TIMEOUT_SECONDS
    try:
        app = adsk.core.Application.get()
        _main_thread_id = threading.get_ident()
        ui = app.userInterface
        directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
        os.makedirs(directory, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc)
        _log_path = os.path.join(
            directory, "stage-2-{}.jsonl".format(timestamp.strftime("%Y%m%dT%H%M%S%fZ"))
        )
        script_path = os.path.join(
            os.path.dirname(__file__), "..", "..", "stage1",
            "Stage1Snapshot", "Stage1Snapshot.py"
        )
        spec = importlib.util.spec_from_file_location("stage1_snapshot", script_path)
        if spec is None or spec.loader is None:
            raise ImportError("Could not load the Stage 1 snapshot script")
        _snapshot_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_snapshot_module)
        started_record = {
            "kind": "started",
            "fusion_version": app.version,
            "os": platform.platform(),
            "snapshot": _snapshot_module.collect_snapshot(app, adsk.electron, adsk.fusion),
            "recheck_interval_seconds": RECHECK_INTERVAL_SECONDS,
            "recheck_timeout_seconds": _timeout_seconds,
            "recheck_initial_delay_seconds": _initial_delay_seconds,
            "mode": "stop_test" if stop_test_mode else "normal",
            "recheck_max_attempts": RECHECK_MAX_ATTEMPTS,
            "main_thread_id": _main_thread_id,
            "scheduling_api": "Application.fireCustomEvent -> CustomEventHandler.notify",
        }
        _write_record(started_record)
        event_id = "FusionDeck.Stage2." + uuid.uuid4().hex
        custom_event = app.registerCustomEvent(event_id)
        if custom_event is None:
            raise RuntimeError("registerCustomEvent returned no event")
        _custom_event_id = event_id
        recheck_handler = RecheckHandler()
        if not custom_event.add(recheck_handler):
            raise RuntimeError("Could not register settled-context handler")
        handlers.append((custom_event, recheck_handler, "settledContextRecheck"))
        registrations = (
            (ui, "workspacePreActivate", WorkspacePreActivateHandler),
            (ui, "workspaceActivated", WorkspaceActivatedHandler),
            (ui, "workspacePreDeactivate", WorkspacePreDeactivateHandler),
            (ui, "workspaceDeactivated", WorkspaceDeactivatedHandler),
            (app, "documentActivating", DocumentActivatingHandler),
            (app, "documentActivated", DocumentActivatedHandler),
            (app, "documentDeactivating", DocumentDeactivatingHandler),
            (app, "documentDeactivated", DocumentDeactivatedHandler),
            (app, "documentClosing", DocumentClosingHandler),
        )
        for owner, event_name, handler_type in registrations:
            event = getattr(owner, event_name)
            handler = handler_type()
            if not event.add(handler):
                raise RuntimeError("Could not register {}".format(event_name))
            handlers.append((event, handler, event_name))
        _running = True
        if stop_test_mode:
            _notify(
                "Stage 2 STOP TEST mode.\nLog: {}\n\n"
                "Close this message, then stop Stage2StopTest within 10 seconds. "
                "Do not switch documents or workspaces.".format(_log_path)
            )
            _begin_recheck(started_record)
        else:
            _notify("Stage 2 is observing events.\nLog: {}\n\n"
                    "Switch fixtures/workspaces, then stop this add-in.".format(_log_path))
    except Exception:
        _stop_rechecks()
        failure = {
            "kind": "startup_failed",
            "error": traceback.format_exc(),
            "cleanup_errors": _remove_handlers() + _unregister_custom_event(),
        }
        if _log_path is not None:
            try:
                _write_record(failure)
            except Exception:
                failure["log_error"] = traceback.format_exc()
        message = "Stage 2 startup failed:\n" + json.dumps(failure, indent=2)
        _report_error(message)
        _notify(message)


def run(context):
    _run(context)


def stop(context):
    global _snapshot_module
    _stop_rechecks()
    errors = _remove_handlers() + _unregister_custom_event()
    if _log_path is not None:
        try:
            _write_record({
                "kind": "stop_failed" if errors else "stopped",
                "cleanup_errors": errors,
            })
        except Exception:
            errors.append({"log_error": traceback.format_exc()})
    if errors:
        message = "Stage 2 stop failed:\n" + json.dumps(errors, indent=2)
        _report_error(message)
        _notify(message)
    else:
        _snapshot_module = None
        _notify("Stage 2 stopped; all handlers removed.\nLog: {}".format(
            _log_path or "No session started"
        ))
