import { setTimeout as delay } from "node:timers/promises";
import { StateRefreshError, type FusionConnection, type Log } from "./connection.ts";
import { sameContext, type Snapshot } from "./protocol.ts";

export const profileNames = {
  generic: "profiles/Fusion",
  pcb: "profiles/Fusion-PCB",
  schematic: "profiles/Fusion-Schematic",
  mechanical: "profiles/Fusion-Mechanical",
} as const;
export type ProfileRole = keyof typeof profileNames;
export function isProfileRole(value: unknown): value is ProfileRole {
  return typeof value === "string" && Object.hasOwn(profileNames, value);
}

export function profileFor(snapshot: Snapshot | null): ProfileRole {
  const context = snapshot?.context;
  if (!context || snapshot?.context_state !== "settled" || context.errors.length ||
    !context.document_id || context.identity_status !== "unique" ||
    context.product_document_identity.status !== "unique" ||
    context.product_document_identity.creation_id !== context.document_id) return "generic";
  const workspace = context.workspace;
  if (context.classification === "pcb" && context.active_product_type === "adsk::electron::Board" &&
    workspace?.id === "BoardLayoutEnvironement" && workspace.product_type === "ElectronPcbDocProductType") return "pcb";
  if (context.classification === "schematic" && context.active_product_type === "adsk::electron::Schematic" &&
    workspace?.id === "SchEditorEnvironement" && workspace.product_type === "ElectronSchDocProductType") return "schematic";
  if (context.classification === "mechanical_design" && context.active_product_type === "adsk::fusion::Design" &&
    workspace?.id === "FusionSolidEnvironment" && workspace.product_type === "DesignProductType") return "mechanical";
  return "generic";
}

export interface Foreground {
  readonly active: boolean;
  onChange(listener: () => void): () => void;
  check(): Promise<boolean>;
}
type Connection = Pick<FusionConnection, "state" | "onChange" | "refresh">;
interface DeviceState {
  enabled: boolean;
  visible: ProfileRole | null;
  anchor: string | null;
  paused: boolean;
  primed: boolean;
  epoch: number;
  refresh: AbortController | null;
  switching: ProfileRole | null;
  switchTimer: NodeJS.Timeout | undefined;
  disappearTimer: NodeJS.Timeout | undefined;
  checking: boolean;
  taken: boolean;
  error: { kind: "refresh" | "switch"; message: string } | null;
  seen: boolean;
}

export class ProfileCoordinator {
  private readonly connection: Connection;
  private readonly focus: Foreground;
  private readonly switchProfile: (device: string, profile?: string) => Promise<void>;
  private readonly log: Log;
  private readonly devices = new Map<string, DeviceState>();
  private readonly listeners = new Set<() => void>();
  private readonly unsubscribe: (() => void)[];
  private stopped = false;
  private readonly retryMs: number;
  private readonly deadlineMs: number;

  constructor(connection: Connection, focus: Foreground,
    switchProfile: (device: string, profile?: string) => Promise<void>, log: Log,
    retryMs = 250, deadlineMs = 3000) {
    this.connection = connection;
    this.focus = focus;
    this.switchProfile = switchProfile;
    this.log = log;
    this.retryMs = retryMs;
    this.deadlineMs = deadlineMs;
    this.unsubscribe = [
      connection.onChange(() => {
        for (const [id, device] of this.devices) {
          this.cancelRefresh(device);
          if (device.error?.kind === "refresh") device.error = null;
          device.primed = true;
          void this.reconcile(id, device);
        }
      }),
      focus.onChange(() => {
        for (const [id, device] of this.devices) {
          this.cancelRefresh(device);
          if (!focus.active) {
            if (device.switching) {
              device.paused = true;
              device.error = { kind: "switch", message: `Fusion lost focus before profile ${device.switching} was confirmed on ${id}; check installed profiles and turn AUTO off/on to retry` };
              this.log.error(device.error.message);
            }
            if (device.taken && device.visible) void this.release(id, device);
          } else if (device.visible && device.enabled && !device.paused) {
            void this.refresh(id, device);
          } else void this.reconcile(id, device);
        }
        this.emit();
      }),
    ];
  }

  private device(id: string): DeviceState {
    let device = this.devices.get(id);
    if (!device) {
      device = { enabled: false, visible: null, anchor: null, paused: false, primed: false,
        epoch: 0, refresh: null, switching: null, switchTimer: undefined,
        disappearTimer: undefined, checking: false, taken: false, error: null, seen: false };
      this.devices.set(id, device);
    }
    return device;
  }

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  display(id: string): { profile: string; status: string } {
    const device = this.device(id);
    const labels = { generic: "DEFAULT", pcb: "PCB", schematic: "SCHEMATIC", mechanical: "DESIGN" };
    const profile = labels[device.visible ?? "generic"];
    if (device.error) return { profile, status: "AUTO ERROR" };
    if (!device.enabled) return { profile, status: "AUTO OFF" };
    if (device.paused) return { profile, status: "AUTO PAUSED" };
    if (!this.focus.active) return { profile, status: "AUTO NO FOCUS" };
    if (device.refresh || device.switching) return { profile, status: "AUTO WAIT" };
    const snapshot = this.connection.state.snapshot;
    if (!snapshot) return { profile, status: "FUSION OFFLINE" };
    if (snapshot.context_state === "transitioning") return { profile, status: "FUSION WAIT" };
    return { profile, status: "AUTO ON" };
  }

  setEnabled(id: string, enabled: boolean): void {
    const device = this.device(id);
    device.enabled = enabled;
    device.paused = false;
    device.error = null;
    this.cancelRefresh(device);
    if (enabled && device.visible) void this.refresh(id, device);
    else if (!enabled && device.taken) void this.release(id, device);
    this.emit();
  }

  isEnabled(id: string): boolean { return this.device(id).enabled; }

  appear(id: string, anchor: string, role: ProfileRole): void {
    const device = this.device(id);
    if (device.anchor === anchor && device.visible === role) return;
    const initial = !device.seen;
    device.seen = true;
    clearTimeout(device.disappearTimer);
    device.anchor = anchor;
    device.visible = role;
    if (device.switching === role) {
      clearTimeout(device.switchTimer);
      device.switching = null;
      this.log.info(`Profile confirmed on ${id}: ${role}`);
      void this.reconcile(id, device);
    } else {
      this.cancelRefresh(device);
      clearTimeout(device.switchTimer);
      device.switching = null;
      device.paused = role !== "generic" && !initial;
      device.taken = false;
      if (device.error?.kind !== "switch") device.error = null;
      if (!device.paused) void this.refresh(id, device);
    }
    this.emit();
  }

  disappear(id: string, anchor: string): void {
    const device = this.device(id);
    if (device.anchor !== anchor) return;
    device.anchor = null;
    device.visible = null;
    this.cancelRefresh(device);
    clearTimeout(device.disappearTimer);
    device.disappearTimer = setTimeout(() => {
      if (!device.visible && !device.switching) {
        device.paused = true;
        device.taken = false;
        this.log.info(`Automatic profiles paused on ${id}: user profile or page override`);
        this.emit();
      }
    }, 250);
  }

  disconnect(id: string): void {
    const device = this.devices.get(id);
    if (!device) return;
    this.cancelRefresh(device);
    device.switching = null;
    clearTimeout(device.switchTimer);
    clearTimeout(device.disappearTimer);
    this.devices.delete(id);
  }

  private cancelRefresh(device: DeviceState): void {
    device.epoch++;
    device.refresh?.abort();
    device.refresh = null;
  }

  private async refresh(id: string, device: DeviceState): Promise<void> {
    this.cancelRefresh(device);
    device.primed = false;
    if (device.error?.kind !== "switch") device.error = null;
    const controller = new AbortController();
    device.refresh = controller;
    const epoch = device.epoch;
    const deadline = AbortSignal.timeout(this.deadlineMs);
    const signal = AbortSignal.any([controller.signal, deadline]);
    this.emit();
    try {
      for (let attempt = 1; attempt <= 3; attempt++) {
        try {
          this.log.info(`Profile state refresh on ${id}: attempt ${attempt}/3`);
          const fresh = await this.connection.refresh(signal);
          if (device.epoch !== epoch || this.stopped) return;
          const stream = this.connection.state.snapshot;
          if (!stream || stream.session_id !== fresh.session_id ||
            (!sameContext(stream, fresh) && fresh.seq >= stream.seq)) {
            throw new StateRefreshError("Refresh disagrees with the current event stream; keeping fallback", false);
          }
          device.primed = true;
          return;
        } catch (error) {
          if (controller.signal.aborted || this.stopped) return;
          if (!(error instanceof StateRefreshError) || !error.transient || attempt === 3 || deadline.aborted) throw error;
          await delay(this.retryMs, undefined, { signal });
        }
      }
    } catch (error) {
      if (!controller.signal.aborted && !this.stopped) {
        const message = `State refresh failed: ${error instanceof Error ? error.message : "unknown error"}`;
        if (device.error?.kind !== "switch") device.error = { kind: "refresh", message };
        this.log.error(message);
      }
    } finally {
      if (device.epoch === epoch && !this.stopped) {
        device.refresh = null;
        this.emit();
        void this.reconcile(id, device);
      }
    }
  }

  private async reconcile(id: string, device: DeviceState): Promise<void> {
    this.emit();
    if (this.stopped || this.devices.get(id) !== device || !device.enabled || device.paused || !device.visible ||
      device.switching || device.checking || !this.focus.active || device.error) return;
    const target = device.primed && !device.refresh ? profileFor(this.connection.state.snapshot) : "generic";
    if (target === device.visible) return;
    const epoch = device.epoch;
    device.checking = true;
    try {
      if (!await this.focus.check() || this.stopped || device.epoch !== epoch ||
        !device.enabled || device.paused || !device.visible) return;
      device.switching = target;
      device.taken = true;
      this.emit();
      this.log.info(`Requesting profile on ${id}: ${target}`);
      await this.switchProfile(id, profileNames[target]);
      if (!this.stopped && this.devices.get(id) === device && device.switching === target) {
        device.switchTimer = setTimeout(() => {
          device.switching = null;
          device.error = { kind: "switch", message: `Profile ${target} did not become visible on ${id}; check installed profiles and the AUTO key` };
          this.log.error(device.error.message);
          this.emit();
        }, 2000);
      }
    } catch (error) {
      device.switching = null;
      device.error = { kind: "switch", message: `Profile switch failed on ${id}: ${error instanceof Error ? error.message : "SDK error"}` };
      this.log.error(device.error.message);
      this.emit();
    } finally {
      device.checking = false;
      if (device.epoch !== epoch && !this.stopped) void this.reconcile(id, device);
    }
  }

  private async release(id: string, device: DeviceState): Promise<void> {
    device.taken = false;
    clearTimeout(device.switchTimer);
    device.switching = null;
    try {
      await this.switchProfile(id);
      this.log.info(`Requested previous-profile restoration on ${id}`);
    } catch (error) {
      device.error = { kind: "switch", message: `Could not restore previous profile on ${id}: ${error instanceof Error ? error.message : "SDK error"}` };
      this.log.error(device.error.message);
    }
    this.emit();
  }

  private emit(): void { for (const listener of this.listeners) listener(); }

  stop(): void {
    this.stopped = true;
    for (const device of this.devices.values()) {
      this.cancelRefresh(device);
      device.switching = null;
      clearTimeout(device.switchTimer);
      clearTimeout(device.disappearTimer);
    }
    for (const unsubscribe of this.unsubscribe) unsubscribe();
    this.listeners.clear();
  }
}
