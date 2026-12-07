import streamDeck, { action, SingletonAction, type KeyDownEvent, type WillAppearEvent, type WillDisappearEvent } from "@elgato/streamdeck";
import { defaultTokenPath, FusionConnection } from "./connection.ts";
import { RatsnestController, type Feedback } from "./controller.ts";
import { join } from "node:path";
import { WindowsForeground } from "./foreground.ts";
import { isProfileRole, ProfileCoordinator } from "./profiles.ts";

const connection = new FusionConnection(defaultTokenPath(), streamDeck.logger);
const controller = new RatsnestController(connection, streamDeck.logger);
const foreground = new WindowsForeground(streamDeck.logger);
const profiles = new ProfileCoordinator(connection, foreground,
  (device, profile) => streamDeck.profiles.switchToProfile(device, profile), streamDeck.logger);
type GlobalSettings = { autoProfiles?: { [device: string]: boolean } };
type ProfileSettings = { role?: string };
let globalSettings: GlobalSettings = {};
let settingsLoaded = false;
const colors = {
  ready: "#177947", unavailable: "#40444b", transitioning: "#996a10",
  disconnected: "#34363c", busy: "#165f91", success: "#177947", error: "#a62d35", unknown: "#a62d35",
};

function image(feedback: Feedback): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144"><rect width="144" height="144" rx="16" fill="${colors[feedback.kind]}"/><path d="M22 28H62L82 48H122M22 48H42L62 28M22 68H62L82 48" fill="none" stroke="white" stroke-width="5"/><circle cx="22" cy="28" r="7" fill="white"/><circle cx="122" cy="48" r="7" fill="white"/></svg>`;
  return `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`;
}

function profileImage(profile: string, status: string): string {
  const middleSize = profile.length > 9 ? 18 : profile.length > 8 ? 20 : 26;
  const text = `<text x="72" y="33" font-size="16">FUSION 360</text><text x="72" y="79" font-size="${middleSize}">${profile}</text><text x="72" y="116" font-size="15">${status}</text>`;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144"><rect width="144" height="144" fill="#ff6f00"/><g font-family="Arial,sans-serif" font-weight="bold" text-anchor="middle"><g fill="none" stroke="#000000" stroke-width="2" stroke-linejoin="round">${text}</g><g fill="#ffffff">${text}</g></g></svg>`;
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

@action({ UUID: "com.matt448.fusion-deck.profiles" })
class AutomaticProfiles extends SingletonAction<ProfileSettings> {
  private readonly subscriptions = new Map<string, () => void>();
  private readonly renders = new Map<string, Promise<void>>();

  override onWillAppear(event: WillAppearEvent<ProfileSettings>): void {
    this.subscriptions.get(event.action.id)?.();
    const key = event.action;
    if (!key.isKey()) return;
    const role = event.payload.settings.role;
    if (!isProfileRole(role) || key.device.type !== 0 ||
      key.device.size.columns !== 5 || key.device.size.rows !== 3) {
      void key.setTitle("USE BUNDLED\nMK.2 PROFILE").catch((error: unknown) => streamDeck.logger.error(error));
      return;
    }
    if (globalSettings.autoProfiles?.[key.device.id] === true && !profiles.isEnabled(key.device.id)) {
      profiles.setEnabled(key.device.id, true);
    }
    profiles.appear(key.device.id, key.id, role);
    let active = true;
    const render = () => {
      const { profile, status } = profiles.display(key.device.id);
      const previous = this.renders.get(key.id) ?? Promise.resolve();
      const next = previous.then(async () => {
        if (!active) return;
        await key.setTitle("");
        if (active) await key.setImage(profileImage(profile, status));
      }).catch((error: unknown) => {
        streamDeck.logger.error(`AUTO feedback failed: ${error instanceof Error ? error.message : "SDK error"}`);
      });
      this.renders.set(key.id, next);
    };
    const unsubscribe = profiles.onChange(render);
    this.subscriptions.set(key.id, () => { active = false; unsubscribe(); });
    render();
  }

  override onWillDisappear(event: WillDisappearEvent<ProfileSettings>): void {
    this.subscriptions.get(event.action.id)?.();
    this.subscriptions.delete(event.action.id);
    this.renders.delete(event.action.id);
    profiles.disappear(event.action.device.id, event.action.id);
  }

  override async onKeyDown(event: KeyDownEvent<ProfileSettings>): Promise<void> {
    if (!settingsLoaded || !isProfileRole(event.payload.settings.role) ||
      event.action.device.type !== 0 ||
      event.action.device.size.columns !== 5 || event.action.device.size.rows !== 3) {
      streamDeck.logger.error("Automatic profiles require loaded settings and a bundled profile control key");
      if (event.action.isKey()) await event.action.showAlert();
      return;
    }
    const id = event.action.device.id;
    const enabled = !profiles.isEnabled(id);
    globalSettings = { ...globalSettings, autoProfiles: { ...globalSettings.autoProfiles, [id]: enabled } };
    profiles.setEnabled(id, enabled);
    try {
      await streamDeck.settings.setGlobalSettings(globalSettings);
    } catch (error) {
      globalSettings = { ...globalSettings, autoProfiles: { ...globalSettings.autoProfiles, [id]: !enabled } };
      profiles.setEnabled(id, !enabled);
      streamDeck.logger.error(`Could not save automatic profile setting: ${error instanceof Error ? error.message : "SDK error"}`);
      if (event.action.isKey()) await event.action.showAlert();
    }
  }
}

streamDeck.actions.registerAction(new Ratsnest());
streamDeck.actions.registerAction(new AutomaticProfiles());
streamDeck.devices.onDeviceDidDisconnect((event) => profiles.disconnect(event.device.id));
controller.subscribe((feedback) => streamDeck.logger.info(`${feedback.kind}: ${feedback.detail}`));
function stop(): void { profiles.stop(); foreground.stop(); controller.dispose(); connection.stop(); }
process.on("SIGINT", () => { stop(); process.exit(0); });
process.on("SIGTERM", () => { stop(); process.exit(0); });
process.on("exit", stop);
streamDeck.connect().then(async () => {
  connection.start();
  foreground.start(join(process.cwd(), "bin", "foreground.exe"));
  try {
    const received = await new Promise<GlobalSettings>((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Global settings did not arrive within 3 seconds")), 3000);
      streamDeck.settings.getGlobalSettings<GlobalSettings>().then((settings) => {
        clearTimeout(timer);
        resolve(settings);
      }, (error: unknown) => { clearTimeout(timer); reject(error); });
    });
    if (typeof received !== "object" || received === null || Array.isArray(received) ||
      (received.autoProfiles !== undefined &&
        (typeof received.autoProfiles !== "object" || received.autoProfiles === null || Array.isArray(received.autoProfiles)))) {
      throw new Error("Invalid automatic profile settings");
    }
    for (const [device, enabled] of Object.entries(received.autoProfiles ?? {})) {
      if (typeof enabled !== "boolean") throw new Error(`Invalid automatic profile setting for ${device}`);
    }
    globalSettings = received;
    settingsLoaded = true;
    for (const [device, enabled] of Object.entries(globalSettings.autoProfiles ?? {})) {
      profiles.setEnabled(device, enabled);
    }
  } catch (error) {
    streamDeck.logger.error(`Automatic profiles disabled: ${error instanceof Error ? error.message : "settings error"}`);
  }
}).catch((error: unknown) => {
  streamDeck.logger.error(`Stream Deck connection failed: ${error instanceof Error ? error.message : "SDK error"}`);
  process.exitCode = 1;
});
