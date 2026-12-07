import assert from "node:assert/strict";
import { test } from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { ProfileCoordinator, profileFor, profileNames } from "../src/profiles.ts";
import { StateRefreshError } from "../src/connection.ts";

function snapshot(kind = "pcb", seq = 1) {
  const types = {
    pcb: ["adsk::electron::Board", "BoardLayoutEnvironement", "ElectronPcbDocProductType"],
    schematic: ["adsk::electron::Schematic", "SchEditorEnvironement", "ElectronSchDocProductType"],
    mechanical_design: ["adsk::fusion::Design", "FusionSolidEnvironment", "DesignProductType"],
  };
  const [product, workspace, type] = types[kind];
  return {
    protocol_version: 1, type: "snapshot", seq, session_id: "session",
    transition_id: `transition-${seq}`, generation: seq, timestamp_utc: new Date().toISOString(),
    context_state: "settled",
    context: { classification: kind, document_id: `document-${seq}`, document_name: "fixture",
      active_product_type: product, workspace: { id: workspace, name: "localized workspace", product_type: type },
      identity_status: "unique", product_document_identity: { status: "unique", creation_id: `document-${seq}` }, errors: [] },
    capabilities: { ratsnest: { available: false, reason: "PCB capability unavailable" } },
  };
}
async function until(predicate) {
  const deadline = Date.now() + 3000;
  while (!predicate()) {
    if (Date.now() > deadline) assert.fail("Timed out");
    await delay(5);
  }
}
function fixture(t, options = {}) {
  const changes = new Set(), focusChanges = new Set();
  let refreshes = 0;
  const connection = {
    state: { snapshot: snapshot(), reason: "" },
    onChange: (listener) => { changes.add(listener); return () => changes.delete(listener); },
    refresh: async (signal) => {
      refreshes++;
      return options.refresh ? options.refresh(signal, refreshes) : connection.state.snapshot;
    },
  };
  const focus = {
    active: true,
    onChange: (listener) => { focusChanges.add(listener); return () => focusChanges.delete(listener); },
    check: async () => options.check ? options.check() : focus.active,
  };
  const switches = [], logs = [];
  const coordinator = new ProfileCoordinator(connection, focus, async (device, name) => {
    switches.push({ device, name });
    if (options.onSwitch) await options.onSwitch();
    if (options.switchFailure) throw new Error("missing profile");
    if (options.ack !== false && name) {
      const role = Object.keys(profileNames).find((key) => profileNames[key] === name);
      coordinator.appear(device, `${device}:${name}:${switches.length}`, role);
    }
  }, { info: (message) => logs.push(message), error: (message) => logs.push(message) },
  options.retryMs ?? 5, options.deadlineMs ?? 1000);
  t.after(() => coordinator.stop());
  return {
    coordinator, connection, switches, logs, get refreshes() { return refreshes; },
    change(state) { connection.state.snapshot = state; for (const fn of changes) fn(); },
    foreground(active) { focus.active = active; for (const fn of focusChanges) fn(); },
    activate(device = "mk2") { coordinator.appear(device, `${device}:generic:${Math.random()}`, "generic"); },
    enable(device = "mk2") { coordinator.setEnabled(device, true); this.activate(device); },
  };
}

test("profiles require verified identity and workspace, not RATSNEST capability or names", () => {
  assert.equal(profileFor(snapshot()), "pcb");
  assert.equal(profileFor(snapshot("schematic")), "schematic");
  assert.equal(profileFor(snapshot("mechanical_design")), "mechanical");
  const state = snapshot();
  assert.equal(profileFor({ ...state, context_state: "transitioning" }), "generic");
  assert.equal(profileFor({ ...state, context: { ...state.context, identity_status: "ambiguous" } }), "generic");
  assert.equal(profileFor({ ...state, context: { ...state.context, product_document_identity: { status: "unique", creation_id: "old" } } }), "generic");
  assert.equal(profileFor({ ...state, context: { ...state.context, workspace: { id: "unknown", product_type: "unknown" } } }), "generic");
  assert.equal(profileFor(null), "generic");
});

test("generic activation refreshes unchanged PCB once, then switches only after confirmation", async (t) => {
  const f = fixture(t);
  f.enable();
  await until(() => f.switches.length === 1);
  assert.equal(f.refreshes, 1);
  assert.equal(f.switches[0].name, profileNames.pcb);
  assert.deepEqual(f.coordinator.display("mk2"), { profile: "PCB", status: "AUTO ON" });
  assert.ok(f.logs.some((message) => message.includes("Profile confirmed")));
  await delay(25);
  assert.equal(f.switches.length, 1);
  assert.equal(f.refreshes, 1);
});

test("Fusion focus regain refreshes an already visible generic profile without document events", async (t) => {
  const f = fixture(t);
  f.foreground(false);
  f.enable();
  await until(() => f.refreshes === 1);
  await delay(10);
  assert.equal(f.switches.length, 0);
  f.foreground(true);
  await until(() => f.switches.length === 1);
  assert.equal(f.refreshes, 2);
  assert.equal(f.switches[0].name, profileNames.pcb);
});

test("startup on an existing context profile refreshes before routing to the current document", async (t) => {
  const f = fixture(t);
  f.connection.state.snapshot = snapshot("mechanical_design");
  f.coordinator.setEnabled("mk2", true);
  f.coordinator.appear("mk2", "existing-pcb", "pcb");
  await until(() => f.switches.length === 1);
  assert.equal(f.refreshes, 1);
  assert.equal(f.switches[0].name, profileNames.mechanical);
});

test("devices default off; enabling one device does not affect a second", async (t) => {
  const f = fixture(t);
  f.activate("other");
  f.enable("mk2");
  await until(() => f.switches.length === 1);
  assert.equal(f.coordinator.isEnabled("other"), false);
  assert.equal(f.switches[0].device, "mk2");
});

test("ordered stream transitions select fallback and fresh context without refresh loops", async (t) => {
  const f = fixture(t);
  f.enable();
  await until(() => f.switches.length === 1);
  f.change({ ...snapshot("pcb", 2), context_state: "transitioning" });
  await until(() => f.switches.length === 2);
  assert.equal(f.switches[1].name, profileNames.generic);
  assert.equal(f.coordinator.display("mk2").status, "FUSION WAIT");
  f.change(snapshot("schematic", 3));
  await until(() => f.switches.length === 3);
  assert.equal(f.switches[2].name, profileNames.schematic);
  assert.deepEqual(f.coordinator.display("mk2"), { profile: "SCHEMATIC", status: "AUTO ON" });
  assert.equal(f.refreshes, 1);
  f.change(snapshot("mechanical_design", 4));
  await until(() => f.switches.length === 4);
  assert.equal(f.switches[3].name, profileNames.mechanical);
  assert.deepEqual(f.coordinator.display("mk2"), { profile: "DESIGN", status: "AUTO ON" });
});

test("generic fallback displays DEFAULT for an unsupported settled context", async (t) => {
  const f = fixture(t);
  f.enable();
  await until(() => f.switches.length === 1);
  const unknown = snapshot("pcb", 2);
  unknown.context.workspace = { id: "unsupported", name: "unsupported", product_type: "unknown" };
  f.change(unknown);
  await until(() => f.switches.length === 2);
  assert.equal(f.switches[1].name, profileNames.generic);
  assert.deepEqual(f.coordinator.display("mk2"), { profile: "DEFAULT", status: "AUTO ON" });
});

test("read-only refresh retries transient failure but not permanent authentication failures", async (t) => {
  const good = fixture(t, { refresh: async (_signal, attempt) => {
    if (attempt === 1) throw new StateRefreshError("HTTP 503", true);
    return snapshot();
  } });
  good.enable();
  await until(() => good.switches.length === 1);
  assert.equal(good.refreshes, 2);
  const bad = fixture(t, { refresh: async () => { throw new StateRefreshError("HTTP 401", false); } });
  bad.enable();
  await until(() => bad.coordinator.display("mk2").status === "AUTO ERROR");
  assert.equal(bad.refreshes, 1);
  assert.equal(bad.switches.length, 0);
});

test("refresh retries stop at three attempts and retain generic fallback", async (t) => {
  const f = fixture(t, { refresh: async () => { throw new StateRefreshError("network failure", true); } });
  f.enable();
  await until(() => f.coordinator.display("mk2").status === "AUTO ERROR");
  assert.equal(f.refreshes, 3);
  assert.equal(f.switches.length, 0);
});

test("refresh deadline bounds a slow request", async (t) => {
  const f = fixture(t, { deadlineMs: 35, refresh: (signal) => new Promise((_resolve, reject) => {
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  }) });
  f.enable();
  await until(() => f.coordinator.display("mk2").status === "AUTO ERROR");
  assert.equal(f.refreshes, 1);
  assert.equal(f.switches.length, 0);
});

test("a delayed refresh cannot overwrite newer stream context", async (t) => {
  let resolve;
  const f = fixture(t, { refresh: () => new Promise((done) => { resolve = done; }) });
  f.enable();
  await until(() => f.refreshes === 1);
  f.change(snapshot("schematic", 2));
  await until(() => f.switches.length === 1);
  resolve(snapshot());
  await delay(20);
  assert.deepEqual(f.switches.map((value) => value.name), [profileNames.schematic]);
});

test("Fusion restart supersedes refresh and routes only the new session snapshot", async (t) => {
  let resolve;
  const f = fixture(t, { refresh: () => new Promise((done) => { resolve = done; }) });
  f.enable();
  await until(() => f.refreshes === 1);
  f.change(null);
  f.change({ ...snapshot("mechanical_design"), session_id: "new-session" });
  await until(() => f.switches.length === 1);
  resolve(snapshot());
  await delay(20);
  assert.equal(f.switches[0].name, profileNames.mechanical);
  assert.equal(f.switches.length, 1);
});

test("leaving Fusion during refresh cancels switching, even if the HTTP response arrives", async (t) => {
  let resolve;
  const f = fixture(t, { refresh: () => new Promise((done) => { resolve = done; }) });
  f.enable();
  await until(() => f.refreshes === 1);
  f.foreground(false);
  resolve(snapshot());
  await delay(20);
  assert.equal(f.switches.length, 0);
});

test("last-moment native foreground check prevents a context profile switch", async (t) => {
  const f = fixture(t, { check: async () => false });
  f.enable();
  await until(() => f.refreshes === 1);
  await delay(20);
  assert.equal(f.switches.length, 0);
});

test("focus loss releases taken profile control and disconnect selects fallback", async (t) => {
  const f = fixture(t);
  f.enable();
  await until(() => f.switches.length === 1);
  f.change(null);
  await until(() => f.switches.length === 2);
  assert.equal(f.switches[1].name, profileNames.generic);
  assert.equal(f.coordinator.display("mk2").status, "FUSION OFFLINE");
  f.foreground(false);
  await until(() => f.switches.length === 3);
  assert.equal(f.switches[2].name, undefined);
});

test("unconfirmed profile focus loss cannot create an installation-prompt retry loop", async (t) => {
  const f = fixture(t, { ack: false });
  f.enable();
  await until(() => f.switches.length === 1);
  f.foreground(false);
  f.foreground(true);
  f.activate();
  f.change(snapshot("pcb", 2));
  await delay(25);
  assert.equal(f.coordinator.display("mk2").status, "AUTO ERROR");
  assert.deepEqual(f.switches.map((value) => value.name), [profileNames.pcb, undefined]);
});

test("manual profile override pauses switching until generic profile activation", async (t) => {
  const f = fixture(t);
  f.enable();
  await until(() => f.switches.length === 1);
  f.coordinator.appear("mk2", "manual", "mechanical");
  f.change(snapshot("schematic", 2));
  await delay(20);
  assert.equal(f.coordinator.display("mk2").status, "AUTO PAUSED");
  assert.equal(f.switches.length, 1);
  f.foreground(false);
  assert.equal(f.switches.length, 1);
  f.foreground(true);
  f.activate();
  await until(() => f.switches.length === 2);
  assert.equal(f.switches[1].name, profileNames.schematic);
});

test("a fresh stream snapshot recovers a failed read-only refresh without retrying it", async (t) => {
  const f = fixture(t, { refresh: async () => { throw new StateRefreshError("HTTP 503", true); } });
  f.enable();
  await until(() => f.coordinator.display("mk2").status === "AUTO ERROR");
  f.change(snapshot("schematic", 2));
  await until(() => f.switches.length === 1);
  assert.equal(f.refreshes, 3);
  assert.equal(f.switches[0].name, profileNames.schematic);
});

test("missing profile acknowledgement is an explicit error, not assumed success", async (t) => {
  const f = fixture(t, { ack: false });
  f.enable();
  await until(() => f.coordinator.display("mk2").status === "AUTO ERROR");
  assert.equal(f.switches.length, 1);
  assert.ok(f.logs.some((message) => message.includes("did not become visible")));
});

test("manual override while awaiting profile acknowledgement cancels its error timer", async (t) => {
  const f = fixture(t, { ack: false });
  f.enable();
  await until(() => f.switches.length === 1);
  f.coordinator.appear("mk2", "manual-mechanical", "mechanical");
  f.change(snapshot("schematic", 2));
  await delay(2050);
  assert.equal(f.coordinator.display("mk2").status, "AUTO PAUSED");
  assert.equal(f.switches.length, 1);
  assert.equal(f.logs.some((message) => message.includes("did not become visible")), false);
});

test("device disconnect and stop supersede outstanding refresh work", async (t) => {
  let resolve;
  const f = fixture(t, { refresh: () => new Promise((done) => { resolve = done; }) });
  f.enable();
  await until(() => f.refreshes === 1);
  f.coordinator.disconnect("mk2");
  resolve(snapshot());
  await delay(20);
  assert.equal(f.switches.length, 0);
  f.enable();
  await until(() => f.refreshes === 2);
  f.coordinator.stop();
  resolve(snapshot());
  await delay(20);
  assert.equal(f.switches.length, 0);
});

test("disconnect while an SDK send is pending cannot issue a second stale switch", async (t) => {
  let resolve;
  const f = fixture(t, { ack: false, onSwitch: () => new Promise((done) => { resolve = done; }) });
  f.enable();
  await until(() => f.switches.length === 1);
  f.coordinator.disconnect("mk2");
  resolve();
  await delay(25);
  assert.equal(f.switches.length, 1);
});
