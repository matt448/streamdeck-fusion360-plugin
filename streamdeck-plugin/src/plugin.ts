import streamDeck, { action, SingletonAction, type KeyDownEvent, type WillAppearEvent, type WillDisappearEvent } from "@elgato/streamdeck";
import { defaultTokenPath, FusionConnection } from "./connection.ts";
import { RatsnestController, type Feedback } from "./controller.ts";

const connection = new FusionConnection(defaultTokenPath(), streamDeck.logger);
const controller = new RatsnestController(connection, streamDeck.logger);
const colors = {
  ready: "#177947", unavailable: "#40444b", transitioning: "#996a10",
  disconnected: "#34363c", busy: "#165f91", success: "#177947", error: "#a62d35", unknown: "#a62d35",
};

function image(feedback: Feedback): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144"><rect width="144" height="144" rx="16" fill="${colors[feedback.kind]}"/><path d="M22 28H62L82 48H122M22 48H42L62 28M22 68H62L82 48" fill="none" stroke="white" stroke-width="5"/><circle cx="22" cy="28" r="7" fill="white"/><circle cx="122" cy="48" r="7" fill="white"/></svg>`;
  return `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`;
}

@action({ UUID: "com.matt448.fusion-deck.ratsnest" })
class Ratsnest extends SingletonAction {
  private readonly subscriptions = new Map<string, () => void>();
  private readonly renders = new Map<string, Promise<void>>();

  override onWillAppear(event: WillAppearEvent): void {
    this.subscriptions.get(event.action.id)?.();
    const key = event.action;
    if (!key.isKey()) return;
    let active = true;
    const unsubscribe = controller.subscribe((feedback) => {
      // Serialize updates so delayed SDK sends cannot overwrite newer feedback.
      const previous = this.renders.get(key.id) ?? Promise.resolve();
      const render = previous.then(async () => {
        if (!active) return;
        await key.setImage(image(feedback));
        if (!active) return;
        await key.setTitle(feedback.title);
      }).catch((error: unknown) => {
        streamDeck.logger.error(`Button feedback failed: ${error instanceof Error ? error.message : "SDK error"}`);
      });
      this.renders.set(key.id, render);
    });
    this.subscriptions.set(key.id, () => {
      active = false;
      unsubscribe();
    });
  }

  override onWillDisappear(event: WillDisappearEvent): void {
    this.subscriptions.get(event.action.id)?.();
    this.subscriptions.delete(event.action.id);
    this.renders.delete(event.action.id);
  }

  override async onKeyDown(event: KeyDownEvent): Promise<void> {
    if (!await controller.press() && event.action.isKey()) await event.action.showAlert();
  }
}

streamDeck.actions.registerAction(new Ratsnest());
controller.subscribe((feedback) => streamDeck.logger.info(`${feedback.kind}: ${feedback.detail}`));
process.on("SIGINT", () => { controller.dispose(); connection.stop(); process.exit(0); });
process.on("SIGTERM", () => { controller.dispose(); connection.stop(); process.exit(0); });
streamDeck.connect().then(() => connection.start()).catch((error: unknown) => {
  streamDeck.logger.error(`Stream Deck connection failed: ${error instanceof Error ? error.message : "SDK error"}`);
  process.exitCode = 1;
});
