import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createInterface } from "node:readline";
import type { Foreground } from "./profiles.ts";
import type { Log } from "./connection.ts";

export class WindowsForeground implements Foreground {
  active = false;
  private child: ChildProcessWithoutNullStreams | null = null;
  private readonly listeners = new Set<() => void>();
  private readonly pending = new Map<number, { resolve: (active: boolean) => void; reject: (error: Error) => void; timer: NodeJS.Timeout }>();
  private nextId = 0;
  private readonly log: Log;
  private startup: NodeJS.Timeout | undefined;
  private stopped = false;

  constructor(log: Log) { this.log = log; }

  onChange(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private update(active: boolean): void {
    if (this.active === active) return;
    this.active = active;
    this.log.info(`Fusion foreground: ${active}`);
    for (const listener of this.listeners) listener();
  }

  start(path: string): void {
    if (this.child) return;
    this.stopped = false;
    const child = spawn(path, [], { windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
    this.child = child;
    this.startup = setTimeout(() => this.failed("Foreground helper startup timed out"), 3000);
    createInterface({ input: child.stdout }).on("line", (line) => {
      if (this.child !== child) return;
      const focus = /^focus\t([01])$/.exec(line);
      const check = /^check\t([1-9][0-9]*)\t([01])$/.exec(line);
      if (focus || check) {
        clearTimeout(this.startup);
        const active = (focus?.[1] ?? check?.[2]) === "1";
        this.update(active);
        if (check) {
          const id = Number(check[1]);
          const request = this.pending.get(id);
          if (request) {
            clearTimeout(request.timer);
            this.pending.delete(id);
            request.resolve(active);
          }
        }
      } else this.failed(`Foreground helper: ${line}`);
    });
    child.stderr.on("data", (data: Buffer) => this.failed(`Foreground helper: ${data.toString().trim()}`));
    child.on("error", (error) => this.failed(`Foreground helper failed: ${error.message}`));
    child.on("exit", (code) => {
      if (this.child === child && !this.stopped) this.failed(`Foreground helper exited: ${code}`);
    });
  }

  check(): Promise<boolean> {
    if (!this.child || this.stopped) return Promise.reject(new Error("Foreground helper unavailable"));
    const child = this.child;
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        this.failed("Foreground check timed out");
        reject(new Error("Foreground check timed out"));
      }, 1000);
      this.pending.set(id, { resolve, reject, timer });
      child.stdin.write(`check\t${id}\n`, (error) => {
        if (error) this.failed(`Could not request foreground check: ${error.message}`);
      });
    });
  }

  private failed(reason: string): void {
    if (this.stopped) return;
    this.log.error(reason);
    this.stop();
  }

  stop(): void {
    this.stopped = true;
    clearTimeout(this.startup);
    this.update(false);
    const child = this.child;
    this.child = null;
    child?.stdin.end();
    child?.kill();
    for (const request of this.pending.values()) {
      clearTimeout(request.timer);
      request.reject(new Error("Foreground helper stopped"));
    }
    this.pending.clear();
  }
}
