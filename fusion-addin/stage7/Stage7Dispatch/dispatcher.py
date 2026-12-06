import threading
import traceback


ACTION_COMMANDS = {"ratsnest": "RATSNEST;"}


class ActionDispatcher:
    def __init__(
        self, schedule, read_context, execute, report, main_thread_id=None,
        queue_timeout_seconds=5.0,
    ):
        self._schedule = schedule
        self._read_context = read_context
        self._execute = execute
        self._report = report
        self._main_thread_id = main_thread_id or threading.get_ident()
        self._queue_timeout_seconds = queue_timeout_seconds
        self._lock = threading.RLock()
        self._generation = 0
        self._context = None
        self._pending = {}

    @property
    def generation(self):
        with self._lock:
            return self._generation

    def set_context(self, document_id, is_pcb):
        with self._lock:
            if document_id and is_pcb:
                self._context = {
                    "document_id": document_id,
                    "generation": self._generation,
                    "is_pcb": True,
                }
            else:
                self._context = None

    def invalidate(self, reason):
        with self._lock:
            self._generation += 1
            self._context = None
            pending = list(self._pending.values())
            self._pending.clear()
        for request in pending:
            request["timer"].cancel()
            self._report({
                "request_id": request["request_id"],
                "action": request["action"],
                "status": "cancelled",
                "reason": reason,
            })

    def submit(self, request_id, action, expected_document_id, expected_generation):
        if action not in ACTION_COMMANDS:
            result = {
                "request_id": request_id,
                "action": action,
                "status": "rejected",
                "reason": "Unsupported action",
            }
            self._report(result)
            return result
        with self._lock:
            context = self._context
            if (
                context is None
                or expected_generation != self._generation
                or expected_document_id != context["document_id"]
                or context["generation"] != self._generation
            ):
                result = {
                    "request_id": request_id,
                    "action": action,
                    "status": "rejected",
                    "reason": "No matching settled PCB context",
                }
                self._report(result)
                return result
            if request_id in self._pending:
                result = {
                    "request_id": request_id,
                    "action": action,
                    "status": "rejected",
                    "reason": "Duplicate request ID",
                }
                self._report(result)
                return result
            request = {
                "request_id": request_id,
                "action": action,
                "document_id": expected_document_id,
                "generation": expected_generation,
            }
            request["timer"] = threading.Timer(
                self._queue_timeout_seconds, self._expire, args=(request_id,)
            )
            self._pending[request_id] = request
        queued_result = {
            "request_id": request_id,
            "action": action,
            "status": "queued",
            "document_id": expected_document_id,
            "generation": expected_generation,
        }
        self._report(queued_result)
        try:
            request["timer"].start()
        except Exception:
            with self._lock:
                self._pending.pop(request_id, None)
            result = {
                "request_id": request_id,
                "action": action,
                "status": "failed",
                "reason": "Could not start action queue timeout",
                "error": traceback.format_exc(),
            }
            self._report(result)
            return result
        try:
            queue_return = self._schedule(request_id)
        except Exception:
            with self._lock:
                self._pending.pop(request_id, None)
            request["timer"].cancel()
            result = {
                "request_id": request_id,
                "action": action,
                "status": "failed",
                "reason": "Could not queue action",
                "error": traceback.format_exc(),
            }
            self._report(result)
            return result
        return {**queued_result, "queue_return": repr(queue_return)}

    def dispatch(self, request_id):
        if threading.get_ident() != self._main_thread_id:
            result = self._take_pending(
                request_id,
                "failed",
                "Fusion action callback did not run on the main thread",
            )
            return result
        with self._lock:
            request = self._pending.get(request_id)
            if request is None:
                return None
            if (
                request["generation"] != self._generation
                or self._context is None
                or self._context["document_id"] != request["document_id"]
            ):
                self._pending.pop(request_id, None)
                request["timer"].cancel()
                result = {
                    "request_id": request_id,
                    "action": request["action"],
                    "status": "cancelled",
                    "reason": "Context changed before execution",
                }
                self._report(result)
                return result

        try:
            fresh_context = self._read_context()
        except Exception:
            return self._take_pending(
                request_id,
                "failed",
                "Could not read the active Fusion context",
                error=traceback.format_exc(),
            )

        with self._lock:
            request = self._pending.get(request_id)
            if request is None:
                return None
            if (
                request["generation"] != self._generation
                or self._context is None
                or self._context["document_id"] != request["document_id"]
                or not isinstance(fresh_context, dict)
                or fresh_context.get("document_id") != request["document_id"]
                or fresh_context.get("is_pcb") is not True
            ):
                self._pending.pop(request_id, None)
                request["timer"].cancel()
                result = {
                    "request_id": request_id,
                    "action": request["action"],
                    "status": "rejected",
                    "reason": "Fresh context no longer matches the queued PCB document",
                }
                self._report(result)
                return result
            self._pending.pop(request_id, None)
            request["timer"].cancel()

        try:
            execution = self._execute(fresh_context, ACTION_COMMANDS[request["action"]])
            if not isinstance(execution, dict) or "success" not in execution:
                raise RuntimeError("Command executor returned an incomplete result")
            result = {
                "request_id": request_id,
                "action": request["action"],
                "document_id": request["document_id"],
                "status": "succeeded" if execution["success"] else "failed",
                "execution": execution,
            }
        except Exception:
            result = {
                "request_id": request_id,
                "action": request["action"],
                "document_id": request["document_id"],
                "status": "failed",
                "reason": "RATSNEST execution failed",
                "error": traceback.format_exc(),
            }
        self._report(result)
        return result

    def _take_pending(self, request_id, status, reason, error=None):
        with self._lock:
            request = self._pending.pop(request_id, None)
        if request is None:
            return None
        request["timer"].cancel()
        result = {
            "request_id": request_id,
            "action": request["action"],
            "status": status,
            "reason": reason,
        }
        if error is not None:
            result["error"] = error
        self._report(result)
        return result

    def _expire(self, request_id):
        with self._lock:
            request = self._pending.pop(request_id, None)
        if request is None:
            return
        request["timer"].cancel()
        self._report({
            "request_id": request_id,
            "action": request["action"],
            "status": "timed_out",
            "reason": "Fusion did not start the queued callback before the deadline",
        })
