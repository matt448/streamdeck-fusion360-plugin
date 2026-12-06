import asyncio
from collections import OrderedDict
import copy
import datetime
import json
import secrets
import sys
import threading
import traceback
import uuid
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web


PROTOCOL_VERSION = 1
PROTOCOL_HEADER = "X-FusionDeck-Protocol-Version"
DEFAULT_PORT = 47653
MAX_BODY_BYTES = 16 * 1024
MAX_CLIENT_QUEUE = 64
MAX_REQUEST_RESULTS = 128
TERMINAL_ACTION_STATUSES = {
    "succeeded", "failed", "rejected", "cancelled", "timed_out",
}
ACTION_STATUSES = TERMINAL_ACTION_STATUSES | {"queued"}


def _timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def error_response(status, code, message):
    return web.json_response(
        {
            "protocol_version": PROTOCOL_VERSION,
            "error": {"code": code, "message": message},
        },
        status=status,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


class BridgeState:
    def __init__(self, session_id):
        self._lock = threading.RLock()
        self._session_id = session_id
        self._sequence = 0
        self._publisher = None
        self._snapshot = {
            "protocol_version": PROTOCOL_VERSION,
            "type": "snapshot",
            "seq": 0,
            "session_id": session_id,
            "timestamp_utc": _timestamp(),
            "transition_id": "initial",
            "generation": 0,
            "context_state": "unknown",
            "context": None,
            "capabilities": {
                "ratsnest": {"available": False, "reason": "No settled context"}
            },
        }

    def bind_publisher(self, publisher):
        with self._lock:
            self._publisher = publisher

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self._snapshot)

    def update_context(
        self, context_state, snapshot, transition_id, generation, reason=None
    ):
        snapshot = snapshot if isinstance(snapshot, dict) else {}
        identity = snapshot.get("document_identity") or {}
        product_identity = snapshot.get("product_document_identity") or {}
        workspace = snapshot.get("workspace")
        document_id = (
            identity.get("creation_id") if identity.get("status") == "unique" else None
        )
        context = {
            "document_id": document_id,
            "document_name": snapshot.get("document_name"),
            "classification": snapshot.get("classification", "unknown"),
            "active_product_type": snapshot.get("active_product_type"),
            "workspace": {
                "id": workspace.get("id"),
                "name": workspace.get("name"),
                "product_type": workspace.get("productType"),
            } if isinstance(workspace, dict) else None,
            "identity_status": identity.get("status", "unknown"),
            "product_document_identity": product_identity,
            "errors": snapshot.get("errors", []),
        }
        identities_match = (
            document_id is not None
            and product_identity.get("status") == "unique"
            and product_identity.get("creation_id") == document_id
        )
        ratsnest_available = (
            context_state == "settled"
            and snapshot.get("classification") == "pcb"
            and snapshot.get("document_name") == "test-pcb"
            and identities_match
            and not snapshot.get("errors")
        )
        if ratsnest_available:
            ratsnest_reason = None
        elif context_state != "settled":
            ratsnest_reason = "Context is not settled"
        elif not identities_match:
            ratsnest_reason = "Document identity is not verified"
        elif snapshot.get("classification") != "pcb":
            ratsnest_reason = "RATSNEST is only available in a PCB context"
        elif snapshot.get("document_name") != "test-pcb":
            ratsnest_reason = "Only the disposable test-pcb fixture is enabled"
        else:
            ratsnest_reason = "Context snapshot contains errors"
        state = {
            "transition_id": transition_id,
            "generation": generation,
            "context_state": context_state,
            "reason": reason,
            "context": context,
            "capabilities": {
                "ratsnest": {
                    "available": ratsnest_available,
                    "reason": ratsnest_reason,
                }
            },
        }
        return self._publish_state(state)

    def publish_action_result(self, result):
        with self._lock:
            self._sequence += 1
            self._snapshot["seq"] = self._sequence
            self._snapshot["timestamp_utc"] = _timestamp()
            event = {
                "protocol_version": PROTOCOL_VERSION,
                "type": "action_result",
                "seq": self._sequence,
                "session_id": self._session_id,
                "timestamp_utc": self._snapshot["timestamp_utc"],
                "transition_id": self._snapshot["transition_id"],
                "action_result": copy.deepcopy(result),
            }
            self._publish_locked(event)
            return copy.deepcopy(event)

    def _publish_state(self, state):
        with self._lock:
            self._sequence += 1
            timestamp = _timestamp()
            self._snapshot = {
                "protocol_version": PROTOCOL_VERSION,
                "type": "snapshot",
                "seq": self._sequence,
                "session_id": self._session_id,
                "timestamp_utc": timestamp,
                **copy.deepcopy(state),
            }
            event = {**self._snapshot, "type": "state"}
            self._publish_locked(event)
            return copy.deepcopy(self._snapshot)

    def _publish_locked(self, event):
        if self._publisher is not None:
            self._publisher(copy.deepcopy(event))


class ActionRequestStore:
    def __init__(self, max_results=MAX_REQUEST_RESULTS):
        self._lock = threading.RLock()
        self._items = OrderedDict()
        self._max_results = max_results

    def reserve(self, request):
        request_id = request["request_id"]
        with self._lock:
            existing = self._items.get(request_id)
            if existing is not None:
                if existing["request"] != request:
                    return "conflict", copy.deepcopy(existing)
                return "existing", copy.deepcopy(existing)
            if len(self._items) >= self._max_results:
                raise OverflowError("Too many pending action requests")
            item = {"request": copy.deepcopy(request), "status": "received", "result": None}
            self._items[request_id] = item
            return "new", copy.deepcopy(item)

    def update(self, result):
        request_id = result.get("request_id")
        if (
            not isinstance(request_id, str)
            or result.get("status") not in ACTION_STATUSES
        ):
            return False
        with self._lock:
            item = self._items.get(request_id)
            if item is None:
                return False
            item["status"] = result.get("status", "failed")
            item["result"] = copy.deepcopy(result)
            self._items.move_to_end(request_id)
            return True

    def get(self, request_id):
        with self._lock:
            item = self._items.get(request_id)
            return copy.deepcopy(item) if item is not None else None

class TransportServer:
    def __init__(self, token, state, requests, submit_action, port=DEFAULT_PORT):
        self._token = token
        self._state = state
        self._requests = requests
        self._submit_action = submit_action
        self._port = port
        self._ready = threading.Event()
        self._thread = None
        self._loop = None
        self._stop_event = None
        self._stop_requested = threading.Event()
        self._runner = None
        self._startup_error = None
        self._clients = {}

    @property
    def port(self):
        return self._port

    def start(self, timeout=10.0):
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("Stage 8 transport is already running")
        self._ready.clear()
        self._startup_error = None
        self._stop_requested.clear()
        self._thread = threading.Thread(
            target=self._thread_main,
            name="FusionDeck-Stage8-Transport",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout):
            raise TimeoutError("Stage 8 transport did not finish starting in time")
        if self._startup_error is not None:
            raise RuntimeError("Stage 8 transport failed to start") from self._startup_error

    def stop(self, timeout=10.0):
        if self._thread is None:
            return
        self._stop_requested.set()
        if (
            self._loop is not None and not self._loop.is_closed()
            and self._stop_event is not None
        ):
            self._loop.call_soon_threadsafe(self._stop_event.set)
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise TimeoutError("Stage 8 transport did not stop in time")
        self._thread = None

    def publish(self, event):
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._enqueue_event, event)
        except RuntimeError:
            sys.stderr.write(
                "Stage 8 event loop stopped before an update could be queued.\n"
            )

    def create_app(self):
        async def security_middleware(request, handler):
            return await self._security_middleware(request, handler)

        app = web.Application(
            client_max_size=MAX_BODY_BYTES,
            middlewares=[web.middleware(security_middleware)],
        )
        app.add_routes([
            web.get("/v1/state", self._get_state),
            web.post("/v1/actions", self._post_action),
            web.get("/v1/actions/{request_id}", self._get_action),
            web.get("/v1/events", self._events),
        ])
        app.on_startup.append(self._on_startup)
        app.on_shutdown.append(self._close_clients)
        app.on_cleanup.append(self._on_cleanup)
        return app

    async def _on_startup(self, app):
        self._loop = asyncio.get_running_loop()
        self._state.bind_publisher(self.publish)

    async def _on_cleanup(self, app):
        if self._loop is asyncio.get_running_loop():
            self._loop = None

    def _thread_main(self):
        try:
            asyncio.run(self._serve())
        except Exception as error:
            self._startup_error = error
            self._ready.set()
            sys.stderr.write(
                "Stage 8 transport thread failed:\n" + traceback.format_exc()
            )
        finally:
            self._loop = None
            self._stop_event = None

    async def _serve(self):
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        self._state.bind_publisher(self.publish)
        self._runner = web.AppRunner(self.create_app(), access_log=None)
        try:
            await self._runner.setup()
            site = web.TCPSite(self._runner, "127.0.0.1", self._port)
            await site.start()
            self._ready.set()
            if self._stop_requested.is_set():
                self._stop_event.set()
            await self._stop_event.wait()
        finally:
            try:
                await self._runner.cleanup()
            finally:
                self._runner = None

    async def _security_middleware(self, request, handler):
        if request.remote != "127.0.0.1":
            return error_response(403, "loopback_only", "Only IPv4 loopback clients are allowed")
        try:
            host = urlsplit("//" + request.headers.get("Host", ""))
            host_port = host.port
            socket_name = request.transport.get_extra_info("sockname")
        except (AttributeError, ValueError):
            return error_response(403, "invalid_host", "The Host header is invalid")
        if (
            host.hostname != "127.0.0.1"
            or host_port is None
            or socket_name is None
            or host_port != socket_name[1]
        ):
            return error_response(403, "invalid_host", "Use the bound 127.0.0.1 address")
        if "Origin" in request.headers:
            return error_response(
                403, "origin_not_allowed", "Browser-originated requests are not accepted"
            )
        authorization = request.headers.get("Authorization", "")
        scheme, separator, supplied_token = authorization.partition(" ")
        if (
            not separator
            or scheme.lower() != "bearer"
            or not secrets.compare_digest(
                supplied_token.strip().encode("utf-8"), self._token.encode("utf-8")
            )
        ):
            return error_response(401, "unauthorized", "A valid bearer token is required")
        if request.headers.get(PROTOCOL_HEADER) != str(PROTOCOL_VERSION):
            return error_response(
                426,
                "unsupported_protocol",
                "Set {} to {}".format(PROTOCOL_HEADER, PROTOCOL_VERSION),
            )
        try:
            response = await handler(request)
        except web.HTTPRequestEntityTooLarge:
            return error_response(413, "request_too_large", "Request body exceeds 16 KiB")
        except web.HTTPException as error:
            return error_response(error.status, "http_error", error.reason)
        except Exception:
            sys.stderr.write("Stage 8 request handler failed:\n" + traceback.format_exc())
            return error_response(500, "internal_error", "The request could not be completed")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    async def _get_state(self, request):
        return web.json_response(self._state.snapshot())

    async def _post_action(self, request):
        if request.content_type != "application/json":
            return error_response(415, "content_type", "Use application/json")
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, web.HTTPBadRequest):
            return error_response(400, "invalid_json", "Request body must be valid JSON")
        validation_error = self._validate_action_body(body)
        if validation_error is not None:
            return error_response(400, "invalid_request", validation_error)

        try:
            disposition, item = self._requests.reserve(body)
        except OverflowError:
            return error_response(429, "too_many_requests", "Too many pending action requests")
        if disposition == "conflict":
            return error_response(
                409, "request_id_conflict", "request_id was already used with another payload"
            )
        if disposition == "existing":
            status = item["status"]
            return web.json_response(
                {
                    "request_id": body["request_id"],
                    "status": status,
                    "result": item["result"],
                },
                status=200 if status in TERMINAL_ACTION_STATUSES else 202,
            )

        state = self._state.snapshot()
        rejection = self._state_rejection(body, state)
        if rejection is not None:
            result = {
                "request_id": body["request_id"],
                "action": body["action"],
                "status": "rejected",
                "reason": rejection,
            }
            self._requests.update(result)
            self._state.publish_action_result(result)
            return web.json_response(
                {"request_id": body["request_id"], "status": "rejected", "result": result},
                status=409,
            )
        try:
            result = self._submit_action(body)
        except Exception:
            sys.stderr.write("Stage 8 action submission failed:\n" + traceback.format_exc())
            result = {
                "request_id": body["request_id"],
                "action": body["action"],
                "status": "failed",
                "reason": "Action submission failed",
            }
            self._requests.update(result)
            self._state.publish_action_result(result)
            return web.json_response(
                {"request_id": body["request_id"], "status": "failed", "result": result},
                status=503,
            )

        if (
            not isinstance(result, dict)
            or result.get("request_id") != body["request_id"]
            or result.get("status") not in ACTION_STATUSES
        ):
            result = {
                "request_id": body["request_id"],
                "action": body["action"],
                "status": "failed",
                "reason": "Action dispatcher returned an invalid result",
            }
            self._requests.update(result)
            self._state.publish_action_result(result)
            return web.json_response(
                {"request_id": body["request_id"], "status": "failed", "result": result},
                status=503,
            )

        item = self._requests.get(body["request_id"])
        if item is not None and item["status"] == "received" and isinstance(result, dict):
            self._requests.update(result)
            item = self._requests.get(body["request_id"])
        status = item["status"] if item is not None else "queued"
        return web.json_response(
            {
                "request_id": body["request_id"],
                "status": status,
                "result": item["result"] if item is not None else result,
            },
            status=200 if status in TERMINAL_ACTION_STATUSES else 202,
        )

    async def _get_action(self, request):
        request_id = request.match_info["request_id"]
        try:
            request_id = str(uuid.UUID(request_id))
        except (ValueError, AttributeError):
            return error_response(404, "not_found", "Action request was not found")
        item = self._requests.get(request_id)
        if item is None:
            return error_response(404, "not_found", "Action request was not found")
        return web.json_response(item)

    async def _events(self, request):
        websocket = web.WebSocketResponse(heartbeat=20, max_msg_size=1024)
        await websocket.prepare(request)
        queue = asyncio.Queue(maxsize=MAX_CLIENT_QUEUE)
        self._clients[websocket] = queue
        initial = self._state.snapshot()
        last_sequence = initial["seq"]
        try:
            await websocket.send_json(initial)
            sender = asyncio.create_task(self._send_events(websocket, queue, last_sequence))
            receiver = asyncio.create_task(self._receive_only(websocket))
            done, pending = await asyncio.wait(
                (sender, receiver), return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                task.result()
        finally:
            self._clients.pop(websocket, None)
            if not websocket.closed:
                await websocket.close()
        return websocket

    async def _send_events(self, websocket, queue, last_sequence):
        while not websocket.closed:
            event = await queue.get()
            sequence = event["seq"]
            if sequence <= last_sequence:
                continue
            if sequence != last_sequence + 1:
                await websocket.close(code=1013, message=b"Event sequence gap; reconnect")
                return
            await websocket.send_json(event)
            last_sequence = sequence

    async def _receive_only(self, websocket):
        async for message in websocket:
            if message.type in (WSMsgType.TEXT, WSMsgType.BINARY):
                await websocket.close(
                    code=1008, message=b"WebSocket is a read-only event stream"
                )
                return

    async def _close_clients(self, app):
        clients = list(self._clients)
        if clients:
            await asyncio.gather(
                *(
                    client.close(code=1001, message=b"Fusion add-in stopping")
                    for client in clients
                ),
                return_exceptions=True,
            )

    def _enqueue_event(self, event):
        for websocket, queue in list(self._clients.items()):
            try:
                queue.put_nowait(copy.deepcopy(event))
            except asyncio.QueueFull:
                asyncio.create_task(
                    websocket.close(code=1013, message=b"Client is too slow; reconnect")
                )
                self._clients.pop(websocket, None)

    @staticmethod
    def _validate_action_body(body):
        required = {
            "protocol_version", "request_id", "action", "session_id",
            "transition_id", "document_id", "generation",
        }
        if not isinstance(body, dict) or set(body) != required:
            return "Request must contain exactly the documented fields"
        if type(body["protocol_version"]) is not int or body["protocol_version"] != 1:
            return "protocol_version must be 1"
        try:
            body["request_id"] = str(uuid.UUID(body["request_id"]))
        except (TypeError, ValueError, AttributeError):
            return "request_id must be a UUID"
        if body["action"] != "ratsnest":
            return "Only the ratsnest action is supported"
        for field in ("session_id", "transition_id", "document_id"):
            value = body[field]
            if not isinstance(value, str) or not value or len(value) > 256:
                return "{} must be a non-empty string of at most 256 characters".format(field)
        if type(body["generation"]) is not int or body["generation"] < 0:
            return "generation must be a non-negative integer"
        return None

    @staticmethod
    def _state_rejection(body, state):
        if body["session_id"] != state["session_id"]:
            return "Service session changed; fetch a fresh state snapshot"
        if body["transition_id"] != state["transition_id"]:
            return "Context transition changed; fetch a fresh state snapshot"
        if body["generation"] != state["generation"]:
            return "Context generation changed; fetch a fresh state snapshot"
        if state["context_state"] != "settled":
            return "Fusion context is not settled"
        context = state.get("context") or {}
        capability = state["capabilities"]["ratsnest"]
        if not capability["available"]:
            return capability["reason"] or "RATSNEST is unavailable in this context"
        if body["document_id"] != context.get("document_id"):
            return "Active document changed; fetch a fresh state snapshot"
        return None
