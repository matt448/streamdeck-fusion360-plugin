import asyncio
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

import aiohttp
from aiohttp.test_utils import TestClient, TestServer


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "stage8" / "Stage8Bridge"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


transport = load_module("stage8_transport_test", BRIDGE / "transport.py")
security = load_module("stage8_security_test", BRIDGE / "security.py")


def pcb_snapshot():
    return {
        "classification": "pcb",
        "document_name": "test-pcb",
        "active_product_type": "adsk::electron::Board",
        "workspace": {
            "id": "BoardLayoutEnvironement",
            "name": "PCB",
            "productType": "ElectronPcbDocProductType",
        },
        "document_identity": {"status": "unique", "creation_id": "pcb-1"},
        "product_document_identity": {
            "status": "unique",
            "creation_id": "pcb-1",
        },
        "errors": [],
    }


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = transport.BridgeState("session-1")
        self.requests = transport.ActionRequestStore()
        self.submissions = []

        def submit_action(body):
            self.submissions.append(body.copy())
            result = {
                "request_id": body["request_id"],
                "action": body["action"],
                "status": "queued",
                "document_id": body["document_id"],
                "generation": body["generation"],
            }
            self.requests.update(result)
            self.state.publish_action_result(result)
            return result

        self.server = transport.TransportServer(
            "a" * 43, self.state, self.requests, submit_action, port=0
        )
        self.state.update_context("settled", pcb_snapshot(), "transition-1", 4)
        self.test_server = TestServer(self.server.create_app())
        self.client = TestClient(self.test_server)
        await self.client.start_server()
        self.headers = {
            "Authorization": "Bearer " + "a" * 43,
            transport.PROTOCOL_HEADER: str(transport.PROTOCOL_VERSION),
        }

    async def asyncTearDown(self):
        await self.client.close()

    def action_body(self, **overrides):
        body = {
            "protocol_version": 1,
            "request_id": str(uuid.uuid4()),
            "action": "ratsnest",
            "session_id": "session-1",
            "transition_id": "transition-1",
            "document_id": "pcb-1",
            "generation": 4,
        }
        body.update(overrides)
        return body

    async def test_authentication_origin_host_and_protocol_are_enforced(self):
        response = await self.client.get("/v1/state")
        self.assertEqual(response.status, 401)

        response = await self.client.get(
            "/v1/state",
            headers={**self.headers, "Authorization": "Bearer wrong"},
        )
        self.assertEqual(response.status, 401)

        response = await self.client.get(
            "/v1/state",
            headers={**self.headers, transport.PROTOCOL_HEADER: "2"},
        )
        self.assertEqual(response.status, 426)

        response = await self.client.get(
            "/v1/state", headers={**self.headers, "Origin": "https://example.test"}
        )
        self.assertEqual(response.status, 403)

        response = await self.client.get(
            "/v1/state", headers={**self.headers, "Host": "127.0.0.1:1"}
        )
        self.assertEqual(response.status, 403)

    async def test_state_snapshot_and_action_submission_are_idempotent(self):
        response = await self.client.get("/v1/state", headers=self.headers)
        self.assertEqual(response.status, 200)
        snapshot = await response.json()
        self.assertEqual(snapshot["type"], "snapshot")
        self.assertEqual(snapshot["context_state"], "settled")
        self.assertTrue(snapshot["capabilities"]["ratsnest"]["available"])

        body = self.action_body()
        response = await self.client.post(
            "/v1/actions", headers=self.headers, json=body
        )
        self.assertEqual(response.status, 202)
        accepted = await response.json()
        self.assertEqual(accepted["status"], "queued")
        self.assertEqual(len(self.submissions), 1)

        response = await self.client.post(
            "/v1/actions", headers=self.headers, json=body
        )
        self.assertEqual(response.status, 202)
        self.assertEqual(len(self.submissions), 1)
        conflicting = {**body, "generation": 5}
        response = await self.client.post(
            "/v1/actions", headers=self.headers, json=conflicting
        )
        self.assertEqual(response.status, 409)

        response = await self.client.get(
            "/v1/actions/" + body["request_id"], headers=self.headers
        )
        stored = await response.json()
        self.assertEqual(response.status, 200)
        self.assertEqual(stored["status"], "queued")

    async def test_other_pcb_names_allow_guarded_action_submission(self):
        other = pcb_snapshot()
        other["document_name"] = "another-pcb"
        self.state.update_context("settled", other, "transition-2", 5)
        self.assertTrue(self.state.snapshot()["capabilities"]["ratsnest"]["available"])
        response = await self.client.post(
            "/v1/actions", headers=self.headers,
            json=self.action_body(transition_id="transition-2", generation=5),
        )
        self.assertEqual(response.status, 202)
        self.assertEqual(len(self.submissions), 1)
        other["product_document_identity"]["creation_id"] = "different-pcb"
        self.state.update_context("settled", other, "transition-3", 6)
        self.assertFalse(self.state.snapshot()["capabilities"]["ratsnest"]["available"])
        response = await self.client.post(
            "/v1/actions", headers=self.headers,
            json=self.action_body(transition_id="transition-3", generation=6),
        )
        self.assertEqual(response.status, 409)
        self.assertEqual(len(self.submissions), 1)

    async def test_stale_and_invalid_requests_never_reach_fusion_dispatch(self):
        body = self.action_body(generation=5)
        response = await self.client.post(
            "/v1/actions", headers=self.headers, json=body
        )
        self.assertEqual(response.status, 409)
        self.assertEqual((await response.json())["status"], "rejected")
        self.assertFalse(self.submissions)

        invalid = self.action_body(extra="not allowed")
        response = await self.client.post(
            "/v1/actions", headers=self.headers, json=invalid
        )
        self.assertEqual(response.status, 400)

        response = await self.client.post(
            "/v1/actions",
            headers={**self.headers, "Content-Type": "text/plain"},
            data=json.dumps(self.action_body()),
        )
        self.assertEqual(response.status, 415)

        response = await self.client.post(
            "/v1/actions",
            headers={**self.headers, "Content-Type": "application/json"},
            data='{"payload":"' + ("x" * (transport.MAX_BODY_BYTES + 1)) + '"}',
        )
        self.assertEqual(response.status, 413)
        self.assertFalse(self.submissions)

    async def test_invalid_dispatcher_result_is_reported_as_failure(self):
        self.server._submit_action = lambda body: {
            "request_id": body["request_id"],
            "action": body["action"],
            "status": "pending",
        }
        body = self.action_body()
        response = await self.client.post(
            "/v1/actions", headers=self.headers, json=body
        )
        self.assertEqual(response.status, 503)
        payload = await response.json()
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(
            self.requests.get(body["request_id"])["status"], "failed"
        )

    async def test_standalone_client_submits_once_and_reports_terminal_result(self):
        client_module_path = BRIDGE / "client.py"
        with patch.dict(sys.modules, {"security": security}):
            client_module = load_module("stage8_client_test", client_module_path)

        def finish_action(body):
            self.submissions.append(body.copy())
            result = {
                "request_id": body["request_id"],
                "action": body["action"],
                "status": "succeeded",
                "document_id": body["document_id"],
                "generation": body["generation"],
            }
            self.requests.update(result)
            self.state.publish_action_result(result)
            return result

        self.server._submit_action = finish_action
        async with aiohttp.ClientSession(
            headers=client_module._headers("a" * 43)
        ) as session:
            with redirect_stdout(io.StringIO()):
                exit_code = await client_module._ratsnest(
                    session, str(self.client.make_url("/").origin())
                )
        self.assertEqual(exit_code, 0)
        self.assertEqual(len(self.submissions), 1)
        self.assertEqual(self.submissions[0]["action"], "ratsnest")

    async def test_websocket_sends_initial_snapshot_then_ordered_events(self):
        async with self.client.ws_connect(
            "/v1/events", headers=self.headers
        ) as websocket:
            initial = await websocket.receive_json()
            self.assertEqual(initial["type"], "snapshot")
            self.assertEqual(initial["seq"], 1)

            self.state.update_context(
                "transitioning", None, "transition-2", 5, "Document changed"
            )
            state_event = await asyncio.wait_for(websocket.receive_json(), timeout=1)
            self.assertEqual(state_event["type"], "state")
            self.assertEqual(state_event["seq"], 2)

            self.state.publish_action_result({
                "request_id": str(uuid.uuid4()),
                "action": "ratsnest",
                "status": "cancelled",
                "reason": "Context changed",
            })
            action_event = await asyncio.wait_for(websocket.receive_json(), timeout=1)
            self.assertEqual(action_event["type"], "action_result")
            self.assertEqual(action_event["seq"], 3)

    async def test_websocket_is_read_only(self):
        async with self.client.ws_connect(
            "/v1/events", headers=self.headers
        ) as websocket:
            await websocket.receive_json()
            await websocket.send_str("client message")
            message = await websocket.receive()
            self.assertEqual(message.type.name, "CLOSE")
            self.assertEqual(websocket.close_code, 1008)

    async def test_slow_websocket_client_is_removed_and_closed(self):
        class FakeWebSocket:
            def __init__(self):
                self.closed_with = None

            async def close(self, code, message):
                self.closed_with = (code, message)

        websocket = FakeWebSocket()
        queue = asyncio.Queue(maxsize=transport.MAX_CLIENT_QUEUE)
        self.server._clients[websocket] = queue
        for sequence in range(transport.MAX_CLIENT_QUEUE):
            self.server._enqueue_event({"seq": sequence})
        self.server._enqueue_event({"seq": transport.MAX_CLIENT_QUEUE})
        await asyncio.sleep(0)
        self.assertNotIn(websocket, self.server._clients)
        self.assertEqual(queue.qsize(), transport.MAX_CLIENT_QUEUE)
        self.assertEqual(websocket.closed_with[0], 1013)

    async def test_sequence_gap_closes_websocket_instead_of_emitting_stale_order(self):
        async with self.client.ws_connect(
            "/v1/events", headers=self.headers
        ) as websocket:
            initial = await websocket.receive_json()
            self.server._enqueue_event({"seq": initial["seq"] + 2, "type": "state"})
            message = await asyncio.wait_for(websocket.receive(), timeout=1)
            self.assertEqual(message.type.name, "CLOSE")
            self.assertEqual(websocket.close_code, 1013)

    async def test_transport_stop_during_startup_does_not_leave_server_thread(self):
        original_serve = self.server._serve

        async def delayed_serve():
            await asyncio.sleep(0.05)
            await original_serve()

        with patch.object(self.server, "_serve", side_effect=delayed_serve):
            with self.assertRaises(TimeoutError):
                self.server.start(timeout=0.005)
            self.server.stop(timeout=3)
        self.assertIsNone(self.server._thread)

    async def test_port_conflict_reports_failure_and_can_be_cleaned_up(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
            blocker.bind(("127.0.0.1", 0))
            blocker.listen()
            port = blocker.getsockname()[1]
            server = transport.TransportServer(
                "b" * 43,
                transport.BridgeState("session-2"),
                transport.ActionRequestStore(),
                lambda body: body,
                port=port,
            )
            with self.assertRaisesRegex(RuntimeError, "failed to start"):
                server.start()
            server.stop()
            self.assertIsNone(server._thread)


class SecurityTests(unittest.TestCase):
    def test_auth_token_is_random_persisted_and_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "FusionDeck" / "auth-token"
            first = security.load_or_create_auth_token(str(path))
            second = security.load_or_create_auth_token(str(path))
            self.assertEqual(first, second)
            self.assertGreaterEqual(len(first), 32)
            self.assertNotIn("\n", first)

    def test_invalid_existing_token_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "auth-token"
            path.write_text("short\n", encoding="ascii")
            with self.assertRaisesRegex(RuntimeError, "invalid"):
                security.load_or_create_auth_token(str(path))


class ActionStoreTests(unittest.TestCase):
    def test_completed_requests_remain_idempotent_until_store_is_full(self):
        store = transport.ActionRequestStore(max_results=1)
        request = {
            "request_id": str(uuid.uuid4()),
            "action": "ratsnest",
        }
        disposition, _ = store.reserve(request)
        self.assertEqual(disposition, "new")
        self.assertTrue(store.update({
            "request_id": request["request_id"],
            "action": "ratsnest",
            "status": "succeeded",
        }))
        disposition, _ = store.reserve(request)
        self.assertEqual(disposition, "existing")
        with self.assertRaisesRegex(OverflowError, "Too many"):
            store.reserve({
                "request_id": str(uuid.uuid4()),
                "action": "ratsnest",
            })


if __name__ == "__main__":
    unittest.main()
