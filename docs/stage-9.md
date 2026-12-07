# Stage 9 - Stream Deck RATSNEST button

Status: **Stage 9 complete for the tested Fusion + MK.2 proof of concept, including command-line recovery**

Tested setup: 2026-12-06, Windows 11, Fusion 2707.1.23 with Python 3.14.7
(the existing Stage 8 setup), Stream Deck 7.6.1.23033, and Stream Deck MK.2.
The physical RATSNEST action, context-dependent rejection, offline rejection,
and recovery after either component restarts meet the bounded stage exit.
Automated failure checks and hardware observations are distinguished below.

## Scope

The TypeScript plugin provides one Keypad action, **Fusion Deck > RATSNEST**.
It connects to the Stage 8 bridge on `127.0.0.1:47653` and reads the existing
bearer token from `%LOCALAPPDATA%\FusionDeck\auth-token`. No token needs to be
pasted into Stream Deck settings. The plugin does not call Autodesk APIs.

Only a freshly checked, settled, uniquely identified PCB
with matching product/document identity and the server's RATSNEST capability
enabled can accept a press. A fresh REST snapshot is compared with the
WebSocket context immediately before submission; the Fusion dispatcher still
performs its own final main-thread context checks.

The original physical tests used the disposable `test-pcb`; the name
restriction has since been removed. Other PCB names are covered by mock tests,
but execution on another board has not yet been verified in Fusion.

There are no profiles, UPDATE buttons, arbitrary commands, or sketch
switching in Stage 9. Automatic profiles belong to Stage 10.

## SDK and runtime

Official Elgato documentation checked on 2026-12-06:

- [Getting started](https://docs.elgato.com/streamdeck/sdk/introduction/getting-started/):
  Node.js 24+ for development and Stream Deck 7.1+.
- [Actions](https://docs.elgato.com/streamdeck/sdk/guides/actions/) and
  [manifest](https://docs.elgato.com/streamdeck/sdk/references/manifest/):
  `SingletonAction`, SDK version 3, Keypad controller, and bundled Node 24.
- [Packaging](https://docs.elgato.com/streamdeck/cli/commands/pack/):
  the CLI validates a `.sdPlugin` folder and produces a `.streamDeckPlugin`
  installer.

The installed Stream Deck app is 7.6.1.23033. Local checks used Node 24.23.0
on Windows, SDK 3.0.7, and CLI 1.10.6, pinned through the npm lockfile. The
development shell initially had no Node on PATH, so checks used a portable
Node installation in the Copilot session's tools directory. That location
is not a dependency of the installed plugin. Stream Deck supplies Node 24
when running the packaged plugin.

## Install and run the first physical button

The installer has already been generated at
`streamdeck-plugin\dist\com.matt448.fusion-deck.streamDeckPlugin`.
Installing this package does not require installing development Node or npm.

1. Keep the Stream Deck application open. Double-click the installer in
   Windows File Explorer and accept Stream Deck's install prompt.
2. In Stream Deck, find **Fusion Deck** in the actions list and drag
   **RATSNEST** onto one key of your MK.2. No profile import or property
   inspector configuration is needed.
3. In Fusion, activate the disposable `test-pcb` in its PCB workspace and
   run the **Stage8Bridge** add-in. **Leave that add-in running.**
4. Wait for the physical key to show **RATSNEST READY** in green.
5. Press the physical key once. Expect **BUSY**, then **OK** or **ERROR**.
   Check the Stage 8 Fusion JSONL log for the action's result. A transient
   "Nothing to do" notification is a previously observed successful RATSNEST
   outcome; a new visible geometry change is not required.
6. Leave both applications running while testing the scenarios below.

If Fusion's bridge is not running, **FUSION OFFLINE** is expected. If the key
never appears in Stream Deck, verify Stream Deck 7.1+ and restart the Stream
Deck app once after installation.

## Button feedback and failure behavior

| Display | Meaning |
| --- | --- |
| RATSNEST READY (green) | Fresh, identity-verified settled PCB; pressing can submit once. |
| FUSION WAIT (amber) | Fusion context is transitioning; presses rejected. |
| RATSNEST N/A (gray) | Unknown, unsupported, or unavailable context; presses rejected. |
| FUSION OFFLINE (gray) | No validated WebSocket snapshot; presses rejected. |
| RATSNEST BUSY (blue) | One request is in flight; additional presses rejected across all RATSNEST keys. |
| RATSNEST OK (green) | Fusion confirmed execution success; feedback lasts about two seconds in the same document. |
| RATSNEST ERROR (red) | Local validation or Fusion reported failure/rejection/cancellation; inspect logs. |
| OUTCOME UNKNOWN / UNKNOWN OFFLINE (red) | Submission or result timed out/disconnected; the request may have executed. Further presses are blocked. |

The connection retries every two seconds, reads a fresh token, and requires
a full snapshot on each reconnect. Duplicate/older events are ignored; a
sequence gap, incompatible event, or unexpected session change clears state
and forces reconnect. Five-second WebSocket pings detect an unresponsive
peer within approximately ten seconds. Every press also requires a fresh
REST check, so a silent connection cannot bypass the context check.

POST submissions are **never automatically retried**. An uncertain request
can be resolved by its matching result event or a read-only query for the
existing request ID. A new Fusion bridge session releases the pending local
lock but cannot establish the previous request's outcome; that uncertainty
is logged. Inspect Fusion's action log before deliberately pressing again.
Stopping/restarting the Stream Deck plugin likewise does not recover an
in-flight request from the previous plugin process.

Detailed reasons and request/session/generation identifiers are logged under
`%APPDATA%\Elgato\StreamDeck\Plugins\com.matt448.fusion-deck.sdPlugin\logs`.
The bearer token is not logged. Fusion's Stage 8 logs remain under
`%TEMP%\FusionDeck\logs`.

## Development commands

Install Node 24+ on PATH first. From the repository root, in PowerShell:

```powershell
Set-Location .\streamdeck-plugin
npm.cmd ci
npm.cmd test
npm.cmd run pack
```

`test` builds/type-checks the plugin and runs the mock integration tests.
`pack` builds and validates the installer. Generated runtime output, plugin
logs, and installers are Git-ignored; npm's lockfile is committed.

For a development link instead of installing the package:

```powershell
npx.cmd streamdeck link .\com.matt448.fusion-deck.sdPlugin
npx.cmd streamdeck restart com.matt448.fusion-deck
```

After changing source, rebuild before restarting. Use either the installed
package or the development link, not both.

## Verification

Local mock tests cover guarded request shapes, fresh-state rejection,
transition/unavailable feedback, rapid presses, terminal errors, timeout
locking, late-result recovery without resubmission, sequence gaps,
incompatible versions, reconnect/full snapshots, heartbeat loss, and
same-document success feedback. A separate bundled-plugin test uses a mock
Stream Deck host to verify SDK registration, button image/title updates, and
rejection of an offline key press.

The Elgato CLI successfully validated and packaged the plugin. These checks
are not physical-device verification. All 13 local tests
passed. The installer includes the repository license and notices for the
bundled runtime dependencies.

The TypeScript connection was also exercised read-only against the running
Fusion Stage 8 bridge on 2026-12-06. It authenticated, received and validated
a full WebSocket snapshot, and reported a settled PCB with RATSNEST available.
No command was submitted in that check.

### First physical button result - 2026-12-06

The user reported that the installed RATSNEST button works with the
Stage8Bridge add-in still running. This verifies the basic physical-button
path on the existing Fusion + MK.2 setup by user report. Stage8Bridge is the
intended Fusion-side service for this plugin, not a temporary workaround.
The exact API result and visual effect from this press were not separately
supplied; prior Stage 8 RATSNEST execution remains recorded in
[Stage 8](stage-8.md).

The user also verified mechanical-to-PCB switching: the physical button
changes to N/A in the mechanical context and returns to READY in PCB layout.
The user then pressed the N/A key in the mechanical document and confirmed
rejection with a yellow triangle warning on the physical button. This
verifies availability feedback and unavailable-context press rejection by
user report. Transient WAIT feedback was not separately reported.

Stopping Stage8Bridge changes the physical button to OFFLINE; enabling it
again restores READY, as verified by the user. This confirms disconnect
feedback and automatic reconnection after a Fusion add-in restart.
The user also confirmed that an OFFLINE press is rejected and RATSNEST works
again after re-enabling Stage8Bridge. This verifies offline press rejection
and physical action recovery after a Fusion add-in restart by user report.

The user quit and restarted the Stream Deck application with Stage8Bridge
running and confirmed that RATSNEST still works. This verifies reconnection
and a working physical action after a Stream Deck application restart.

The user confirmed schematic-to-PCB switching also behaves as expected:
N/A and press rejection in the schematic, then READY on return to PCB layout.

During rapid-press testing, the user reported that the OK display appeared
to prevent repeated execution. OK is success feedback, not an enforced
cooldown: the controller rejects overlapping requests while one is pending,
but accepts a new press after completion if the context is freshly ready,
even while OK is displayed. The observation alone does not establish the
number of requests executed or verify a cooldown.

Log inspection resolved this distinction: at 19:57:41.575 UTC the Stream
Deck plugin displayed success, then at 19:57:41.664 UTC it submitted another
request. The matching Fusion action result at 19:57:41.703 UTC confirms
`RATSNEST;` succeeded with `startedCommandCount: 1`, `rolledBack: false`,
and no messages. Thus a press during OK did execute; the user reported no
visible Fusion effect. Successful execution does not require a new visible
change. Evidence: Stream Deck `com.matt448.fusion-deck.0.log` and Fusion
`stage-8-20261206T195608661490Z.jsonl`.

### Command-line focus recovery follow-up - 2026-12-06

The user found that pressing `/` to focus the Electronics command line,
then Escape without entering a command, left the key stuck in WAIT.
Executing a command or switching document tabs restored READY.
The Fusion observer log shows `commandStarting` for
`Electron::FocusEagleCommandLine` without a matching created/terminated
event. The original observer invalidated the context on that event but
scheduled a bounded recheck only on commandCreated/commandTerminated.

The observer now also starts the existing bounded main-thread recheck on
commandStarting, without special-casing this command ID or adding continuous
polling. Document identity, timeout, and supersession guards remain in use.
Two regression tests reproduced the missing recheck before the fix and now
pass: a start-only command settles, and a newer document transition rejects
the old callback. All 68 selected Stage 2/6/7/8 tests passed.

The user verified the fix in Fusion after restarting Stage8Bridge: pressing
`/` and Escape without entering a command now recovers correctly without
switching tabs. This confirms command-line recovery on the tested setup by
user report. No Stream Deck package reinstall was required.

### Remaining verification limits

- Transient WAIT feedback was recorded in plugin logs but not separately
  confirmed on the physical display.
- Rapid presses were exercised; single-in-flight rejection and no automatic
  retry remain mock-verified rather than confirmed from hardware action logs.
  Command failures and lost-result scenarios are also mock-verified, not
  reproduced on the installed setup.

Stage 9 exit checks and the command-line recovery follow-up passed for the
bounded personal-project proof of concept.
These limits are not claims of full hardware failure-path certification.
Only Windows is targeted;
other platforms/builds, unattended use, and Marketplace distribution remain
unverified.
