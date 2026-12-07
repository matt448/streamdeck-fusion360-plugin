import assert from "node:assert/strict";
import { createServer } from "node:http";
import { mkdtemp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";
import { WebSocketServer } from "ws";
import { FusionConnection, StateRefreshError } from "../src/connection.ts";
import { RatsnestController } from "../src/controller.ts";
import { StateStore, isReady } from "../src/protocol.ts";

function snapshot(overrides = {}) {
  return {
    protocol_version: 1, type: "snapshot", seq: 1, session_id: "session-one",
    timestamp_utc: new Date().toISOString(), transition_id: "transition-one", generation: 1,
    context_state: "settled",
    context: {
      document_id: "pcb-one", document_name: "test-pcb", classification: "pcb",
      active_product_type: "adsk::electron::Board",
      workspace: { id: "BoardLayoutEnvironement", name: "PCB", product_type: "ElectronPcbDocProductType" },
      identity_status: "unique",
      product_document_identity: { status: "unique", creation_id: "pcb-one" },
      errors: [],
    },
    capabilities: { ratsnest: { available: true, reason: null } },
    ...overrides,
  };
}

async function until(predicate, message = "condition", timeout = 2000) {
  const deadline = Date.now() + timeout;
  while (!predicate()) {
    if (Date.now() > deadline) assert.fail(`Timed out waiting for ${message}`);
    await delay(5);
  }
}

async function fixture(t, options = {}) {
  const token = "t".repeat(43);
  const directory = await mkdtemp(join(tmpdir(), "fusion-deck-stage9-"));
  const tokenPath = join(directory, "auth-token");
  await writeFile(tokenPath, token);
  let state = snapshot();
  const posts = [];
  const requests = new Map();
  const sockets = new Set();
  const log = [];
  const server = createServer(async (request, response) => {
    assert.equal(request.headers.authorization, `Bearer ${token}`);
    assert.equal(request.headers["x-fusiondeck-protocol-version"], "1");
    const reply = (status, body) => {
      response.writeHead(status, { "Content-Type": "application/json" });
      response.end(JSON.stringify(body));
    };
    if (request.url === "/v1/state") {
      if (options.onState) return options.onState(reply, state);
      return reply(200, state);
    }
    if (request.method === "POST" && request.url === "/v1/actions") {
      let text = "";
      for await (const chunk of request) text += chunk;
      const body = JSON.parse(text);
      posts.push(body);
      assert.deepEqual(Object.keys(body).sort(), [
        "protocol_version", "request_id", "action", "session_id",
        "transition_id", "document_id", "generation",
      ].sort());
      assert.equal(body.action, "ratsnest");
      const result = {
        request_id: body.request_id, action: "ratsnest", status: options.resultStatus ?? "succeeded",
        execution: { success: true },
      };
      requests.set(body.request_id, result);
      if (options.dropSubmission) return request.socket.destroy();
      if (options.holdSubmission) return;
      return reply(result.status === "rejected" ? 409 : 200, {
        request_id: body.request_id, status: result.status, result,
      });
    }
    const result = requests.get(request.url.split("/").at(-1));
    if (options.hideResult) return reply(404, { error: { code: "not_found" } });
    reply(result ? 200 : 404, result ? {
      request_id: result.request_id, status: result.status, result,
    } : { error: { code: "not_found" } });
  });
  const websocketServer = new WebSocketServer({ noServer: true, autoPong: options.autoPong ?? true });
  server.on("upgrade", (request, socket, head) => {
    assert.equal(request.headers.authorization, `Bearer ${token}`);
    assert.equal(request.headers["x-fusiondeck-protocol-version"], "1");
    assert.equal(request.url, "/v1/events");
    websocketServer.handleUpgrade(request, socket, head, (websocket) => {
      sockets.add(websocket);
      websocket.on("close", () => sockets.delete(websocket));
      websocket.send(JSON.stringify({ ...state, type: "snapshot" }));
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  const logger = { info: (message) => log.push(message), error: (message) => log.push(message) };
  const connection = new FusionConnection(tokenPath, logger, port, options.timeoutMs ?? 500, 20);
  const controller = new RatsnestController(connection, logger);
  t.after(async () => {
    controller.dispose();
    connection.stop();
    for (const socket of sockets) socket.terminate();
    websocketServer.close();
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
    await rm(directory, { recursive: true });
  });
  connection.start();
  await until(() => connection.state.snapshot !== null, "initial snapshot");
  return {
    connection, controller, posts, requests, log, sockets,
    update(overrides) {
      state = { ...state, ...overrides };
      for (const socket of sockets) socket.send(JSON.stringify({ ...state, type: "state" }));
    },
    send(event) {
      for (const socket of sockets) socket.send(JSON.stringify(event));
    },
    setState(next) { state = next; },
  };
}

test("initial full state, conservative readiness, duplicate suppression and sequence gaps", () => {
  const store = new StateStore();
  assert.throws(() => store.accept({ ...snapshot(), type: "state" }), /full snapshot/);
  store.accept(snapshot());
  assert.equal(isReady(store.snapshot), true);
  assert.equal(store.accept({ ...snapshot(), type: "state" }), null);
  assert.throws(() => store.accept({ ...snapshot(), type: "state", seq: 3 }), /sequence gap/);
  assert.throws(() => store.accept({ ...snapshot(), type: "state", seq: 2, session_id: "other" }), /session changed/);
  assert.throws(() => store.accept(snapshot({ protocol_version: 2 })), /incompatible/);
  assert.equal(isReady(snapshot({ context: { ...snapshot().context, document_name: "another-pcb" } })), true);
  assert.equal(isReady(snapshot({ context: { ...snapshot().context, product_document_identity: {} } })), false);
});

test("read-only profile refresh uses authentication and validates response schema", async (t) => {
  const f = await fixture(t);
  const state = await f.connection.refresh(AbortSignal.timeout(500));
  assert.equal(state.context.classification, "pcb");
  assert.equal(f.posts.length, 0);
  f.setState(snapshot({ protocol_version: 2 }));
  await assert.rejects(f.connection.refresh(AbortSignal.timeout(500)), (error) =>
    error instanceof StateRefreshError && !error.transient);
});

test("profile refresh classifies HTTP retryable failures without submitting actions", async (t) => {
  let status = 503;
  const f = await fixture(t, { onState: (reply) => reply(status, {}) });
  await assert.rejects(f.connection.refresh(AbortSignal.timeout(500)), (error) =>
    error instanceof StateRefreshError && error.transient);
  status = 401;
  await assert.rejects(f.connection.refresh(AbortSignal.timeout(500)), (error) =>
    error instanceof StateRefreshError && !error.transient);
  assert.equal(f.posts.length, 0);
});

test("ready button submits exactly one guarded action and reports success", async (t) => {
  const f = await fixture(t);
  assert.equal(f.controller.view().kind, "ready");
  await f.controller.press();
  assert.equal(f.posts.length, 1);
  assert.equal(f.posts[0].session_id, "session-one");
  assert.equal(f.posts[0].document_id, "pcb-one");
  assert.equal(f.controller.view().kind, "success");
});

test("ready button submits for another verified PCB name", async (t) => {
  const f = await fixture(t);
  f.update({ seq: 2, context: { ...snapshot().context, document_name: "another-pcb" } });
  await until(() => f.connection.state.snapshot?.seq === 2);
  assert.equal(f.controller.view().kind, "ready");
  await f.controller.press();
  assert.equal(f.posts.length, 1);
  assert.equal(f.posts[0].document_id, "pcb-one");
});

test("transitioning and unsupported contexts reject presses without a POST", async (t) => {
  const f = await fixture(t);
  f.update({ seq: 2, context_state: "transitioning", generation: 2 });
  await until(() => f.controller.view().kind === "transitioning");
  assert.equal(await f.controller.press(), false);
  f.update({ seq: 3, context_state: "settled", capabilities: { ratsnest: { available: false, reason: "Not PCB" } } });
  await until(() => f.controller.view().kind === "unavailable");
  assert.equal(await f.controller.press(), false);
  assert.equal(f.posts.length, 0);
});

test("fresh REST context differing from the stream prevents dispatch", async (t) => {
  const f = await fixture(t, {
    onState: (reply, state) => reply(200, { ...state, generation: state.generation + 1 }),
  });
  await f.controller.press();
  assert.equal(f.posts.length, 0);
  assert.equal(f.controller.view().kind, "error");
});

test("rapid presses are rejected while busy; timeout blocks retries", async (t) => {
  const f = await fixture(t, { holdSubmission: true, hideResult: true, timeoutMs: 100 });
  const first = f.controller.press();
  assert.equal(f.controller.view().kind, "busy");
  assert.equal(await f.controller.press(), false);
  await first;
  assert.equal(f.controller.view().kind, "unknown");
  assert.equal(await f.controller.press(), false);
  assert.equal(f.posts.length, 1);
});

test("lost POST response recovers only the existing result, never repeats POST", async (t) => {
  const f = await fixture(t, { dropSubmission: true });
  await f.controller.press();
  await until(() => f.controller.view().kind === "success");
  assert.equal(f.posts.length, 1);
  assert.ok(f.log.some((message) => message.includes("no retry")));
});

test("explicit Fusion rejection reports error rather than success", async (t) => {
  const f = await fixture(t, { resultStatus: "rejected" });
  await f.controller.press();
  assert.equal(f.controller.view().kind, "error");
  assert.equal(f.posts.length, 1);
});

test("sequence gap disconnects and reconnects with a full snapshot from a new session", async (t) => {
  const f = await fixture(t);
  f.setState(snapshot({ session_id: "session-two" }));
  f.send({ ...snapshot(), type: "state", seq: 5 });
  await until(() => f.connection.state.snapshot?.session_id === "session-two", "reconnected session");
  assert.ok(f.log.some((message) => message.includes("sequence gap")));
  assert.equal(f.controller.view().kind, "ready");
});

test("incompatible protocol clears ready state; stop rejects subsequent presses", async (t) => {
  const f = await fixture(t);
  f.setState(snapshot({ protocol_version: 2 }));
  f.send(snapshot({ protocol_version: 2 }));
  await until(() => f.controller.view().kind === "disconnected");
  assert.equal(await f.controller.press(), false);
  f.connection.stop();
  assert.equal(f.connection.state.snapshot, null);
  assert.equal(f.posts.length, 0);
});

test("ordered action-result events resolve unknown outcomes without re-execution", async (t) => {
  const f = await fixture(t, { dropSubmission: true, hideResult: true });
  await f.controller.press();
  assert.equal(f.controller.view().kind, "unknown");
  const result = f.requests.get(f.posts[0].request_id);
  f.send({
    protocol_version: 1, type: "action_result", seq: 2, session_id: "session-one",
    transition_id: "transition-one", timestamp_utc: new Date().toISOString(), action_result: result,
  });
  await until(() => f.controller.view().kind === "success");
  assert.equal(f.posts.length, 1);
});

test("heartbeat timeout removes a silent connection's ready state", async (t) => {
  const f = await fixture(t, { autoPong: false, timeoutMs: 100 });
  const feedback = [];
  const unsubscribe = f.controller.subscribe((view) => feedback.push(view.kind));
  t.after(unsubscribe);
  await until(() => feedback.includes("disconnected"), "heartbeat disconnect");
  assert.ok(f.log.some((message) => message.includes("heartbeat timed out")));
  assert.equal(f.posts.length, 0);
});

test("same-document settle preserves success feedback; another document clears it", async (t) => {
  const f = await fixture(t);
  await f.controller.press();
  f.update({ seq: 2, generation: 2, transition_id: "after-command" });
  await until(() => f.connection.state.snapshot?.generation === 2);
  assert.equal(f.controller.view().kind, "success");
  f.update({
    seq: 3, generation: 3, transition_id: "other-document",
    context: { ...snapshot().context, document_id: "pcb-two", product_document_identity: { status: "unique", creation_id: "pcb-two" } },
  });
  await until(() => f.connection.state.snapshot?.generation === 3);
  assert.equal(f.controller.view().kind, "ready");
});
