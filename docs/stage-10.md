# Stage 10 - automatic Fusion profiles

Status: **Complete for the tested single-device Fusion + MK.2 proof of concept; limitations below**

## Scope

The plugin bundles four editable, single-page MK.2 profiles:

| Profile | Initial buttons |
| --- | --- |
| Fusion | AUTO control; generic fallback |
| Fusion - PCB | RATSNEST and AUTO control |
| Fusion - Schematic | AUTO control |
| Fusion - Design | AUTO control |

Other slots are intentionally empty. Add your own buttons, hotkeys, or other
plugins' actions in Stream Deck. No unverified Electronics commands or
sketch-specific controls are supplied. RATSNEST is available on settled,
identity-verified PCBs regardless of name. Other boards are mock-tested but
not yet verified in Fusion; validate with a disposable board first.

Only the generic **Fusion** profile is associated with the application.
The plugin selects the context-specific profiles after confirming context.
Each profile reserves its upper-right key for the AUTO control. Keep that
key on the profile's visible page: its appearance confirms a requested
layout and its disappearance detects a manual profile/page override.
Do not copy the control key into unrelated profiles; the SDK does not expose
a general current-profile identifier.

## Requirements and documented API

Target: Windows and the 15-key MK.2, Stream Deck 7.1+, with Stage8Bridge
running. The existing tested setup is Windows 11, Fusion 2707.1.23 with
Python 3.14.7, and Stream Deck 7.6.1.23033. This is not certification of
other platforms, builds, or device models.
Run only one Fusion instance: the helper identifies the foreground
application by process name, not a separate bridge-to-process binding.

Official Elgato documentation checked on 2026-12-06:

- [Profiles](https://docs.elgato.com/streamdeck/sdk/guides/profiles/):
  profiles must be bundled with the plugin to be switchable through the SDK.
- [Manifest](https://docs.elgato.com/streamdeck/sdk/references/manifest/):
  `Readonly: false` makes bundled profiles editable. Automatic installation
  is requested, but installation itself must not change the active profile.
- The installed SDK's `switchToProfile(deviceId, name)` promise confirms
  that the request was sent, not that the profile became visible. Omitting
  the name requests the previously active profile.

The Windows helper uses
[SetWinEventHook](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwineventhook)
for `EVENT_SYSTEM_FOREGROUND`, a message loop, and a strongly retained
callback. It reports whether the foreground process is `Fusion360.exe`.
Before each context-profile switch, the plugin also requests an immediate
`GetForegroundWindow` check. A key appearing in the Stream Deck editor is
not treated as proof of Fusion focus.

The helper uses Windows' .NET Framework 4 runtime, not a separately installed
Node/native package. It is compiled from repository C# source and bundled
with the plugin. It observes foreground events, not keystrokes, window
titles, or Fusion API objects. No application-focus or Fusion-state polling
loop is introduced. Hook/check failure disables foreground-dependent
switching and is logged; restarting the plugin restarts the helper.

## Install and enable - physical setup

1. Leave Stage8Bridge running in Fusion. Install the new
   `streamdeck-plugin\dist\com.matt448.fusion-deck.streamDeckPlugin`
   by double-clicking it with Stream Deck running. Accept the update and
   the bundled-profile installation prompts. On the tested update from
   Stage 9, no profile prompts appeared; after removing and reinstalling
   the plugin, Stream Deck prompted for the profiles. Back up customized
   profiles before removing or reinstalling the plugin.
2. Open Stream Deck's profile preferences. Select the new **Fusion**
   profile and associate it with the running Autodesk Fusion application.
   Remove the Fusion application association from your old PCB-specific
   profile. Do not associate the three context-specific profiles with Fusion.
3. Select **Fusion** on your MK.2. The upper-right key starts at **AUTO OFF**.
   Press it once to opt this device into automatic switching. The setting
   is saved through Stream Deck's plugin global settings.
4. Close/minimize the Stream Deck configuration window to the tray; do not
   quit the application. Bring Fusion to the foreground with `test-pcb`
   already active, without switching document tabs.
5. Expect the **Fusion - PCB** profile, with RATSNEST at the upper-left and
   **FUSION 360 / PCB / AUTO ON** at the upper-right. Confirm RATSNEST works once.
6. Switch to a schematic, then a Design document, then back to PCB. Expect
   the matching profiles and **SCHEMATIC / AUTO ON**, **DESIGN / AUTO ON**,
   and **PCB / AUTO ON**. Other keys can be customized afterward.

Existing installations may still list the previously imported profile as
**Fusion - Mechanical**; an update does not necessarily rename a user profile.
Rename it to **Fusion - Design** in Stream Deck's profile preferences, then
verify automatic switching. The bundled profile identifier, AUTO key role,
and protocol classification retain their existing names for compatibility.

If a profile installation prompt was declined, install the bundled profiles
before enabling automatic switching. If the key shows **AUTO ERROR**, inspect
the plugin log and check the installed profiles and control keys. For a
profile-switch error, select generic Fusion, turn AUTO off, then on to retry.
A read-only refresh failure can also recover on fresh stream state or a new
generic activation. Never infer success merely from a logged SDK send.

## Refresh, ordering, and fallback

Generic-profile activation starts one authenticated read-only
`GET /v1/state` refresh, even when the active document has not changed.
Enabling automatic switching or regaining Fusion focus with a control key
already visible also requests a fresh snapshot. Repeated appearance
of the same control-key instance is deduplicated.

Transient network failures, HTTP 408/429, and server failures allow at most
**three total attempts**, separated by **250 ms**, within a **3-second total
deadline**. Authentication/version/schema failures are not retried.
Failure is logged and shown as AUTO ERROR; the generic fallback is retained
until fresh, validated state is available. No state-changing request is
retried.

The WebSocket connection remains active regardless of visible buttons.
After profile selection, ordered stream updates handle further context
changes; the plugin does not continuously query REST. New activations,
stream changes, session changes, focus loss, device disconnection, and stop
supersede pending refresh work. A delayed refresh cannot overwrite newer
stream context.

Only settled snapshots with unique, matching document/product identities,
no errors, and the tested workspace/product pairs map to context profiles.
Unknown, transitioning, unsupported, and disconnected states map to the
generic fallback. Manufacture and unverified editing modes do not acquire
new profiles. An already-sent SDK switch cannot be canceled retroactively;
appearance is reconciled against the newest state.

Self-requested fallback/profile appearances acknowledge the switch without
starting another refresh. This prevents refresh/profile-switch loops.
The expected AUTO key must appear within **2 seconds**; otherwise switching
stops with an explicit error. The existing RATSNEST guard remains independent
of profile selection.

Profile-switch errors remain held until an explicit AUTO off/on reset or
plugin restart. Losing Fusion focus before a requested profile is confirmed
also holds an error. This prevents a missing profile's installation dialog
from causing a focus/refresh/switch/prompt loop when dismissed. Only read-only
state refreshes have automatic retries.

## Opt-in, overrides, and devices

The orange control key shows FUSION 360, the visible profile name (or DEFAULT),
and AUTO ON. It instead shows AUTO OFF, AUTO WAIT (refresh/switch pending),
AUTO NO FOCUS, AUTO PAUSED, AUTO ERROR, FUSION WAIT, or FUSION OFFLINE when
appropriate, rather than implying a ready context.

- Automatic switching defaults **off** and is persisted separately for each
  device. Press AUTO to toggle that device only.
- Disabling automatic switching after a plugin-selected profile requests
  restoration of the previous profile through the SDK.
- On loss of Fusion foreground focus, pending refreshes are canceled and
  restoration of the previous profile is requested through the same SDK operation,
  provided our control key is still visible. No new context profile is
  selected while Fusion is not foregrounded.
- Selecting a manual context profile, an unrelated profile, or a page
  without the AUTO key pauses automatic selection. Return to the generic
  Fusion profile to resume. A manually selected layout is not overwritten
  by subsequent Fusion context events.
- Multiple eligible devices are handled independently; only explicitly
  opted-in devices can switch. RATSNEST still has one shared in-flight lock
  across all keys/devices.
- Editing bundled layouts is supported by manifest configuration. Keeping
  those edits across plugin upgrades/imports is not yet verified. Export
  customized layouts as backups before upgrading. Profile identifiers are
  stable across builds, but that alone does not prove upgrade preservation.

## Development

From the repository root, with Node 24+ on PATH:

```powershell
Set-Location .\streamdeck-plugin
npm.cmd ci
npm.cmd test
npm.cmd run pack
```

Building on Windows also requires the existing .NET Framework compiler at
`%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe` and Windows PowerShell
for ZIP packaging. No build tools are required when installing the package.
The generated profiles use the installed Stream Deck 7.6 profile layout:
a ZIP archive containing a `.sdProfile` root, its manifest, and one page
manifest under `Profiles`. This archive format is not a public Elgato schema;
successful CLI packaging is not evidence of successful profile import.

Generated helper/profile archives and the plugin installer are ignored by
Git. Their source and deterministic profile/action IDs are in the build
helper. The installer includes the repository license and runtime dependency
notices.

## Verification and remaining hardware checks

Local validation on Windows completed:

- All **38 tests passed**, including existing RATSNEST regression tests;
  the strict TypeScript check passed.
- Elgato CLI packaged version **0.10.0.0** successfully with 17 files,
  including the foreground helper and all four profile archives.
- Inspection of the rebuilt archives confirmed the MK.2 model, matching
  page identifiers, AUTO at the upper-right in every profile, and RATSNEST
  only in PCB. Subsequent installed profile records confirmed all four imports.
- An authenticated read-only refresh against the running Stage8Bridge
  returned settled PCB context and mapped to the PCB profile. **No command
  was submitted** by this integration probe.
- On the tested Stage 9-to-Stage 10 update, the action installed but the
  bundled profiles were not imported. The user reported that removing and
  reinstalling the plugin prompted for the profiles. The user subsequently
  confirmed PCB, schematic, and mechanical profile switching.
- The user confirmed the already-open PCB foreground case and mechanical
  profile switching, but schematic did not switch. The bridge log showed
  `InternalValidationError : adapter` from `Schematic.parentDocument`;
  it reported unknown context instead of selecting the schematic profile.
  The observer now uses the documented `SchematicDocument.schematic` route,
  analogous to the board route. After restarting Stage8Bridge, the user
  confirmed switching to schematic and back to PCB. On Fusion 2707.1.23 /
  Windows 11, `stage-6-20261207T042237998594Z.jsonl` recorded settled,
  uniquely identified `test-schematic` and `test-pcb` snapshots using their
  respective document-owned routes. Same-type schematic transitions and
  other cases below remain unverified.
- In the tested File > New > Cancel sequence, Fusion emitted
  `commandTerminated` before its dialog closed. The queued context callback
  did not run within the two-second deadline, and no later Fusion event was
  logged after cancellation, leaving the bridge unknown and the deck on
  DEFAULT. The observer now starts one new bounded, identity-checked recheck
  if that timed-out command callback eventually arrives; a newer event or
  stop cancels recovery. After restarting Stage8Bridge, the user confirmed
  that holding the dialog open for more than three seconds and canceling
  returned the deck to PCB. On Fusion 2707.1.23 / Windows 11,
  `stage-6-20261207T044806061002Z.jsonl` recorded the initial timeout, late
  callback, and fresh settled recheck. Mock checks cover supersession, stop,
  identity mismatch, and recovery limits.
- The user confirmed the foreground checks for schematic and Design, rapid
  PCB/schematic/Design transitions ending on PCB, and same-type PCB and
  Design document switching on the physical MK.2.
- The user confirmed that stopping and restarting Stage8Bridge produced the
  expected disconnected fallback and recovery to the current context profile.
- The user confirmed that checks 6-11 passed on the physical deck: Stream Deck
  restart with persisted AUTO, switching to another app, manual override and
  return to generic Fusion, editing a bundled profile, `/` then Escape, and
  Manufacture fallback followed by return to Design.
- The user confirmed Fusion restart and reconnection, switching between two
  schematic fixtures, and editing the remaining bundled profiles. A second
  Stream Deck was not available for a physical multi-device check.
- Closing a Design fixture initially left the deck on DEFAULT. On Fusion
  2707.1.23 / Windows 11, `stage-6-20261207T050951423270Z.jsonl` shows the
  replacement PCB activated before `documentClosed` for the old Design
  document, after which the observer discarded the replacement identity.
  The observer now retains a distinct, uniquely open activation target and
  starts a fresh bounded recheck after closure; missing, invalid, matching,
  or ambiguous identities remain unavailable. After restarting Stage8Bridge,
  the user confirmed that closing the Design fixture selected the PCB
  profile. `stage-6-20261207T051509010105Z.jsonl` recorded the old document's
  closure followed by a settled `test-pcb-2` snapshot. Regression tests also
  cover the event order and ambiguous identities.

Automated checks cover profile mapping, unchanged-context generic activation,
bounded refresh retries/deadlines, stale responses, stream/session changes,
disconnect fallback, final foreground checks, focus loss during refresh,
manual overrides, per-device opt-in, missing profile acknowledgement, and
stop/device-disconnect cancellation. Existing RATSNEST tests remain in use.
The native helper is exercised for startup, immediate checks, and EOF
shutdown; the TypeScript adapter is checked for fail-closed shutdown.

Remaining physical verification limitations:

- Check leaving Fusion during a pending refresh, missing profiles/control
  keys, and refresh exhaustion. Delayed or failed refreshes and
  multiple-device isolation have mock coverage; a second physical device was
  unavailable. Avoid disrupting customized profiles without a backup.

Mock tests do not certify every Stream Deck Smart Profile/foreground
interaction or multi-device behavior. The completion decision applies only
to the single-device setup and scenarios documented above.
