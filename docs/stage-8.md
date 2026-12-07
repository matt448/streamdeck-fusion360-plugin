# Stage 8 — local transport and independent integration

Status: **Stage 8 implementation, local tests, and live Fusion integration checks complete for the tested build**

## Scope and boundaries

The Stage 8 add-in exposes a loopback-only REST API and a read-only WebSocket
event stream on `127.0.0.1:47653`. The Fusion API is still read and invoked
only from Fusion's main-thread callbacks. The `aiohttp` worker owns the
networking loop; an accepted action is queued through Fusion's
`Application.fireCustomEvent` and then passes through the Stage 7 dispatcher.
Only the fixed `ratsnest` action on a settled, uniquely identified PCB is
available. Arbitrary command strings are not accepted. The former `test-pcb`
name restriction was removed after the original tests below; execution on
other boards is mock-tested but not yet verified in Fusion. RATSNEST can
recalculate airwires and polygons, so use a disposable board for validation.

The versioned contracts are in [OpenAPI](../protocol/openapi.json),
[AsyncAPI](../protocol/asyncapi.json), and [JSON Schemas](../protocol/schemas/).
REST requests and WebSocket handshakes require both a bearer token and
`X-FusionDeck-Protocol-Version: 1`. Requests with an `Origin` header are
rejected; the Host must name the bound IPv4 loopback endpoint. The token is
generated once and stored at `%LOCALAPPDATA%\FusionDeck\auth-token` on
Windows, or the platform's user configuration directory. The token itself is
never written to the Fusion log.

REST endpoints:

| Method and path | Purpose |
| --- | --- |
| `GET /v1/state` | Return the latest full context snapshot, including `unknown` and `transitioning` states. |
| `POST /v1/actions` | Submit the fixed `ratsnest` action with the current session, transition, document, and generation identity. |
| `GET /v1/actions/{request_id}` | Retrieve a retained request and its current result. |
| `GET /v1/events` (WebSocket) | Send an initial full snapshot followed by ordered state and action-result events. |

The action-result store retains up to 128 request IDs per Fusion session.
Terminal records are not evicted while the add-in runs, so an identical
request ID remains idempotent. Once full, new requests receive `429`; restart
the add-in to begin a new session and clear that bounded store. A WebSocket
client with a full 64-event queue or a sequence gap is closed and must
reconnect for a fresh snapshot. A Fusion restart creates a new session ID;
clients must treat the previous state as stale.

## Install the dependency beside the add-in

`fusion-addin/requirements-stage8.txt` pins `aiohttp==3.14.5`. Keep the
dependency in the add-in's `lib` folder rather than modifying Fusion's
versioned installation. The add-in adds that folder to `sys.path` before
loading the transport.

Use the Python runtime shipped alongside the installed Fusion build to select
compatible wheels. In the Stage 8 log, `python_executable` is `Fusion360.exe`;
that is the host process, not a Python CLI. The matching `python.exe` is in
the sibling `Python` folder. For the Fusion 2707.1.23 installation used for
the current Stage 8 test:

```powershell
$fusionExe = 'C:\path\reported\by\Fusion\Fusion360.exe'
$fusionPython = Join-Path (Split-Path $fusionExe -Parent) 'Python\python.exe'
& $fusionPython --version
& $fusionPython -m ensurepip --user --default-pip
& $fusionPython -m pip install --upgrade --target .\fusion-addin\stage8\Stage8Bridge\lib -r .\fusion-addin\requirements-stage8.txt
& $fusionPython -c "import sys; sys.path.insert(0, r'.\fusion-addin\stage8\Stage8Bridge\lib'); import aiohttp; print(aiohttp.__version__)"
```

`ensurepip` is included in this Fusion Python, although `pip` is not initially
installed. Here `ensurepip --user` installs pip under the current Windows
user; `pip --target` puts `aiohttp` and its dependencies in the add-in's
`lib` directory. The supplied log reports Python 3.14.7, and the matching
Python 3.14.7 executable was found under that Fusion build. Do not run
`sys.executable -m pip` inside Fusion for this build: `sys.executable` is
`Fusion360.exe`, not `python.exe`.

The `lib` directory contains runtime-specific packages and is ignored by Git;
include it in a deployment bundle built for the target Fusion Python version
and operating system. The standalone client still needs `aiohttp` in the
terminal's Python environment. Installing and importing from `lib` with
Fusion's Python CLI does not by itself verify that the running add-in can
import it or that the transport works inside Fusion; those remain Stage 8
manual checks. Fusion updates may use a different versioned Python
directory, so repeat the procedure with the path from the current build's log
if needed.
See the [aiohttp documentation](https://docs.aiohttp.org/en/stable/) for the
library reference.

## Run and exercise the bridge

The add-in and client are two separate programs. Keep the add-in running in
Fusion while you run the client from a separate Windows PowerShell window.
Do not enter the client commands in Fusion's Text Commands panel.

1. In Fusion's Scripts and Add-Ins dialog, add
   `fusion-addin/stage8/Stage8Bridge/Stage8Bridge.manifest`; leave Run on
   Startup off.
2. Make the disposable `test-pcb` active in its PCB workspace, then click
   **Run** for Stage 8. Leave the add-in running. Confirm the Fusion log has a
   `transport_started` record; a startup error is shown in Fusion and in the
   `stage-8-*.jsonl` log under the system temporary directory at
   `FusionDeck/logs`.
3. Open a separate PowerShell window and change directory to the repository
   root. The Python selected by `python` in this terminal must have
   `aiohttp==3.14.5`; check it with:

   ```powershell
   python -c "import aiohttp; print(aiohttp.__version__)"
   ```

   If that reports `ModuleNotFoundError`, install the client dependency into
   that terminal's Python with `python -m pip install aiohttp==3.14.5`. This is
   separate from the add-in's bundled `lib` directory.
4. In that PowerShell window, run the state check:

   ```powershell
   python .\fusion-addin\stage8\Stage8Bridge\client.py state
   ```

   It should print the current snapshot while the add-in remains running.
5. To check WebSocket updates, run:

   ```powershell
   python .\fusion-addin\stage8\Stage8Bridge\client.py watch
   ```

   It prints the initial snapshot and ordered events and keeps running. Leave
   it open while testing a context change; press **Ctrl+C** to stop the
   watcher. Do not stop the add-in in Fusion yet.
6. With the disposable `test-pcb` active and settled again, run the action
   once:

   ```powershell
   python .\fusion-addin\stage8\Stage8Bridge\client.py ratsnest
   ```

   It checks the snapshot, submits once, and polls the result; it never
   automatically resubmits. Confirm the returned result before stopping the
   add-in. The client reads the same token file as the Fusion service; do not
   share or paste the token.
7. Now stop the add-in in Fusion. Confirm the log records `stopped` with an
   empty `cleanup_errors` list and that a subsequent client request cannot
   connect.
8. Repeat after reconnect/restart. While `watch` is running, test a
   document/workspace transition. A stale request should be rejected or
   cancelled, never executed against a different context.

The client accepts `--port` when connecting to a service configured on a
different local port, and `--timeout` to bound HTTP requests. The Fusion
add-in currently uses the fixed default port `47653`.

## Local checks

`fusion-addin/tests/test_stage8_transport.py` covers bearer authentication,
protocol version, Origin and Host restrictions, body limits, strict request
validation, stale-context rejection, duplicate request IDs, bounded result
retention, ordered WebSocket updates, sequence-gap handling, slow clients,
startup/stop races, and port conflicts.
`fusion-addin/tests/test_stage8_bridge.py` exercises the adapter's settled
context gate, fixed action path, result reporting, and event cleanup with
mocks. `test_stage2_events.py` verifies the optional record callback does not
change the observer's default notification behavior.

The Stage 8 tests ran locally. The matching Fusion Python 3.14.7 interpreter
also successfully imported the bundled `aiohttp` and Stage 8 transport. The
live Fusion checks below separately verify REST state, WebSocket events,
action execution, request rejection, cleanup, and stop/restart behavior.

## Real-Fusion observations

- 2026-12-06, Fusion 2707.1.23, Windows 11, Python 3.14.7: the standalone
  client's `state` request succeeded against the running add-in. It returned
  protocol version 1 and a settled PCB context for `test-pcb`, with a unique
  active `BoardDocument` identity, no context errors, and `ratsnest.available`
  set to `true`.
- 2026-12-06: the standalone client's `watch` command connected and streamed
  state events to the terminal during the live Fusion test.
- Paired Stage 6/8 logs from 11:45 record a transition from `test-pcb` to
  `test-mechanical-part` and back. The rechecks settled in the mechanical
  document and then in `test-pcb`; intermediate attempts were superseded by
  newer Fusion events. A later recheck timed out at 11:46:02 with context
  unavailable, before the add-in stopped cleanly at 11:46:04. The Stage 6
  observer logs and the user's watch output confirm the context-transition
  event stream.
- 2026-12-06, Fusion 2707.1.23, Windows 11, Python 3.14.7: the standalone
  client's `ratsnest` action returned `succeeded`. The Fusion log records
  `RATSNEST;`, `success: true`, `rolledBack: false`, one started command,
  command status `0`, and no command or batch messages. The user confirmed
  that it ran on the PCB and reported a transient Fusion "Nothing to do"
  notification. The user is satisfied that RATSNEST ran correctly; a visible
  board/airwire change is not required for this verification. The add-in then
  stopped with an empty `cleanup_errors` list.
- The 11:47 Stage 8 log records a new session after restart, a settled
  `test-pcb` context, another successful RATSNEST action, and a clean stop.
- 2026-12-06: the live rejection probe against Fusion returned the expected
  results: authenticated state `200`, invalid token `401`, wrong protocol
  `426`, Origin `403`, wrong Host `403`, malformed action `400`, and stale
  generation `409` with status `rejected`. The stale action was not dispatched.
- 2026-12-06: after stopping the add-in, the standalone client's `state`
  request failed with connection refused on `127.0.0.1:47653`, as expected.
- 2026-12-06: re-enabling the add-in after that refusal restored a successful
  standalone `state` response, confirming the stop/restart connection cycle.

These results verify the Stage 8 proof of concept on Fusion 2707.1.23,
Windows 11, and Python 3.14.7. They do not establish support for other builds
or platforms, nor production or unattended use.
