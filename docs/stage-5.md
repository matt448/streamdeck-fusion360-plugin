# Stage 5 - capability decision

Status: **Complete: evidence reviewed and integration decisions recorded**

## Scope and evidence standard

This is a decision record, not an implementation of networking, profiles, or
production actions. Earlier stages establish the tested scope; completing a
stage does not establish every related feature.

All installed API results below use **Fusion 2707.1.23 on Windows 11
(10.0.26200)**, with embedded Python 3.14.7 recorded in Stage 0. In the matrix,
**E** denotes this build/OS, not compatibility with other releases or platforms.
Manual observations made during these experiments are distinguished from
logged API results. The Electronics API is preview.

- **Verified:** reproducible real-Fusion evidence for the stated operation.
- **Tested-but-limited:** real-Fusion evidence exists, but the capability has
  material scope, lifecycle, interaction, or output limitations.
- **Unverified:** no tested API signature/result for the requested feature.
  Related UI behavior and simulated tests do not promote it.

Promotion means eligibility for a later guarded prototype, not permission to
ship a general production action. No feature has been tested end-to-end with
REST, WebSocket, or Stream Deck hardware.

## Capability matrix

| Feature / user intent | Active context required | API / command route | Exact tested signature / string | Build / fixture | Result and evidence | Risk / limitation | Status | Integration decision |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Schematic/PCB detection: choose context-appropriate controls | Active Schematic or Board; fresh product | Application active product and Electronics casts | `app.activeProduct`; `adsk.electron.Schematic.cast(product)`; `adsk.electron.Board.cast(product)` via `collect_snapshot(app, electronics, fusion)` | E / test-schematic, test-pcb | Correct schematic and pcb classification, no errors; [Stage 1](stage-1.md) | Activation callbacks may expose the old product; null/ambiguous states only simulated; not a sketch detector | Verified for stable fixtures; transition use tested-but-limited | Eligible as a context foundation with settled-state gating |
| Mechanical detection: select modeling controls | Active Design product | Fusion Design cast | `adsk.fusion.Design.cast(product)` via the same snapshot helper | E / test-mechanical-part | mechanical_design with no Electronics matches; [Stage 1](stage-1.md) | Does not identify active sketch editing; CAM remains unknown | Verified for the fixture | Eligible as a product classifier, not a sketch-mode classifier |
| Workspace/document observation: adapt after transitions | Running observer, supported workspace/product pair | Workspace/document events; bounded custom-event recheck | Eight named pre/post events; `app.documentClosing`; `app.fireCustomEvent(event_id, payload)`; fresh snapshots | E / all three fixtures, Design/Manufacture, Render | Settling, timeout/recovery, supersession, closure errors, stop/restart observed; [Stage 2](stage-2.md) | Build-specific mappings; queue return is False despite delivery; callbacks can lag; remaining stale/null/cap cases unverified | Tested-but-limited | Eligible as a lifecycle foundation; not action dispatch or profile switching |
| DISPLAY ALL: restore visible board layers | Valid active Board; explicitly authorized disposable PCB | Electronics command batch | `board.createCommandInput()`; `input.add("DISPLAY ALL;")`; `board.executeCommands(input)` | E / test-pcb | Hidden ct Top restored; status 0; success true; cancel prevented RATSNEST; [Stage 3](stage-3.md) | Changes visibility, not active-layer selection or Show Fill; successful batch not auto-undone | Verified for the tested visibility change | Eligible fixed-command prototype with context/authorization guards |
| RATSNEST: invoke native airwire/polygon calculation | Valid active Board; explicitly authorized disposable PCB | Same Electronics command-batch route | `input.add("RATSNEST;")`; `board.executeCommands(input)` | E / test-pcb | Success true, status 0; UI reported 4, 3, then Nothing to do as fixture routing changed; matching manual behavior; [Stage 3](stage-3.md) | No numeric count returned; polygon calculation not independently demonstrated; does not route traces | Tested-but-limited | Eligible fixed-command prototype; no count/polygon-state claims |
| UPDATE: refresh components from libraries | Valid Board; both PCB and linked schematic authorized as disposable; tested library revision | Same Electronics command-batch route | `input.add("UPDATE;")`; `board.executeCommands(input)` | E / test-pcb, disposable single-library connector footprint | No-op and actual TEST to TEST2 update succeeded, status 0; Fusion reported both documents modified; [Stage 4](stage-4.md) | Can modify both documents; ambiguous libraries or mapping may prompt; missing libraries can be skipped; failed-batch rollback untested | Tested-but-limited | Retain as an explicitly supervised experimental action; hold unattended deployment |
| DRC: run board rules check and report violations | PCB editor | Manual Fusion DRC only; API automation not tested | No API signature or fully specified command string tested | Manual check during E session / test-pcb | User reports no messages after UPDATE; [Stage 4](stage-4.md) | No machine-readable violations, execution policy, or error path validated | Unverified as an integration capability | Unavailable until a separate API experiment |
| ERC: run schematic rules check | Schematic editor | Manual Fusion ERC only; API automation not tested | No API signature or fully specified command string tested | Manual check during E session / linked disposable schematic | User reports no messages after UPDATE; [Stage 4](stage-4.md) | Manual clean result is not automated ERC support or complete electrical correctness | Unverified as an integration capability | Unavailable until a separate API experiment |
| Active layer: display/select current routing layer | PCB editor | No read/set route tested | None tested | None for this feature | DISPLAY ALL and manual ct Top visibility are related observations only; [Stage 3](stage-3.md) | Visible layers are not the active layer | Unverified | Unavailable; no speculative getter/setter |
| Airwire count: render a numeric remaining-connection value | Valid Board | UI feedback observed; no structured count API tested | None for a count read; RATSNEST invocation tested separately | E / test-pcb for UI feedback only | 4/3/Nothing to do notifications; batch/per-command messages empty; [Stage 3](stage-3.md) | Empty messages do not mean zero; localized UI text is not a stable protocol | Unverified as a numeric data capability | Unavailable; do not parse notifications or fabricate a count |
| Polygon state: show calculated/filled status | Valid Board and signal polygon | Manual properties/visibility observation only | No state read/set API tested; manual `RIPUP @;` observed | E / test-pcb, GND polygon | RIPUP unchecked Show Fill; enabling it immediately restored visible fill; [Stage 3](stage-3.md) | Display visibility does not prove calculation state; RATSNEST did not restore Show Fill | Unverified as a data capability | Unavailable; no inferred filled/calculated flag |
| Workspace/profile changes: switch Fusion workspace or Stream Deck profile | Known compatible context; packaged profiles for eventual Stream Deck use | Manual Fusion switching observed; no programmatic switching or Stream Deck SDK route tested | None tested for switching | E / fixture and Design/Manufacture transitions for observation only | Context observation exists; no profile was packaged or switched; [Stage 2](stage-2.md) | Observing a workspace event is not switching support; no hardware/profile failure path | Unverified as an action | Hold both switching actions; context events may inform later profile design |
| Sketch, Library, Electronics-project detection: distinguish additional modes | Appropriate active editing context | Design/Library/EcadDesign casts implemented; no tested sketch signal | No verified signature for these feature scopes | None for these scopes; E sketch event observation only | Library/EcadDesign types importable; sketch create/finish added no observed workspace/document events; [Stages 0](stage-0.md), [1](stage-1.md), [2](stage-2.md) | Type availability is not classifier validation; Design alone is not sketch state | Unverified | Report unknown/unavailable; do not extend mappings by guesswork |

## Traceable installed evidence

The stage notes retain the chronology, screenshots described by the user, and
log details. Original logs are local under the system temporary directory's
`FusionDeck/logs`, not committed or copied into this decision record.

| Evidence | Representative logs / observation | What it establishes |
| --- | --- | --- |
| [Stage 0](stage-0.md) | stage-0-20261205T144412765649Z.log; stage-0-20261205T145216077318Z.log | Runtime/API presence and visible, logged intentional failure |
| [Stage 1](stage-1.md) | stage-1-20261205T151607234553Z.json; stage-1-20261205T151628679531Z.json; stage-1-20261205T151617814310Z.json | Mechanical, schematic, and PCB cast-based snapshots |
| [Stage 2](stage-2.md) | stage-2-scheduling-20261205T155617351512Z.jsonl; stage-2-20261205T160018316620Z.jsonl; stage-2-20261205T173353852927Z.jsonl; stage-2-20261205T174132910132Z.jsonl; stage-2-20261205T174812556800Z.jsonl | Main-thread delivery, settlement, timeout, closure failure/recovery, and pending-timer stop/restart |
| [Stage 3](stage-3.md) | stage-3-20261205T181128015993Z.json; stage-3-20261205T182051248630Z.json; stage-3-20261205T183324179180Z.json; stage-3-20261206T025720506766Z.json | RATSNEST execution/feedback and DISPLAY visibility/cancellation |
| [Stage 4](stage-4.md) | stage-4-20261206T031159521419Z.json; stage-4-20261206T031922582690Z.json; user-reported DRC/ERC results | UPDATE no-op and known cosmetic footprint change; reported clean manual checks |

## Failure behavior required before later integration

These are requirements for later adapters, not invented endpoints or protocol
schemas. The experiments log results locally; no Stream Deck error transport
exists yet.

1. **Unknown, transitioning, stale, closed, or invalid context:** leave actions
   unavailable. Never act on the previous Board reference. Require a fresh
   valid Board and compatible workspace at dispatch, not just a cached
   classifier or an activation event. Do not auto-switch documents to make an
   action succeed.
2. **Scheduling timeout, exception, or cancellation:** retain the distinct
   settled/timed_out/failed/superseded outcome and transition identity. Await
   actual guarded main-thread callback delivery within finite limits; neither
   true nor false queue return establishes execution. Stage 2 keeps
   `actions_available` false even after settlement.
3. **Command refusal/cancellation:** communicate which commands, if any,
   executed. Stage 3's wrong fixture confirmation refused all execution in
   Fusion; cancellation at the later prompt left DISPLAY executed but did not
   run RATSNEST. Other invalid-context and UPDATE cancellation cases currently
   have simulated-test evidence.
4. **Batch exception, failed command, warning, or incomplete result:** preserve
   the input, success, rolledBack, startedCommandCount, every per-command
   status/message, batch messages, and traceback. Do not collapse warnings
   into a clean success or infer rollback from the configured policy.
   Successful batches are not automatically undone. Failed command/rollback
   handling is simulated, not validated against a failing Fusion batch.
5. **Unexpected UPDATE interaction:** do not suppress dialogs or guess mappings.
   Abort unattended use and require explicit local review; do not claim that
   canceling a dialog restored earlier changes. Existing scripts rely on the
   user to recognize/cancel unexpected dialogs, so a reliably communicable
   unattended failure path is not yet established.
6. **Unsupported data/action:** return unavailable/unknown in the future
   capability reporting mechanism, not a success-shaped placeholder.
   API success does not provide airwire counts, polygon state, active layer,
   DRC/ERC results, or proof that every library was found.

## Next-phase boundary

Eligible next work is a language-neutral, versioned contract design limited to
the context foundation and the eligible fixed commands above. Carry UPDATE's
supervised-only status and all unverified features into capability reporting.
Define request identity, result/error shapes, context/transition state, and
capability status before implementing transport. Do not create endpoints for
unproven actions or start TypeScript/profile work as part of Stage 5.

The context recheck experiment verified main-thread snapshots, **not command
execution scheduled from a network request**. That dispatch path still needs a
bounded Fusion-controlled execution test, including document changes between
request and execution, before a REST/WebSocket adapter can call Autodesk APIs.
Workspace/product compatibility alone cannot identify the intended document
among two documents of the same type. [Stage 6](stage-6.md) investigates an
identity-aware follow-up; until verified, Stage 2 settlement is not sufficient
to enable document-sensitive actions or profiles.

For future dispatch, document activation/deactivation/closure notifications
must invalidate the current transition generation and cancel every queued,
not-yet-started command, even when the destination identity is unknown. Queued
callbacks must recheck their captured generation before execution. This
cancellation barrier prevents a request queued for one document from running
after a switch; it does not cancel an already executing command or establish
which Board an API reference belongs to. Keep actions unavailable until a
fresh, compatible context is settled.

Release gates remain: compatibility beyond the tested build/OS, real command
failure/rollback behavior, unattended UPDATE interaction, no-document state,
already-queued callbacks after cancellation, and end-to-end transport/hardware
behavior. None blocks recording the Stage 5 decision; none is silently promoted.

No new runtime code or dependencies are introduced. Existing simulated tests
support implementation checks only; Stage 5 adds no behavioral tests.
