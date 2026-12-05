import datetime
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


handlers = []
_timers = []
_lock = threading.RLock()
_event_id = None
_log_path = None
_running = False
_main_thread_id = None
_sequence = 0
_probes = {}


def _write(record):
    global _sequence
    with _lock:
        _sequence += 1
        record["sequence"] = _sequence
        record["timestamp_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with open(_log_path, "a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, ensure_ascii=True) + "\n")


def _fire(app, event_id, origin):
    with _lock:
        if not _running or event_id != _event_id:
            return
        _probes[origin] = {"sent": time.monotonic(), "callbacks": 0}
        try:
            # Only this documented queueing call runs on the timer thread.
            result = app.fireCustomEvent(event_id, origin)
            _probes[origin]["return_value_repr"] = repr(result)
            _probes[origin]["return_type"] = type(result).__name__
            _probes[origin]["return_truthy"] = bool(result)
            _write({
                "kind": "queue_return",
                "origin": origin,
                "caller_thread_id": threading.get_ident(),
                "event_id": event_id,
                "return_value_repr": repr(result),
                "return_type": type(result).__name__,
                "return_truthy": bool(result),
            })
            if not result:
                sys.stderr.write(
                    "Scheduling diagnostic: {} queue returned {} ({}); "
                    "still observing callback delivery.\n".format(
                        origin, repr(result), type(result).__name__
                    )
                )
        except Exception:
            error = traceback.format_exc()
            _probes[origin]["error"] = error
            try:
                _write({"kind": "queue_error", "origin": origin, "error": error})
            except Exception:
                error += "\nCould not write diagnostic log:\n" + traceback.format_exc()
            sys.stderr.write(error)


class DiagnosticHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        with _lock:
            if not _running:
                return
            try:
                origin = args.additionalInfo
                if origin not in _probes:
                    raise ValueError("Unrecognized diagnostic payload: {!r}".format(origin))
                probe = _probes[origin]
                probe["callbacks"] += 1
                _write({
                    "kind": "callback",
                    "origin": origin,
                    "callback_thread_id": threading.get_ident(),
                    "main_thread_id": _main_thread_id,
                    "on_main_thread": threading.get_ident() == _main_thread_id,
                    "elapsed_seconds": time.monotonic() - probe["sent"],
                    "callback_count": probe["callbacks"],
                })
            except Exception:
                sys.stderr.write("Scheduling diagnostic callback failed:\n" + traceback.format_exc())


def _summary():
    with _lock:
        if not _running:
            return
        try:
            _write({
                "kind": "observation_window_complete",
                "observation_seconds": 3.0,
                "probes": {origin: dict(probe) for origin, probe in _probes.items()},
            })
        except Exception:
            sys.stderr.write("Could not log diagnostic summary:\n" + traceback.format_exc())


def _notify(message):
    try:
        adsk.core.Application.get().userInterface.messageBox(message)
    except Exception:
        sys.stderr.write(message + "\n" + traceback.format_exc())


def _cleanup():
    global _running, _event_id
    with _lock:
        _running = False
        for timer in _timers:
            timer.cancel()
        _timers.clear()
    errors = []
    for event, handler in list(handlers):
        try:
            if not event.remove(handler):
                raise RuntimeError("CustomEvent.remove returned false")
            handlers.remove((event, handler))
        except Exception:
            errors.append(traceback.format_exc())
    if _event_id is not None and not handlers:
        try:
            if not adsk.core.Application.get().unregisterCustomEvent(_event_id):
                raise RuntimeError("unregisterCustomEvent returned false")
            _event_id = None
        except Exception:
            errors.append(traceback.format_exc())
    return errors


def run(context):
    global _event_id, _log_path, _main_thread_id, _running, _sequence, _probes
    if handlers or _event_id is not None:
        _notify("Stop the scheduling diagnostic before starting it again.")
        return
    _log_path = None
    _sequence = 0
    _probes = {}
    try:
        app = adsk.core.Application.get()
        _main_thread_id = threading.get_ident()
        directory = os.path.join(tempfile.gettempdir(), "FusionDeck", "logs")
        os.makedirs(directory, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        _log_path = os.path.join(directory, "stage-2-scheduling-{}.jsonl".format(timestamp))
        _write({
            "kind": "started", "fusion_version": app.version,
            "os": platform.platform(), "main_thread_id": _main_thread_id,
        })
        event_id = "FusionDeck.Stage2Diagnostic." + uuid.uuid4().hex
        event = app.registerCustomEvent(event_id)
        if event is None:
            raise RuntimeError("registerCustomEvent returned no event")
        _event_id = event_id
        handler = DiagnosticHandler()
        if not event.add(handler):
            raise RuntimeError("CustomEvent.add returned false")
        handlers.append((event, handler))
        _running = True
        _fire(app, event_id, "main_thread")
        _notify(
            "Scheduling diagnostic started.\nClose this message and Scripts and Add-Ins, "
            "wait 5 seconds without switching documents, then stop this add-in.\n\nLog: " + _log_path
        )
        for interval, function, args in (
            (0.1, _fire, (app, event_id, "timer_thread")),
            (3.0, _summary, ()),
        ):
            timer = threading.Timer(interval, function, args=args)
            timer.daemon = True
            _timers.append(timer)
            timer.start()
    except Exception:
        failure = traceback.format_exc()
        errors = _cleanup()
        if _log_path is not None:
            try:
                _write({"kind": "startup_failed", "error": failure, "cleanup_errors": errors})
            except Exception:
                failure += "\nCould not write log:\n" + traceback.format_exc()
        _notify("Scheduling diagnostic failed:\n" + failure + "\n" + "\n".join(errors))


def stop(context):
    errors = _cleanup()
    if _log_path is not None:
        try:
            _write({
                "kind": "stop_failed" if errors else "stopped",
                "cleanup_errors": errors,
                "probes": _probes,
            })
        except Exception:
            errors.append(traceback.format_exc())
    _notify("Scheduling diagnostic {}.\nLog: {}\n{}".format(
        "stop failed" if errors else "stopped",
        _log_path or "unavailable", "\n".join(errors)
    ))
