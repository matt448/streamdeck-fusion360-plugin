import argparse
import asyncio
import json
import sys
import time
import uuid

import aiohttp

import security


PROTOCOL_VERSION = 1
PROTOCOL_HEADER = "X-FusionDeck-Protocol-Version"
TERMINAL_STATUSES = {
    "succeeded", "failed", "rejected", "cancelled", "timed_out",
}


def _headers(token):
    return {
        "Authorization": "Bearer " + token,
        PROTOCOL_HEADER: str(PROTOCOL_VERSION),
    }


def _print_json(value):
    print(json.dumps(value, indent=2, sort_keys=True))


def _read_token(path):
    with open(path, "r", encoding="ascii") as token_file:
        token = token_file.read().strip()
    if len(token) < 32 or not token.isascii():
        raise ValueError("The Stage 8 authentication token file is invalid")
    return token


async def _get_state(session, base_url):
    async with session.get(base_url + "/v1/state") as response:
        return response.status, await response.json()


async def _state(session, base_url):
    status, payload = await _get_state(session, base_url)
    _print_json(payload)
    return 0 if 200 <= status < 300 else 2


async def _watch(session, base_url):
    websocket_url = base_url.replace("http://", "ws://", 1) + "/v1/events"
    async with session.ws_connect(
        websocket_url,
        headers=session.headers,
        heartbeat=20,
        max_msg_size=1024 * 1024,
    ) as websocket:
        async for message in websocket:
            if message.type == aiohttp.WSMsgType.TEXT:
                _print_json(json.loads(message.data))
            elif message.type in (
                aiohttp.WSMsgType.CLOSE,
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.ERROR,
            ):
                if message.type == aiohttp.WSMsgType.ERROR:
                    raise RuntimeError("WebSocket event stream failed")
                return 0
    return 0


async def _ratsnest(session, base_url):
    status, snapshot = await _get_state(session, base_url)
    if not 200 <= status < 300:
        _print_json(snapshot)
        return 2
    if not snapshot.get("capabilities", {}).get("ratsnest", {}).get("available"):
        _print_json({
            "status": "not_submitted",
            "reason": snapshot.get("capabilities", {}).get(
                "ratsnest", {}
            ).get("reason"),
            "snapshot": snapshot,
        })
        return 2
    context = snapshot.get("context") or {}
    request_id = str(uuid.uuid4())
    payload = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "action": "ratsnest",
        "session_id": snapshot["session_id"],
        "transition_id": snapshot["transition_id"],
        "document_id": context["document_id"],
        "generation": snapshot["generation"],
    }
    try:
        async with session.post(base_url + "/v1/actions", json=payload) as response:
            result = await response.json()
            _print_json(result)
            if not 200 <= response.status < 300:
                return 2
    except (aiohttp.ClientError, asyncio.TimeoutError):
        sys.stderr.write(
            "The submission outcome is unknown; the request was not retried. "
            "Check Fusion state and the action log before submitting again.\n"
        )
        raise

    deadline = time.monotonic() + 10.0
    while result.get("status") not in TERMINAL_STATUSES:
        if time.monotonic() >= deadline:
            sys.stderr.write(
                "The action is still pending. Do not resubmit automatically; "
                "query its request_id or watch the event stream.\n"
            )
            return 3
        await asyncio.sleep(0.25)
        try:
            async with session.get(
                base_url + "/v1/actions/" + request_id
            ) as response:
                if response.status == 404:
                    sys.stderr.write(
                        "The action result is no longer retained; do not assume "
                        "that the action failed or succeeded.\n"
                    )
                    return 3
                stored = await response.json()
                if not 200 <= response.status < 300:
                    _print_json(stored)
                    return 2
                result = {
                    "request_id": request_id,
                    "status": stored["status"],
                    "result": stored["result"],
                }
        except (aiohttp.ClientError, asyncio.TimeoutError):
            sys.stderr.write(
                "Lost the connection while checking the accepted action. "
                "Its outcome is unknown; the action was not resubmitted.\n"
            )
            raise
    _print_json(result)
    return 0 if result["status"] == "succeeded" else 1


async def _run(args):
    token = _read_token(args.token_file)
    base_url = "http://127.0.0.1:{}".format(args.port)
    timeout = aiohttp.ClientTimeout(
        total=None if args.command == "watch" else args.timeout,
        sock_connect=args.timeout,
    )
    async with aiohttp.ClientSession(
        headers=_headers(token), timeout=timeout
    ) as session:
        if args.command == "state":
            return await _state(session, base_url)
        if args.command == "watch":
            return await _watch(session, base_url)
        return await _ratsnest(session, base_url)


def main():
    parser = argparse.ArgumentParser(
        description="Standalone client for the local Fusion Deck Stage 8 bridge"
    )
    parser.add_argument("--port", type=int, default=47653)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--token-file", default=security.auth_token_path())
    parser.add_argument("command", choices=("state", "watch", "ratsnest"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    try:
        return asyncio.run(_run(args))
    except (OSError, ValueError, aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as error:
        sys.stderr.write("Stage 8 client failed: {}\n".format(error))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
