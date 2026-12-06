import { randomUUID } from "node:crypto";
import { OutcomeUnknown, type FusionConnection, type Log } from "./connection.ts";
import { isReady, type ActionResult } from "./protocol.ts";

export type FeedbackKind = "ready" | "unavailable" | "transitioning" | "disconnected" |
  "busy" | "success" | "error" | "unknown";
export interface Feedback { kind: FeedbackKind; title: string; detail: string }
type Connection = Pick<FusionConnection, "state" | "onChange" | "onResult" | "execute" | "getResult">;

export class RatsnestController {
  private pending: { id: string; session: string; unknown: boolean } | null = null;
  private feedback: Feedback | null = null;
  private feedbackTimer: NodeJS.Timeout | undefined;
  private recovering = false;
  private readonly listeners = new Set<(feedback: Feedback) => void>();
  private readonly unsubscribe: (() => void)[];
  private readonly connection: Connection;
  private readonly log: Log;
  private feedbackContext: { session: string; document: string | null } | null = null;

  constructor(connection: Connection, log: Log) {
    this.connection = connection;
    this.log = log;
    this.unsubscribe = [
      connection.onChange(() => this.changed()),
      connection.onResult((result, session) => this.result(result, session)),
    ];
  }

  subscribe(listener: (feedback: Feedback) => void): () => void {
    this.listeners.add(listener);
    listener(this.view());
    return () => this.listeners.delete(listener);
  }

  view(): Feedback {
    const state = this.connection.state;
    const snapshot = state.snapshot;
    if (this.pending?.unknown) return {
      kind: "unknown", title: snapshot ? "OUTCOME\nUNKNOWN" : "UNKNOWN\nOFFLINE",
      detail: `Request ${this.pending.id} may have executed. New presses blocked; no automatic retry.`,
    };
    if (!snapshot) return { kind: "disconnected", title: "FUSION\nOFFLINE", detail: state.reason };
    if (this.pending) return { kind: "busy", title: "RATSNEST\nBUSY", detail: "One request is in flight; additional presses are rejected" };
    if (snapshot.context_state === "transitioning") return {
      kind: "transitioning", title: "FUSION\nWAIT", detail: "Fusion context is transitioning",
    };
    if (!isReady(snapshot)) return {
      kind: "unavailable", title: "RATSNEST\nN/A",
      detail: snapshot.capabilities.ratsnest.reason ?? "No verified settled test-pcb context",
    };
    return this.feedback ?? { kind: "ready", title: "RATSNEST\nREADY", detail: "Settled disposable test-pcb; press to run once" };
  }

  async press(): Promise<boolean> {
    const snapshot = this.connection.state.snapshot;
    if (this.pending || !snapshot || !isReady(snapshot)) {
      this.log.error(`RATSNEST press rejected: ${this.view().detail}`);
      return false;
    }
    const pending = { id: randomUUID(), session: snapshot.session_id, unknown: false };
    this.pending = pending;
    this.clearFeedback();
    this.emit();
    try {
      const result = await this.connection.execute(pending.id);
      this.result(result, pending.session);
    } catch (error) {
      if (this.pending !== pending) return true;
      const reason = error instanceof Error ? error.message : "Action failed";
      this.log.error(reason);
      if (error instanceof OutcomeUnknown) {
        pending.unknown = true;
        this.emit();
        void this.recover();
      } else {
        this.pending = null;
        this.show({ kind: "error", title: "RATSNEST\nERROR", detail: reason });
      }
    }
    return true;
  }

  private result(result: ActionResult, session: string): void {
    if (!this.pending || session !== this.pending.session || result.request_id !== this.pending.id ||
      result.status === "queued") return;
    if (result.status === "timed_out" ||
      (result.status === "succeeded" && result.execution?.success !== true)) {
      this.pending.unknown = true;
      this.log.error(`Uncertain RATSNEST result: ${result.request_id}; ${result.status}`);
      this.emit();
      return;
    }
    this.pending = null;
    const succeeded = result.status === "succeeded";
    const detail = `RATSNEST ${result.status}: ${result.reason ?? result.error ?? result.request_id}`;
    this.log.info(detail);
    this.show({ kind: succeeded ? "success" : "error", title: succeeded ? "RATSNEST\nOK" : "RATSNEST\nERROR", detail });
  }

  private changed(): void {
    const snapshot = this.connection.state.snapshot;
    if (!snapshot || (this.feedbackContext &&
      (snapshot.session_id !== this.feedbackContext.session ||
        snapshot.context?.document_id !== this.feedbackContext.document))) this.clearFeedback();
    if (snapshot && this.pending && snapshot.session_id !== this.pending.session) {
      this.log.error(`Fusion restarted; prior request ${this.pending.id} outcome is no longer recoverable. No retry.`);
      this.pending = null;
    }
    this.emit();
    if (snapshot && this.pending?.unknown) void this.recover();
  }

  private async recover(): Promise<void> {
    const pending = this.pending;
    if (!pending?.unknown || this.recovering ||
      this.connection.state.snapshot?.session_id !== pending.session) return;
    this.recovering = true;
    try {
      const result = await this.connection.getResult(pending.id);
      if (this.pending === pending && this.connection.state.snapshot?.session_id === pending.session) {
        this.result(result, pending.session);
      }
    } catch (error) {
      this.log.error(`Could not recover request ${pending.id}: ${error instanceof Error ? error.message : "query failed"}`);
    } finally {
      this.recovering = false;
    }
  }

  private show(feedback: Feedback): void {
    this.clearFeedback();
    this.feedback = feedback;
    const snapshot = this.connection.state.snapshot;
    this.feedbackContext = snapshot ? {
      session: snapshot.session_id, document: snapshot.context?.document_id ?? null,
    } : null;
    this.emit();
    this.feedbackTimer = setTimeout(() => {
      this.feedback = null;
      this.emit();
    }, 2000);
  }

  private clearFeedback(): void {
    clearTimeout(this.feedbackTimer);
    this.feedback = null;
    this.feedbackContext = null;
  }

  private emit(): void {
    const feedback = this.view();
    for (const listener of this.listeners) listener(feedback);
  }

  dispose(): void {
    this.clearFeedback();
    for (const unsubscribe of this.unsubscribe) unsubscribe();
    this.listeners.clear();
  }
}
