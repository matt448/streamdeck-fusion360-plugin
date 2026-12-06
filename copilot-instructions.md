# Fusion Deck — Copilot Instructions

## Project purpose and current scope

Fusion Deck is a single-repository project for a native, context-aware bridge between Autodesk Fusion and an Elgato Stream Deck MK.2. The eventual user experience is that Stream Deck controls and displays adapt to the active Fusion context (for example, PCB layout, schematic, 3D modeling, or sketching).

The two eventual runtime components are deliberately separate:

- A **Fusion add-in** in Python, responsible for all Autodesk API access and for reporting Fusion state.
- A **Stream Deck plugin** in TypeScript/Node.js, responsible for Stream Deck actions, button images, and profile switching.

The intended integration design is local-only: a REST API for requested actions and a WebSocket connection for state/events. That architecture is **not** in scope yet. Do not implement either plugin, networking, packaging, profiles, or Stream Deck actions until the staged Fusion API proof of concept below has been validated on a real Fusion installation.

## Intended monorepo layout

Treat this as the target layout; create only the smallest portion needed by an explicitly requested task.

```text
fusion-deck/
├── README.md
├── fusion-addin/                 # Later: Python Fusion add-in
│   ├── FusionDeck.py
│   ├── FusionDeck.manifest
│   ├── fusion/                   # Fusion-facing adapters only
│   └── tests/
├── streamdeck-plugin/            # Later: TypeScript Stream Deck plugin
│   ├── src/
│   ├── assets/
│   └── profiles/
├── protocol/                     # Later: versioned REST/WebSocket contracts
│   ├── openapi.yaml
│   ├── asyncapi.yaml
│   └── schemas/
├── docs/                         # Findings, architecture, install and development notes
├── tools/                        # Local developer helpers
├── tests/                        # Cross-component fixtures/tests, if needed
└── .github/
    ├── copilot-instructions.md
    └── workflows/                # Later: independent Fusion and Stream Deck CI
```

Keep any eventual Fusion-specific imports (`adsk.core`, `adsk.fusion`, `adsk.electron`) inside the Fusion-side code. Keep Node/Stream Deck SDK imports inside `streamdeck-plugin`. Shared protocol schemas must be language-neutral. Do not make the Stream Deck side call Autodesk APIs directly.

## Engineering rules

- Favor a small, evidence-driven proof of concept over speculative abstractions.
- Separate UI/event observation, context classification, command dispatch, and transport code. Do not let network handlers call arbitrary Fusion APIs directly.
- Treat Fusion API object references as session-bound and potentially invalid after document/workspace changes; re-read current state when handling an event.
- Keep Fusion event-handler instances strongly referenced for the add-in lifetime; otherwise Python handlers can be garbage-collected.
- Log API type, workspace ID/name, document name, command string, command result, warning/error messages, and traceback. Do not hide API failures behind broad `except` blocks.
- Never assume a UI label, workspace ID, or Electronics command syntax is stable across Fusion releases or locales. Record tested Fusion build and OS with every finding.
- Do not claim an integration capability is supported merely because a related UI action exists. Mark it **verified**, **tested-but-limited**, or **unverified** with evidence.

## Autodesk API facts verified from current documentation

These signatures and capabilities are documented as of December 2026; validate them again against the installed Fusion build before relying on them in a release.

| Capability | Documented API / behavior | Status |
| --- | --- | --- |
| Read the active product | `adsk.core.Application.get().activeProduct` | Verified |
| Identify Electronics context | `adsk.electron.Board.cast(product)`, `Schematic.cast(product)`, `Library.cast(product)`, and `EcadDesign.cast(product)`; only the matching cast is non-`None` | Verified |
| Read active workspace | `app.userInterface.activeWorkspace`, then its `id`, `name`, and `productType` | Verified |
| Observe workspace transitions | `ui.workspacePreActivate`, `workspaceActivated`, `workspacePreDeactivate`, and `workspaceDeactivated` | Verified |
| Observe document lifecycle | `app.documentActivating`, `documentActivated`, `documentDeactivating`, `documentDeactivated`, `documentOpened`, `documentClosed`, and related events | Verified |
| Execute non-interactive Electronics commands | On a `Board`, `Schematic`, or `Library` (an `EcadDrawing`): `createCommandInput()`, `EcadCommandInput.add()` / `addRange()`, then `executeCommands(input)` | Verified, Electronics API is preview |
| Inspect command outcome | `EcadCommandBatchResult.success`, `rolledBack`, `commandResults`, and `messages`; configure `stopOnError` and `rollbackOnError` deliberately | Verified |
| `RATSNEST` command | Autodesk's Electronics command reference documents `RATSNEST` for shortest airwires/polygon calculation | Verified command syntax; test only on a disposable board |
| `UPDATE` command | `UPDATE;` is documented for all-library updates and tested manually and through a Board command batch; bare `UPDATE` opens library selection | Tested-but-limited: single-library cosmetic footprint update; unattended interaction and rollback behavior unverified |

Important: the Electronics API is currently documented as **preview**. The public API supports reading/navigating the ECAD model, property setters for many existing objects, and batched native Electronics commands; it is not a blanket guarantee that every interactive Electronics operation is scriptable or safe without input.

Documentation-level facts above are not installed-build verification of every context or operation. The [Stage 5 capability decision](docs/stage-5.md) records the actual tested scope and integration limits from Stages 0-4.

## Staged, independent Fusion proof of concept

Build and run the following stages manually inside Fusion before any REST/WebSocket or Stream Deck work. A temporary script or minimal add-in is acceptable for these experiments. Each stage must produce a concise result note in `docs/` before the next starts.

### Stage 0 — repeatable test setup

1. Record Fusion version/build, OS, and whether the Electronics preview API is present.
2. Prepare safe fixtures: a normal mechanical design, an Electronics schematic, and a disposable PCB board with at least one unrouted connection and (if practical) a polygon.
3. Run tests through Fusion's Scripts and Add-Ins workflow, not an ordinary system Python interpreter. The `adsk` modules are supplied by Fusion.
4. Keep the first experiment offline: no HTTP server, sockets, subprocesses, or Stream Deck SDK.

Exit criterion: an experiment can log results and failures without crashing Fusion or changing production designs.

### Stage 1 — context snapshot and classification

On demand, log a snapshot containing active workspace `id`, `name`, and `productType`; the active product object type; the result of all four Electronics casts; and the result of `adsk.fusion.Design.cast(activeProduct)` for mechanical design identification. Handle a missing active product and cast failures explicitly.

Classify conservatively:

- `Board.cast(activeProduct)` succeeded → `pcb`.
- `Schematic.cast(activeProduct)` succeeded → `schematic`.
- `Library.cast(activeProduct)` succeeded → `library`.
- `EcadDesign.cast(activeProduct)` succeeded → `ecad_design` (do not equate this automatically with PCB editor).
- `adsk.fusion.Design.cast(activeProduct)` succeeded → `mechanical_design`, provided no Electronics cast also matched. This identifies a Design product, not necessarily a particular editing mode or workspace.
- If casts fail, yield ambiguous matches, or no known type matches, report the raw workspace/product identifiers and `unknown`; do not guess.

Do not infer PCB versus schematic from a localized workspace name alone.

The supplied mechanical fixture reported `adsk::fusion::Design` in `FusionSolidEnvironment` on Fusion build 2707.1.23. The Design cast and classifier were implemented and verified alongside schematic and PCB snapshots; see `docs/stage-1.md`. No-document and additional contexts remain unverified in Fusion. For further validation, verify casts and their results rather than relying on workspace IDs alone, and record build, results, and errors in `docs/`.

Treat active sketch detection as a separate, unverified capability: a Design product alone does not establish whether a sketch is being edited. Investigate and test an appropriate documented signal before classifying sketch mode.

Exit criterion: the supplied mechanical, schematic, and PCB fixtures are correctly classified in Fusion; missing and ambiguous contexts fail safely as `unknown`. Record any untested contexts and limitations.

### Stage 2 — workspace and document event observation

Register separate, named handler classes for `workspacePreActivate`, `workspaceActivated`, `workspacePreDeactivate`, `workspaceDeactivated`, `documentActivating`, `documentActivated`, `documentDeactivating`, and `documentDeactivated`. Retain all handler objects in a module-level collection and unregister/remove them cleanly on stop.

Each handler should log its event name and immediately capture a fresh context snapshot. Do not assume that pre-activation and post-activation events expose the same active workspace/product. Test at least: mechanical-to-Electronics, schematic-to-PCB where available, switching documents, and closing an active document.

#### Required follow-up — bounded settled-context recheck

Installed-build observations show that workspace metadata can reflect the target workspace while `activeProduct` still reports the previous product, even in activation callbacks. Preserve the original event-time snapshots and test delayed rechecks as a separate experiment, not as a replacement for event observation.

- After activation, mark context as transitioning. If workspace metadata and product/cast results disagree or are missing, schedule fresh, bounded rechecks rather than continuous polling.
- First verify a documented Fusion-safe scheduling mechanism on the installed build. Do not block or sleep inside an event handler, and never read Fusion API objects from an arbitrary background thread.
- Define and record the tested workspace/product compatibility criteria; do not infer PCB or schematic classification from localized labels. An unknown workspace mapping is not proof of agreement.
- Set explicit retry and elapsed-time limits. Log each attempt, elapsed time, fresh workspace/product/cast results, and the terminal outcome: settled, timed out, failed, or superseded.
- Cancel or supersede pending work on a newer transition, document closure, or add-in stop. A stale attempt must not publish settled state for a previous context.
- Keep actions unavailable while transitioning or after a timeout/error; do not add command dispatch or profiles in this experiment.
- Test the supplied document transitions, Design-to-Manufacture-to-Design, rapid successive transitions, closure, stop/restart, and timeout/error behavior. Record build, OS, timing, retries, and limitations in `docs/stage-2.md`. Mark cases not reproducible in Fusion as unverified rather than treating simulated tests as installed-API evidence.

Exit criterion: produce an observed event-order table and verify a bounded, Fusion-safe settled-context recheck for the installed build, including explicit timeout/failure and stale-work cancellation behavior. Use actual observations, not assumed event order or timing, to inform later context-dependent actions and profile switching. The original event-observation results alone do not complete this expanded stage.

### Stage 3 — Electronics command batches

Only when `Board.cast(app.activeProduct)` returns a valid board, create an input using `board.createCommandInput()`. Start with an explicitly non-destructive or disposable-fixture command. Execute with `board.executeCommands(input)` and log:

- the input command strings;
- `success`, `rolledBack`, and `startedCommandCount`;
- every per-command status/message; and
- every batch-level message.

For destructive or state-changing experiments, set and document `stopOnError` and `rollbackOnError`; default rollback behavior is preferred for early experiments. Commands must include all information needed to run without interactive prompts.

Then test `RATSNEST;` on the disposable board only. Record its observed visual/data behavior and reported result. Successful documented API execution with feedback consistent with the fixture state and matching manual RATSNEST behavior is sufficient for this proof of concept; a new visible geometry change is not required. Record polygon-recalculation or other unverified effects as limitations. Manual execution is a comparison, not a substitute for the documented Electronics command-batch API.

### Stage 4 — `UPDATE` feasibility investigation

`UPDATE` is a hypothesis from the original feature list, not an established API capability. Before writing a button or endpoint for it:

1. Find the exact command and syntax in the command reference for the installed editor/build, or establish that the desired operation has another documented command/API route.
2. Run it manually in the correct editor and record whether it needs interactive selection, dialogs, or confirmation.
3. Test the fully specified string only on a disposable fixture through `executeCommands`.
4. Record success/failure, messages, side effects, and rollback behavior.

If no documented, reproducible non-interactive form is found, retain `UPDATE` as unsupported and do not create a placeholder implementation.

### Stage 5 — capability decision

Summarize each candidate feature in a capability matrix with: user intent, active context required, API/command used, exact tested signature/string, Fusion build, fixture, result, risk, and status. Candidates include RATSNEST, UPDATE, DRC, active layer, airwire count, polygon state, schematic/PCB detection, and workspace/profile changes.

Only promote a feature to later architecture after it has a reproducible real-Fusion result and a failure mode that can be communicated to the Stream Deck side.

Completed decision: [docs/stage-5.md](docs/stage-5.md). Eligible fixed-command prototypes are distinct from production or unattended support; unverified data reads and switching actions remain unavailable.

## Later phases — only after the proof of concept

1. Define versioned local contracts in `protocol/` first. Include request IDs, response/error shapes, context snapshot schema, capability reporting, and a protocol version. Do not invent endpoints without a proven Fusion-side action.
2. Add a local-loopback REST action service and a WebSocket event publisher. Serialize all Fusion API work onto a safe Fusion-controlled execution path; never invoke Fusion API objects from an arbitrary network thread. This threading approach is **unverified** until tested with the installed API.
3. Implement the Stream Deck MK.2 TypeScript plugin last. It should render unavailable features as unavailable, handle reconnects, and switch only among profiles that are packaged with the plugin. The MK.2 has 15 keys; design profiles around validated actions rather than the original aspirational list.
4. Add independent CI workflows with path filters: Fusion changes, Stream Deck changes, and shared protocol changes. Hardware/Fusion integration remains a manual test until a reliable automation approach is proven.

## Source-of-truth links

- [Fusion Electronics API introduction](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/ElectronicsIntro_UM.htm)
- [Executing Electronics commands](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/ElectronicsCommands_UM.htm)
- [Application events](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Application.htm)
- [User-interface workspace events](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_UserInterface.htm)
- [Workspace object](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Workspace.htm)
- [Electronics `RATSNEST` reference](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-CLI-R.htm)
- [Electronics `UPDATE` reference](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-CLI-U.htm#update)

When documentation conflicts with installed behavior, preserve the observation, report the discrepancy, and treat the installed behavior as the immediate compatibility constraint.
