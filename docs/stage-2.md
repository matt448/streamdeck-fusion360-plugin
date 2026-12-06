# Stage 2 - workspace and document event observation

Status: **Completed for the tested event, settling, timeout, and cancellation scenarios**

## Run

1. Open the supplied fixtures, with the mechanical fixture active.
2. In Fusion's **Scripts and Add-Ins**, choose **Script or add-in from device**
   and add [Stage2Events.py](../fusion-addin/stage2/Stage2Events/Stage2Events.py).
   This is an **add-in**, not a one-shot script. Leave **Run on Startup** off.
3. Start it using the Run control. Note the `stage-2-*.jsonl` path shown.
4. Close the dialog and, one action at a time, test:
   - Mechanical to schematic (mechanical-to-Electronics).
   - Schematic to PCB.
   - PCB back to mechanical (document switching).
   - A different workspace within the mechanical document, then back.
   - Closing an active disposable document. Save anything you need first;
     the observer does not save, close, or modify documents itself.
5. Note your action order. Stop the add-in through Scripts and Add-Ins after
   the last action, then share the log and any deviations from this sequence.
6. Restart and stop once more to check for duplicate events or cleanup problems.

The add-in loads the existing Stage 1 snapshot script from its repository
location; keep both stage folders in place. No external Python packages,
networking, command dispatch, or Stream Deck code are involved.

## Log and limitations

Logs are saved under the system temporary directory's `FusionDeck/logs/`.
Each line is a JSON record. `started` and `stopped` mark the session;
`event` records include the event name, a monotonically increasing sequence
number, UTC timestamp, and a freshly read Stage 1 snapshot. Pre/post events
may expose different or missing active state. Sequence numbers reflect callback
observation order, not an assumed Fusion event order.

Snapshot failures retain the event name and traceback in the record. Cast
errors remain in the snapshot and classification is conservative. Event log
failures are reported through Fusion's log and Python stderr. No modal dialogs
are shown from event callbacks, to avoid interfering with the transition.
Startup and stop failures are shown explicitly. Failed removals retain strong
handler references and are reported rather than silently claiming cleanup.

## Observed event order

Fusion build / OS: **2707.1.23 / Windows 11 (10.0.26200)**

Evidence: `stage-2-20261205T152800652960Z.jsonl`, captured on 2026-12-05
from 15:28:00 to 15:28:42 UTC. The user confirmed this action order:
mechanical to schematic, schematic to PCB, PCB to mechanical, then closing
the active mechanical fixture. No second start/stop run was performed.

All four transitions produced this observed eight-event order:

1. `workspacePreDeactivate`
2. `workspaceDeactivated`
3. `documentDeactivating`
4. `documentDeactivated`
5. `documentActivating`
6. `documentActivated`
7. `workspacePreActivate`
8. `workspaceActivated`

| Action | Observed event sequence | Context during pre/post events | Errors / evidence |
| --- | --- | --- | --- |
| Mechanical to schematic | Eight-event order above; records 2-9 | Product/document remained mechanical throughout; workspace changed to SchEditorEnvironement at documentActivating | No errors |
| Schematic to PCB | Eight-event order above; records 10-17 | Workspace deactivation snapshots were schematic; document events and workspace activation snapshots reported mechanical; workspace changed to BoardLayoutEnvironement at documentActivating | No errors |
| PCB to mechanical | Eight-event order above; records 18-25 | Workspace deactivation snapshots were PCB; remaining snapshots were mechanical; workspace changed to FusionSolidEnvironment at documentActivating | No errors |
| Workspace change and return within one document | Four workspace events per direction; third-run records 2-5 and 6-9 | Product lagged the workspace change in both directions | No errors; details below |
| Closing active mechanical document | Eight-event order above; records 26-33 | All snapshots still reported mechanical; workspace changed to SchEditorEnvironement at documentActivating | No errors; closure identified from user action report, not a documentClosed event |
| Stop / restart cleanup | First run stopped at record 34; repeat run stopped at record 26 | Both cleanup_errors lists empty | Restart observed in repeat run below; no duplicate notifications observed |

There were 32 event records, plus started/stopped records, with no snapshot,
cast, or cleanup errors. All eight registered event types were observed.

### Repeat run and sketch experiment

Evidence: `stage-2-20261205T153400423677Z.jsonl`, captured on the same build
and OS from 15:34:00 to 15:35:11 UTC on 2026-12-05. The user repeated
mechanical to schematic to PCB to mechanical, then created and finished a sketch
in the mechanical fixture.

The three document transitions produced 24 event records (2-25), repeating
the first run's eight-event order and the same stale mechanical-product
snapshots during activation. No additional workspace or document events
were recorded for creating or finishing the sketch. This observer therefore
does not establish sketch-edit state or detect its transitions.

The second session ended with `stopped` at record 26 and an empty cleanup
error list. No snapshot or cast errors occurred. A new session after the first
stop produced one eight-event sequence per tested transition, with no duplicate
notifications observed. This supports cleanup/restart for the tested runs,
not a guarantee for all possible lifecycles.

### Same-document workspace switch

Evidence: `stage-2-20261205T153812942586Z.jsonl`, captured on the same build
and OS from 15:38:12 to 15:38:43 UTC on 2026-12-05. The user switched
Design to Manufacture to Design in `test-mechanical-part`, then stopped.

Both directions produced only:
`workspacePreDeactivate` -> `workspaceDeactivated` ->
`workspacePreActivate` -> `workspaceActivated`.
No document events occurred. There were eight event records and a clean stop
at record 10, with no snapshot, cast, or cleanup errors.

| Direction | Records | Deactivation snapshot | Activation snapshot |
| --- | --- | --- | --- |
| Design to Manufacture | 2-5 | FusionSolidEnvironment / adsk::fusion::Design / mechanical_design | CAMEnvironment / adsk::fusion::Design / mechanical_design |
| Manufacture to Design | 6-9 | CAMEnvironment / adsk::cam::CAM / unknown | FusionSolidEnvironment / adsk::cam::CAM / unknown |

The CAM product was observed during deactivation, but not yet during the
preceding activation. Returning to Design still exposed CAM during activation.
`unknown` is intentional for CAM; no CAM classifier was implemented.

Important finding: even `documentActivated` and `workspaceActivated` snapshots
could still expose the old mechanical document/product while the workspace ID
already belonged to Electronics. The schematic and PCB contexts appeared in
the next transition's workspace deactivation snapshots. Do not treat a post-
activation callback as proof that activeProduct is already the target product.
This is installed behavior, not a snapshot exception or a reason to infer
classification from workspace labels. No delayed-resampling or profile-switch
timing strategy has been tested.

The original event-observation exit criterion is met: the installed-build event-order table covers
the required document transitions, active-document closure, and same-document
workspace switching. Cleanup and restart were observed without errors or
duplicate notifications. No-document behavior and settled-context/profile-switch
timing remain unverified in Fusion. Creating a sketch is not evidence of a
workspace switch. Event order must not be assumed stable across other runs,
builds, or locales.

## Required follow-up: bounded settled-context recheck

Status: **Verified for the tested transitions, timeout/recovery, closure errors, and cancellation paths**

The expanded Stage 2 requirement is to investigate whether delayed, bounded
rechecks can establish settled context after activation. The updated add-in
preserves immediate event snapshots and also logs delayed recheck attempts and
outcomes. The preceding logs are from the event-only version.

### Implemented experiment

Autodesk documents [Application.fireCustomEvent](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Application_fireCustomEvent.htm)
as a worker-safe call that queues a custom event for the main thread when Fusion
is idle. Timer threads only call this documented queueing API, or perform
Python-only timeout/cancellation/logging work; they never read Fusion state or
call Fusion's logging API. The custom event handler checks its thread identity
against the thread that started the add-in before reading a snapshot.
`recheck_attempt` records log both thread IDs so installed behavior can be checked.
The focused diagnostic verified main-thread callback delivery on this build
despite `fireCustomEvent` returning `False`. Settled-context rechecks with the
updated observer still need a real Fusion run.

Each `documentActivated` or `workspaceActivated` event starts a uniquely
identified delayed check, even if its immediate snapshot appears compatible:
that snapshot alone is not proof of settled state. Other transition events and
the added `documentClosing` handler supersede pending work. The original eight
handlers remain; closure is now logged explicitly as an additional event.
Stop cancels timers, invalidates pending IDs, removes handlers, and unregisters
the session's custom event. Queued events with stale IDs are ignored.

Experimental limits (not validated timing guarantees): a **100 ms** delay before
each attempt, **20 attempts** maximum, and a **2-second monotonic deadline**.
A separate Python-only watchdog terminates the attempt even if Fusion never
delivers its queued callback. Fusion may deliver callbacks later than requested;
late snapshots cannot be accepted as settled. No sleep or busy loop runs in
Fusion event handlers.

Compatibility uses the recorded workspace **id and productType**, the raw
product type, the cast-based classification, a present document, and no cast
errors. The current workspace must still match the activation's target pair.
No localized name is used. The build-specific pairs under test are:

| Workspace id / productType | Expected product / classification |
| --- | --- |
| FusionSolidEnvironment / DesignProductType | adsk::fusion::Design / mechanical_design |
| SchEditorEnvironement / ElectronSchDocProductType | adsk::electron::Schematic / schematic |
| BoardLayoutEnvironement / ElectronPcbDocProductType | adsk::electron::Board / pcb |
| CAMEnvironment / CAMProductType | adsk::cam::CAM / unknown |

The CAM row checks raw compatibility only; it adds no CAM classifier or action.
Other mappings and absent context never automatically settle. These observed
pairs are not a portable compatibility contract for other builds.

New JSONL record kinds are `recheck_started`, `recheck_queue_return`, `recheck_attempt`, and
`recheck_result`, linked by `transition_id` and `trigger_event_sequence`.
Results explicitly report `settled`, `timed_out`, `failed`, or `superseded`,
with attempt count, elapsed time, last snapshot, and reason. All actions remain
unavailable in this read-only experiment, including after a settled result.

To test the update, stop the old add-in and start it again. Repeat the document
and Design/Manufacture transitions, pausing about one second after each.
Then try rapid transitions, closing an active fixture, and stop/restart.
Share the new JSONL logs. A workspace outside the four mappings (if accessible)
can exercise timeout safely; do not modify production designs to provoke errors.
An installed-API error that cannot be reproduced safely remains unverified.

### Requirements

- Preserve the existing event records. Log delayed attempts separately and
  associate them with the transition that triggered them.
- Mark context as transitioning after activation. When workspace metadata and
  active product/casts disagree or are missing, re-read fresh state through a
  documented scheduling mechanism first verified to execute safely in Fusion.
  Do not sleep/block in event handlers or access Autodesk objects from arbitrary
  background threads.
- Establish build-tested compatibility criteria for workspace and product.
  Workspace labels alone must not determine Electronics classification.
  Unrecognized mappings remain unverified, not automatically settled.
- Set and document finite retry and elapsed-time limits. Record attempt number,
  elapsed time, workspace id/name/productType, document name, product type,
  all five casts, errors, and outcome. Use monotonic elapsed time for limits.
- End each transition explicitly as settled, timed out, failed, or superseded.
  Timeout and errors leave context unavailable, never success-shaped.
- Supersede pending attempts when a newer transition occurs; cancel them on
  document closure or stop. Never accept a stale result for a previous context.
  Verify clean restart without duplicate pending work.
- Treat actions as unavailable until context is settled. This experiment stays
  read-only: no command dispatch, networking, or profile switching.

### Validation to record

#### Opt-in stop-cancellation test

The separate [Stage2StopTest.py](../fusion-addin/stage2/Stage2StopTest/Stage2StopTest.py)
entry point loads the existing observer and uses its normal handler and stop
cleanup code. It changes only the test session's initial delay to **10 seconds**
and deadline to **15 seconds**. Subsequent retries retain the 100 ms interval
and 20-attempt cap. Normal Stage2Events runs remain at 100 ms / 2 seconds.

1. Stop Stage2Events and the scheduling diagnostic.
2. Keep the disposable mechanical fixture active in Design.
3. Add Stage2StopTest through **Script or add-in from device**, then start it.
4. Dismiss its message and stop **Stage2StopTest within 10 seconds**, without
   switching documents or workspaces.
5. Wait at least 15 seconds after stopping, then share the new `stage-2-*.jsonl`
   log. No further recheck records should appear after `stopped`.
6. Repeat once to verify restart and clean cancellation of a new pending ID.

The test starts a pending check from the startup snapshot after its message is
dismissed, so no workspace switch is needed. Its log is explicitly marked
`mode: stop_test`, with the active initial delay and deadline. Expected result:
`superseded` with reason `Add-in stopped`, zero attempts, canceled timers, and
a clean stop. If a recheck already ran, repeat; that run did not test stopping
before the initial callback. Both stop-test runs passed in Fusion; see evidence
below.

| Scenario | Required evidence | Result |
| --- | --- | --- |
| Mechanical -> schematic -> PCB -> mechanical | Event-time versus delayed snapshots, compatibility, retries, time to settle | All settled in one attempt; schematic 1.079 s, PCB 1.176 s, mechanical 0.497 s |
| Design -> Manufacture -> Design | Product catches up to workspace; CAM compatibility does not imply a new CAM classifier | Updated observer settled both directions in one attempt; 0.154 s / 0.159 s |
| Rapid successive transitions | Previous attempt superseded; only current context can settle | Document switching settled before the next transition; Render -> Design subsequently verified supersession of an actively retrying check |
| Active document closure / no document | Pending work canceled; missing context handled explicitly | documentClosing superseded Render after 13 attempts / 1.633 s; transient activeWorkspace errors logged and recovery verified. No-document null state still unverified |
| Stop and restart | No callbacks accepted after stop; no duplicate retries after restart | Both stop-test sessions used distinct pending IDs and canceled with zero attempts after 3.012 s / 3.682 s. No later log records or cleanup errors |
| Timeout / API or scheduling failure | Finite termination, explicit error/outcome, no settled state reported | Render timeout and recovery verified; closure-time activeWorkspace exceptions logged, activation recheck failed explicitly, then recovered. Delayed-snapshot exceptions and attempt cap remain simulated-test evidence only |

### First delayed-recheck run: scheduling failure

Evidence: `stage-2-20261205T155124579318Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 15:51:24-15:51:46 UTC.
This log contains Design -> Manufacture -> Design, not the three document
transitions. Both immediate activation snapshots again exposed the old product.

| Target | Trigger record | Outcome | Attempts | Elapsed seconds |
| --- | --- | --- | --- | --- |
| Manufacture | 5 | failed: Could not queue custom event | 0 | 0.1043504 |
| Design | 11 | failed: Could not queue custom event | 0 | 0.1033086 |

Both tracebacks came from the check of `Application.fireCustomEvent`'s return
value in the timer callback. The code treats any falsey return as failure;
the exact returned value/type was not logged, so it is not established whether
the value was literally `False`. No `recheck_attempt` records were produced.
Both outcomes left context unavailable and actions disabled. Record 14 reports
a clean stop with an empty cleanup error list.

This run verified the original handling of a falsey queue return, not actual
non-delivery or successful context settling. The diagnostic below subsequently
distinguished the return value from callback delivery and supplied the evidence
for changing the observer's return-value handling.

### Focused scheduling diagnostic

Status: **Verified callback delivery and return-value discrepancy on Fusion 2707.1.23**

Keep the Stage2Events observer stopped. Add
[Stage2SchedulingDiagnostic.py](../fusion-addin/stage2/Stage2SchedulingDiagnostic/Stage2SchedulingDiagnostic.py)
through **Script or add-in from device**, then start it. Close its message and
Scripts and Add-Ins, wait five seconds without switching documents, then stop
the diagnostic. It saves `stage-2-scheduling-*.jsonl` under `FusionDeck/logs/`.

This add-in registers its own custom event and queues one probe from the thread
that started the add-in and one from a timer thread. It logs the exact return
value (`repr`), type, truthiness, and caller thread ID. Callback records include
the payload, callback count, elapsed time, and callback/main thread IDs.
A three-second observation-window summary and the stop record report returns
and delivery counts separately. Callbacks arriving after the observation window
are still recorded until stop; absence in that window is not proof of permanent
non-delivery. Elapsed time includes any time spent dismissing the startup dialog.

Unlike the observer, the diagnostic keeps observing after a falsey queue return,
solely to determine whether callback delivery contradicts that return value.
It logs falsey returns explicitly and never interprets them as success. It reads
no product, document, workspace, or design data and changes nothing in designs.
The diagnostic does not itself run settled-context checks.

Evidence: `stage-2-scheduling-20261205T155617351512Z.jsonl`, Fusion
2707.1.23 on Windows 11 (10.0.26200), 2026-12-05 15:56:17-15:56:35 UTC.

| Caller | Queue return / type | Caller thread | Callback thread | Delivery count | Elapsed from call |
| --- | --- | --- | --- | --- | --- |
| Main thread | False / bool | 65220 | 65220 | 1 | 1.9949941 s (includes startup dialog) |
| Timer thread | False / bool | 66344 | 65220 | 1 | 0.0073840 s |

Both callbacks reached the thread that started the add-in. Stop reported no
cleanup errors. This contradicts the documented return-value meaning for this
tested build; it is not evidence that a false return guarantees delivery.

The observer now logs the exact queue return and continues waiting within its
existing deadline after a falsey return. Actual main-thread callback delivery,
a fresh compatible snapshot, and the time limit remain required before any
`settled` result. No callback still leads to timeout; queue exceptions still
fail explicitly. A falsey return is warned about, not converted into a successful
queue result.

### Updated observer: Design/Manufacture settling

Evidence: `stage-2-20261205T155828762701Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 15:58:28-15:58:50 UTC.
This run contains Design -> Manufacture -> Design only.

| Target | Immediate activation product | Delayed product | Attempts | Time to settled result |
| --- | --- | --- | --- | --- |
| Manufacture | adsk::fusion::Design | adsk::cam::CAM | 1 | 0.1536457 s |
| Design | adsk::cam::CAM | adsk::fusion::Design | 1 | 0.1587646 s |

Both callbacks executed on the add-in's main thread (65220), after timer-thread
queue calls returned `False`. Workspace/product compatibility was confirmed
from fresh snapshots with no cast errors. CAM remained classified as `unknown`,
as intended; Design was `mechanical_design`. Stop at record 18 reported no
cleanup errors. No actions were enabled.

This verifies delayed compatibility for these two workspace transitions, not
the schematic/PCB document transitions, rapid supersession, pending-work
cancellation on closure/stop, or timeout behavior. Those installed-Fusion
checks remain pending.

### Updated observer: document-transition settling

Evidence: `stage-2-20261205T160018316620Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 16:00:18-16:00:41 UTC.

| Target document | Activation product | Delayed classification | Attempts | Time to settled result | Result record |
| --- | --- | --- | --- | --- | --- |
| test-schematic | adsk::fusion::Design | schematic | 1 | 1.0785778 s | 15 |
| test-pcb | adsk::fusion::Design | pcb | 1 | 1.1759987 s | 29 |
| test-mechanical-part | adsk::fusion::Design | mechanical_design | 1 | 0.4968323 s | 43 |

Each documentActivated check was superseded by the following
workspacePreActivate event before attempting a snapshot (records 9, 23, 37).
The final workspaceActivated checks all delivered on the main thread (65220)
and settled from fresh matching product/cast results. All three queue calls
returned `False`. No snapshot/cast errors or timeouts occurred; stop at record
44 reported no cleanup errors.

The first recheck was delivered later than the nominal 100 ms timer delay,
particularly for Electronics documents. These are observed delivery/settling
times, not measurements of the earliest instant the product became ready.
This run verifies supersession within a document/workspace transition, not
rapid user-driven transitions, closing with work pending, or timeout behavior.

### Fast user-driven document switching

Evidence: `stage-2-20261205T160305733088Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 16:03:05-16:03:17 UTC.
The user switched mechanical -> schematic -> PCB -> mechanical as quickly
as the UI permitted.

All three workspace-activation checks settled in one attempt: schematic
1.0942836 s, PCB 1.2519677 s, mechanical 0.4986346 s. Callbacks executed
on main thread 65220, with no snapshot/cast errors and a clean stop at record 44.
Document-activation checks were superseded by workspacePreActivate as before.

The schematic check settled about 0.08 s before the next transition started;
the PCB check settled about 0.31 s before the return to mechanical started.
Thus intermediate settled results were valid for their then-current contexts,
not stale results arriving after a newer transition. Fast switching was tested,
but cancellation of a pending workspace recheck by a different user-driven
document transition remains unverified in Fusion. Do not report that only the
final context settled or that cross-transition pending overlap was exercised.

### Unmapped-workspace timeout and recovery

Evidence: `stage-2-20261205T173353852927Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 17:33:53-17:34:40 UTC.
The user switched Design -> Render, waited, then returned to Design to stop
the add-in because Scripts and Add-Ins was not available in the Render menu.

Render's workspace ID was `FusionRenderEnvironment`. All 17 delayed snapshots
reported `adsk::fusion::Design` / `mechanical_design`, without cast errors.
Render is deliberately absent from the compatibility table, so a stable product
alone did not cause a settled result. All callbacks ran on main thread 65220.

At record 41 the watchdog reported `timed_out` after 2.0027112 s, with 17
attempts, `context_state: unavailable`, and `actions_available: false`.
The elapsed-time deadline, not the 20-attempt limit, ended this check.
This is a timeout due to unrecognized compatibility, not an API exception or
proof that Fusion failed to become idle; the watchdog's generic reason does
not distinguish those cases.

Returning to Design recovered normally: one attempt, `mechanical_design`,
and `settled` after 0.1771029 s at record 49. Stop at record 50 had no cleanup
errors. No snapshot/cast errors occurred. This verifies timeout and subsequent
recovery; it does not exercise stop or document closure with a recheck pending.

### Pending recheck superseded by a workspace transition

Evidence: `stage-2-20261205T173822607447Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 17:38:22-17:38:38 UTC.
The user switched Design -> Render -> Design before Render's deadline.

Render's check made 15 attempts before workspacePreDeactivate superseded it
at record 37 after 1.7430318 s. It reported `superseded`, not `timed_out` or
`settled`, and left context unavailable. No later attempts or terminal results
for that transition ID appeared in the log.

The new Design check settled in one attempt after 0.1494132 s at record 45.
All 16 callback attempts ran on main thread 65220, with no snapshot/cast errors.
Stop at record 46 reported no cleanup errors. This verifies cancellation of
actively retrying work by a newer workspace transition and correct recovery.
It does not establish cancellation specifically on document closure or stop,
or delivery of an already-queued callback after cancellation.

### Pending recheck canceled by document closure

Evidence: `stage-2-20261205T174132910132Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 17:41:32-17:41:43 UTC.
The user switched the disposable mechanical fixture to Render and closed it
while the check was pending.

At record 34, `documentClosing` superseded Render's check after 13 attempts
and 1.6327270 s. No later attempts or results for that transition ID were
recorded. This verifies closure-triggered cancellation, not just a workspace
transition.

During closure, `activeWorkspace` raised
`RuntimeError: 2 : InternalValidationError : pCurrentSession` in the
documentDeactivated, documentActivating, and documentActivated snapshots
(records 40-42). All errors and tracebacks were logged. The documentActivated
check ended explicitly as `failed` without attempts at record 44; no settled
state was inferred from the missing snapshot.

After another open mechanical document became active, a workspaceActivated
check was superseded by a newer documentActivated event. Its replacement
settled in one attempt after 0.2296259 s at record 53. All 14 delayed snapshots
ran on main thread 65220. Stop at record 54 reported no cleanup errors.

This verifies handling and recovery from actual closure-time API errors.
It does not establish the no-document/null-state path or cancellation on stop
while work is pending. The closure sequence differs from the earlier
document-switch runs; retain the actual event order rather than assuming one
activation pattern.

### Pending recheck canceled by add-in stop

Evidence: `stage-2-20261205T174634195968Z.jsonl`, Fusion 2707.1.23 on
Windows 11 (10.0.26200), 2026-12-05 17:46:34-17:46:38 UTC.
This was the opt-in stop-test mode, with a 10-second initial delay and
15-second deadline.

The pending check ended at record 3 as `superseded`, reason `Add-in stopped`,
after 3.0119027 s and zero attempts. The observer reported `unavailable` with
actions disabled; record 4 reports `stopped` with no cleanup errors. No queue,
attempt, timeout, or settled records followed stop when the log was inspected
more than 15 seconds later.

This verifies cancellation of the initial pending timer and deadline watchdog
on stop. It does not exercise a custom event already queued before stopping.

Repeat evidence: `stage-2-20261205T174812556800Z.jsonl`, same build/OS,
2026-12-05 17:48:12-17:48:17 UTC. The restarted test used a different pending
transition ID and again ended as `superseded`, reason `Add-in stopped`, with
zero attempts after 3.6822916 s. Both sessions ended with four records and empty
cleanup error lists. No later records appeared when inspected more than 15
seconds after the second stop. This verifies restart and pending-timer
cancellation for the opt-in test, without duplicate work observed.

Record Fusion build, OS, scheduling API and tested execution path, retry limits,
timing, results, and log evidence for every finding. Distinguish simulated tests
from real Fusion runs and retain any untested behavior as unverified.

Unit tests use simulated Fusion events, a controlled clock, and inert timers
to exercise retries, deadline/attempt limits, late callbacks, missing/unknown
compatibility, failures, supersession, closure, and stop/restart. They do not
verify actual Fusion scheduling or settling time.

The expanded Stage 2 is complete for the recorded scenarios: event order,
main-thread delayed rechecks, workspace/product compatibility, elapsed-time
timeout/recovery, supersession by newer transitions and documentClosing,
closure-time API error handling, and pending-timer cancellation on stop/restart.
The custom-event return-value discrepancy is documented and handled without
treating queue returns as proof of delivery.

Remaining limitations: stale custom-event delivery after cancellation,
no-document/null state, termination specifically at the 20-attempt cap, and
delayed-snapshot exceptions remain unverified in Fusion (covered only by
simulated tests). Stop cancellation used opt-in timing and stopped before
queueing. These findings are specific to Fusion 2707.1.23 on the tested OS;
they are not a general compatibility guarantee.

## Shared-engine follow-up

[Stage 6](stage-6.md) uses this engine with an optional identity/sketch observer.
Default Stage 2 behavior and timing remain unchanged. The recorded Stage 2
workspace/product checks alone cannot distinguish two documents of the same
type; do not use them as proof of document identity for later dispatch.
Stage 6's new identity checks require their own installed-Fusion validation.
