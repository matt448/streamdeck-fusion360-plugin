import { Ajv2020 } from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import snapshotSchema from "../../protocol/schemas/state-snapshot.schema.json" with { type: "json" };
import resultSchema from "../../protocol/schemas/action-result.schema.json" with { type: "json" };
import asyncapi from "../../protocol/asyncapi.json" with { type: "json" };

export interface Snapshot {
  protocol_version: 1;
  type: "snapshot" | "state";
  seq: number;
  session_id: string;
  timestamp_utc: string;
  transition_id: string;
  generation: number;
  context_state: "transitioning" | "settled" | "unknown";
  context: {
    document_id: string | null;
    document_name: string | null;
    classification: string;
    active_product_type: string | null;
    workspace: { id: string | null; name: string | null; product_type: string | null } | null;
    identity_status: string;
    errors: object[];
    product_document_identity: {
      status?: string;
      creation_id?: string;
    };
  } | null;
  capabilities: { ratsnest: { available: boolean; reason: string | null } };
}

export interface ActionResult {
  request_id: string;
  action: "ratsnest";
  status: "queued" | "succeeded" | "failed" | "rejected" | "cancelled" | "timed_out";
  reason?: string;
  error?: string;
  execution?: { success?: boolean };
}

export interface ResultEvent {
  protocol_version: 1;
  type: "action_result";
  seq: number;
  session_id: string;
  transition_id: string;
  timestamp_utc: string;
  action_result: ActionResult;
}

const ajv = new Ajv2020({ strict: false });
addFormats(ajv);
ajv.addSchema(resultSchema, "schemas/action-result.schema.json");
export const isSnapshot = ajv.compile<Snapshot>(snapshotSchema);
const validateResult = ajv.compile<ActionResult>(resultSchema);
export function isActionResult(value: unknown): value is ActionResult {
  return validateResult(value);
}
const isResultEvent = ajv.compile<ResultEvent>(asyncapi.components.messages.ActionResult.payload);

export function parseEvent(value: unknown): Snapshot | ResultEvent {
  if (isSnapshot(value) || isResultEvent(value)) return value;
  throw new Error("Invalid or incompatible Fusion event; protocol version 1 is required");
}

export function isReady(snapshot: Snapshot | null): boolean {
  const context = snapshot?.context;
  return !!(
    snapshot?.context_state === "settled" &&
    snapshot.capabilities.ratsnest.available &&
    context?.classification === "pcb" &&
    context.document_name === "test-pcb" &&
    context.document_id &&
    context.identity_status === "unique" &&
    context.product_document_identity.status === "unique" &&
    context.product_document_identity.creation_id === context.document_id &&
    context.errors.length === 0
  );
}

export function sameContext(a: Snapshot, b: Snapshot): boolean {
  return a.session_id === b.session_id &&
    a.transition_id === b.transition_id &&
    a.generation === b.generation &&
    a.context?.document_id === b.context?.document_id;
}

export class StateStore {
  snapshot: Snapshot | null = null;
  reason = "Fusion is disconnected";

  disconnect(reason: string): void {
    this.snapshot = null;
    this.reason = reason;
  }

  accept(value: unknown): ResultEvent | Snapshot | null {
    const event = parseEvent(value);
    const current = this.snapshot;
    if (!current) {
      if (event.type !== "snapshot") throw new Error("Expected a full snapshot on connection");
    } else {
      if (event.session_id !== current.session_id) throw new Error("Fusion session changed; reconnect");
      if (event.seq <= current.seq) return null;
      if (event.seq !== current.seq + 1) throw new Error("Fusion event sequence gap; reconnect");
      if (event.type === "snapshot") throw new Error("Unexpected snapshot within the event stream");
    }
    if (event.type === "action_result") {
      if (!current) throw new Error("Result received before initial snapshot");
      this.snapshot = { ...current, seq: event.seq, timestamp_utc: event.timestamp_utc };
    } else {
      if (current && event.generation < current.generation) throw new Error("Context generation went backwards");
      this.snapshot = event;
    }
    this.reason = "";
    return event;
  }
}
