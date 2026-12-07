import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import WebSocket from "ws";
import {
  isActionResult, isReady, isSnapshot, sameContext, StateStore,
  type ActionResult, type Snapshot,
} from "./protocol.ts";

export interface Log {
  info(message: string): void;
  error(message: string): void;
}

export class OutcomeUnknown extends Error {}

export class StateRefreshError extends Error {
  readonly transient: boolean;
  constructor(message: string, transient: boolean) {
    super(message);
    this.transient = transient;
  }
}

export class FusionConnection {
  readonly state = new StateStore();
  private socket: WebSocket | null = null;
  private reconnect: NodeJS.Timeout | undefined;
  private heartbeat: NodeJS.Timeout | undefined;
  private initialTimeout: NodeJS.Timeout | undefined;
  private awaitingPong = false;
  private stopped = true;
  private token = "";
  private revision = 0;
  private readonly changes = new Set<() => void>();
  private readonly results = new Set<(result: ActionResult, session: string) => void>();
  private readonly base: string;
  private readonly tokenPath: string;
  private readonly log: Log;
  private readonly port: number;
  private readonly timeoutMs: number;
  private readonly reconnectMs: number;

  constructor(
    tokenPath: string,
    log: Log,
    port = 47653,
    timeoutMs = 5000,
    reconnectMs = 2000,
  ) {
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("Invalid loopback port");
    this.tokenPath = tokenPath;
    this.log = log;
    this.port = port;
    this.timeoutMs = timeoutMs;
    this.reconnectMs = reconnectMs;
    this.base = `http://127.0.0.1:${port}`;
  }

  onChange(listener: () => void): () => void {
    this.changes.add(listener);
    return () => this.changes.delete(listener);
  }

  onResult(listener: (result: ActionResult, session: string) => void): () => void {
    this.results.add(listener);
    return () => this.results.delete(listener);
  }

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    void this.connect();
  }

  stop(): void {
    this.stopped = true;
    clearTimeout(this.reconnect);
    this.reconnect = undefined;
    this.disconnect("Fusion connection stopped");
  }

  private changed(): void {
    for (const listener of this.changes) listener();
  }

  private headers(): Record<string, string> {
    return { Authorization: `Bearer ${this.token}`, "X-FusionDeck-Protocol-Version": "1" };
  }

  private async connect(): Promise<void> {
    try {
      const token = (await readFile(this.tokenPath, "ascii")).trim();
      if (token.length < 32 || !/^[\x21-\x7e]+$/.test(token)) throw new Error("Invalid Fusion authentication file");
      if (this.stopped) return;
      this.token = token;
      const socket = new WebSocket(`ws://127.0.0.1:${this.port}/v1/events`, {
        headers: this.headers(), handshakeTimeout: this.timeoutMs, maxPayload: 1024 * 1024,
      });
      this.socket = socket;
      this.initialTimeout = setTimeout(() => {
        if (this.socket === socket && !this.state.snapshot) this.fail("Fusion did not send an initial snapshot");
      }, this.timeoutMs);
      socket.on("message", (data) => {
        if (this.socket !== socket) return;
        try {
          const event = this.state.accept(JSON.parse(data.toString()));
          if (!event) return;
          clearTimeout(this.initialTimeout);
          if (event.type === "action_result") {
            for (const listener of this.results) listener(event.action_result, event.session_id);
          } else {
            this.revision++;
            this.log.info(`Fusion ${event.context_state}: ${event.context?.classification ?? "unknown"}; session=${event.session_id}; generation=${event.generation}`);
            this.changed();
          }
        } catch (error) {
          this.fail(error instanceof Error ? error.message : "Invalid Fusion event");
        }
      });
      socket.on("open", () => {
        if (this.socket !== socket) return;
        this.awaitingPong = false;
        this.heartbeat = setInterval(() => {
          if (this.awaitingPong) {
            this.fail("Fusion heartbeat timed out");
            return;
          }
          this.awaitingPong = true;
          socket.ping();
        }, this.timeoutMs);
      });
      socket.on("pong", () => { this.awaitingPong = false; });
      socket.on("error", (error) => {
        if (this.socket === socket) this.fail(`Fusion connection failed: ${error.message}`);
      });
      socket.on("close", () => {
        if (this.socket === socket) this.fail("Fusion disconnected; reconnecting");
      });
    } catch (error) {
      if (!this.stopped) this.fail(error instanceof Error ? error.message : "Could not connect to Fusion");
    }
  }

  private disconnect(reason: string): void {
    clearInterval(this.heartbeat);
    clearTimeout(this.initialTimeout);
    const socket = this.socket;
    this.socket = null;
    socket?.terminate();
    this.revision++;
    this.state.disconnect(reason);
    this.changed();
  }

  private fail(reason: string): void {
    this.log.error(reason);
    this.disconnect(reason);
    if (!this.stopped && !this.reconnect) {
      this.reconnect = setTimeout(() => {
        this.reconnect = undefined;
        void this.connect();
      }, this.reconnectMs);
    }
  }

  async execute(requestId: string): Promise<ActionResult> {
    const current = this.state.snapshot;
    const revision = this.revision;
    if (!current || !isReady(current)) throw new Error("No fresh settled PCB context");
    const response = await fetch(`${this.base}/v1/state`, {
      headers: this.headers(), signal: AbortSignal.timeout(this.timeoutMs), redirect: "error",
    });
    if (!response.ok) throw new Error(`Fresh Fusion state check failed: HTTP ${response.status}`);
    const fresh: unknown = await response.json();
    if (!isSnapshot(fresh) || !isReady(fresh) || !sameContext(current, fresh) ||
      fresh.seq < current.seq || revision !== this.revision || !this.state.snapshot) {
      throw new Error("Fusion context changed before submission; press again after it settles");
    }
    const body = {
      protocol_version: 1, request_id: requestId, action: "ratsnest",
      session_id: fresh.session_id, transition_id: fresh.transition_id,
      document_id: fresh.context?.document_id, generation: fresh.generation,
    };
    this.log.info(`Submitting ratsnest request=${requestId}; session=${fresh.session_id}; generation=${fresh.generation}`);
    const signal = AbortSignal.timeout(this.timeoutMs * 2);
    try {
      const accepted = await fetch(`${this.base}/v1/actions`, {
        method: "POST", headers: { ...this.headers(), "Content-Type": "application/json" },
        body: JSON.stringify(body), signal, redirect: "error",
      });
      let result = await this.decodeResult(accepted, requestId);
      while (result.status === "queued") {
        await delay(250, undefined, { signal });
        result = await this.getResult(requestId, signal);
      }
      return result;
    } catch (error) {
      throw new OutcomeUnknown(`Outcome unknown for ${requestId}; no retry: ${error instanceof Error ? error.message : "request failed"}`);
    }
  }

  async refresh(signal: AbortSignal): Promise<Snapshot> {
    if (!this.token) throw new StateRefreshError("No authenticated Fusion connection is available yet", true);
    let response: Response;
    try {
      response = await fetch(`${this.base}/v1/state`, {
        headers: this.headers(), signal, redirect: "error",
      });
    } catch (error) {
      if (signal.aborted) throw error;
      throw new StateRefreshError(`Fusion state refresh failed: ${error instanceof Error ? error.message : "network error"}`, true);
    }
    if (!response.ok) {
      throw new StateRefreshError(`Fusion state refresh failed: HTTP ${response.status}`,
        response.status === 408 || response.status === 429 || response.status >= 500);
    }
    const value: unknown = await response.json();
    if (!isSnapshot(value)) throw new StateRefreshError("Invalid or incompatible Fusion state refresh", false);
    return value;
  }

  async getResult(requestId: string, signal = AbortSignal.timeout(this.timeoutMs)): Promise<ActionResult> {
    const response = await fetch(`${this.base}/v1/actions/${encodeURIComponent(requestId)}`, {
      headers: this.headers(), signal, redirect: "error",
    });
    return this.decodeResult(response, requestId);
  }

  private async decodeResult(response: Response, requestId: string): Promise<ActionResult> {
    const body: unknown = await response.json();
    if (typeof body !== "object" || body === null || !("result" in body) ||
      !("request_id" in body) || body.request_id !== requestId ||
      !("status" in body) || !isActionResult(body.result) ||
      body.result.request_id !== requestId || body.status !== body.result.status) {
      throw new Error(`Unverifiable action response: HTTP ${response.status}`);
    }
    if (body.result.status === "succeeded" && body.result.execution?.success !== true) {
      throw new Error("Fusion success response did not confirm execution success");
    }
    return body.result;
  }
}

export function defaultTokenPath(): string {
  const local = process.env.LOCALAPPDATA;
  if (!local) throw new Error("LOCALAPPDATA is missing; Stage 9 supports Windows only");
  return join(local, "FusionDeck", "auth-token");
}
