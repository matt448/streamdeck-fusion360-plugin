import assert from "node:assert/strict";
import { once } from "node:events";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { WindowsForeground } from "../src/foreground.ts";

test("native foreground helper responds to checks and exits when its parent closes stdin", { timeout: 5000 }, async (t) => {
  const child = spawn(fileURLToPath(new URL("../com.matt448.fusion-deck.sdPlugin/bin/foreground.exe", import.meta.url)),
    [], { windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
  t.after(() => { if (child.exitCode === null) child.kill(); });
  const lines = createInterface({ input: child.stdout });
  const first = once(lines, "line");
  const [initial] = await first;
  assert.match(initial, /^focus\t[01]$/);
  const reply = new Promise((resolve) => lines.on("line", (line) => {
    if (line.startsWith("check\t1\t")) resolve(line);
  }));
  child.stdin.write("check\t1\n");
  assert.match(await reply, /^check\t1\t[01]$/);
  const closed = once(child, "close");
  child.stdin.end();
  const [code] = await closed;
  assert.equal(code, 0);
});

test("TypeScript foreground adapter checks the native helper and fails closed after stop", { timeout: 5000 }, async (t) => {
  const errors = [];
  const monitor = new WindowsForeground({ info() {}, error: (message) => errors.push(message) });
  t.after(() => monitor.stop());
  monitor.start(fileURLToPath(new URL("../com.matt448.fusion-deck.sdPlugin/bin/foreground.exe", import.meta.url)));
  assert.equal(typeof await monitor.check(), "boolean");
  assert.equal(errors.length, 0);
  monitor.stop();
  assert.equal(monitor.active, false);
  await assert.rejects(monitor.check(), /unavailable/);
});
