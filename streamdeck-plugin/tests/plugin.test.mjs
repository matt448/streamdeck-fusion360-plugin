import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";
import { WebSocketServer } from "ws";

test("bundled SDK plugin rejects unavailable RATSNEST and persists a per-device AUTO toggle", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "fusion-deck-sdk-test-"));
  const host = new WebSocketServer({ host: "127.0.0.1", port: 0 });
  await once(host, "listening");
  const messages = [];
  host.on("connection", (socket) => {
    socket.on("message", (data) => {
      const message = JSON.parse(data.toString());
      messages.push(message);
      if (message.event === "getGlobalSettings") socket.send(JSON.stringify({
        event: "didReceiveGlobalSettings", id: message.id, payload: { settings: {} },
      }));
    });
  });
  const connected = once(host, "connection");
  const child = spawn(process.execPath, [
    "bin/plugin.cjs", "-port", String(host.address().port),
    "-pluginUUID", "mock-plugin-context", "-registerEvent", "registerPlugin",
    "-info", JSON.stringify({
      application: { version: "7.6.1", platform: "windows", language: "en", font: "Arial" },
      plugin: { uuid: "com.matt448.fusion-deck", version: "0.10.0.0" },
      devices: [{ id: "mk2-mock", type: 0, size: { columns: 5, rows: 3 }, name: "Mock MK.2" }],
    }),
  ], {
    cwd: fileURLToPath(new URL("../com.matt448.fusion-deck.sdPlugin", import.meta.url)),
    env: { ...process.env, LOCALAPPDATA: directory },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  child.stdout.on("data", (data) => { output += data.toString(); });
  child.stderr.on("data", (data) => { output += data.toString(); });
  let socket;
  t.after(async () => {
    const closed = child.exitCode === null ? once(child, "close") : Promise.resolve();
    child.kill();
    socket?.terminate();
    await closed;
    await new Promise((resolve) => host.close(resolve));
    await rm(directory, { recursive: true });
  });
  const wait = async (predicate) => {
    const deadline = Date.now() + 3000;
    while (!predicate()) {
      assert.equal(child.exitCode, null, `Plugin exited: ${output}`);
      if (Date.now() > deadline) assert.fail(`Plugin did not respond: ${output}`);
      await delay(10);
    }
  };
  await wait(() => host.clients.size === 1);
  [socket] = await connected;
  await wait(() => messages.some((message) => message.event === "registerPlugin"));
  const action = {
    action: "com.matt448.fusion-deck.ratsnest", context: "mock-key", device: "mk2-mock",
    payload: { controller: "Keypad", settings: {}, coordinates: { column: 0, row: 0 }, state: 0 },
  };
  socket.send(JSON.stringify({ ...action, event: "willAppear" }));
  await wait(() => messages.some((message) => message.event === "setTitle"));
  const title = messages.find((message) => message.event === "setTitle");
  assert.equal(title.payload.title, "FUSION\nOFFLINE");
  const image = messages.find((message) => message.event === "setImage");
  assert.match(image.payload.image, /^data:image\/svg\+xml;base64,/);
  socket.send(JSON.stringify({ ...action, event: "keyDown" }));
  await wait(() => messages.some((message) => message.event === "showAlert"));
  socket.send(JSON.stringify({ ...action, event: "willDisappear" }));
  const auto = {
    ...action, action: "com.matt448.fusion-deck.profiles", context: "mock-auto",
    payload: { ...action.payload, settings: { role: "generic" }, coordinates: { column: 4, row: 0 } },
  };
  socket.send(JSON.stringify({ ...auto, event: "willAppear" }));
  await wait(() => messages.some((message) => message.context === "mock-auto" && message.event === "setTitle"));
  assert.equal(messages.find((message) => message.context === "mock-auto" && message.event === "setTitle").payload.title, "");
  await wait(() => messages.some((message) => message.context === "mock-auto" && message.event === "setImage"));
  const autoImage = messages.find((message) => message.context === "mock-auto" && message.event === "setImage").payload.image;
  assert.match(autoImage, /^data:image\/svg\+xml;base64,/);
  const svg = Buffer.from(autoImage.split(",")[1], "base64").toString();
  assert.match(svg, /fill="#ff6f00"/);
  assert.match(svg, /fill="none" stroke="#000000" stroke-width="2"/);
  assert.match(svg, /<g fill="#ffffff">/);
  assert.match(svg, /font-size="16">FUSION 360<\/text>/);
  assert.match(svg, /font-size="26">DEFAULT<\/text>/);
  assert.match(svg, /font-size="15">AUTO OFF<\/text>/);
  assert.doesNotMatch(svg, /<path|<circle/);
  await wait(() => messages.some((message) => message.event === "getGlobalSettings"));
  socket.send(JSON.stringify({ ...auto, event: "keyDown" }));
  await wait(() => messages.some((message) => message.event === "setGlobalSettings"));
  assert.equal(messages.find((message) => message.event === "setGlobalSettings").payload.autoProfiles["mk2-mock"], true);
  socket.send(JSON.stringify({ ...auto, event: "willDisappear" }));
});
