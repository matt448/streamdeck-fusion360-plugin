# Stage 6 - reliable context identity and sketch investigation

Status: **Complete with limitations** — same-type mechanical and PCB identity
settlement, Render timeout/recovery, ordinary stop/restart, and limited sketch
entry/exit are verified in Fusion. True overlapping transitions, duplicate
`creationId`s, queued callbacks after stop, and broader lifecycle/error/sketch
cases remain unverified or partial; actions and sketch switching remain disabled.

## Instruction review and scope

Stages 6-11 keep the next work in order: prove document identity and investigate
sketch signals, then guarded dispatch/contracts, local transport, a real button,
profiles, and release checks. This stage adds no commands, network handlers,
profiles, saves, document switching, or geometry edits.

The Stage 2 compatibility check cannot distinguish two documents of the same
product type. A Stage 6 settled result requires the intended document identity,
fresh active document identity, and fresh product-parent document identity to
agree in addition to the existing workspace/product/cast checks.

## Documented API candidates

- [DocumentEventArgs.document](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_DocumentEventArgs_document.htm)
  exposes the event's document but may be null before opening or after closure.
  Capture the target from documentActivating arguments, not activeDocument.
  documentActivated must agree with that intended target; otherwise fail closed.
- [Document.creationId](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Document_creationId.htm)
  remains constant for the document's life, but copied documents can share it.
  Therefore it is accepted only when it matches exactly one valid open document
  in [Application.documents](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_Application_documents.htm).
  Missing, invalid, or ambiguous identity leaves context unavailable.
- [Board.parentDocument](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/electron_Board_parentDocument.htm)
  and [Design.parentDocument](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Design_parentDocument.htm)
  allow checking which document owns the currently exposed product. This also
  catches a new activeDocument paired with an old same-type activeProduct.
  The installed Board property failed even after casting; see the repeated PCB
  result below.
- [BoardDocument.board](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/electron_BoardDocument_board.htm)
  returns the Board belonging to that document. Autodesk's
  [Python object equality guidance](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/PythonSpecific_UM.htm)
  documents `==` for checking whether two API variables reference the same
  Fusion object and explicitly excludes Python `is`. Equality was tested as an
  ownership cross-check, but returned false in Fusion; the current PCB identity
  path relies on the documented document-to-board association instead.
- [Design.activeEditObject](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_Design_activeEditObject.htm)
  can expose a component or sketch edit target. `adsk.fusion.Sketch.cast` is
  recorded as a candidate signal, not promoted to a sketch classifier.
- [UserInterface.commandStarting](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_UserInterface_commandStarting.htm),
  [commandCreated](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_UserInterface_commandCreated.htm),
  and [commandTerminated](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/core_UserInterface_commandTerminated.htm)
  are ApplicationCommandEvents. Their raw commandId, and terminationReason
  only for termination, are logged without interpreting labels/IDs as sketch mode.

The installed Python wrapper definitions expose these properties/event types.
That and the documentation are not installed behavior verification. In
particular, the Electronics parentDocument API is preview.

## Implementation and limits

[Stage6Context.py](../fusion-addin/stage6/Stage6Context/Stage6Context.py) is an
add-in wrapper around the shared
[Stage2Events engine](../fusion-addin/stage2/Stage2Events/Stage2Events.py).
The new optional observer supplies identity enrichment and extra events;
ordinary Stage 2 runs retain their original behavior and timing.

- Log files are `FusionDeck/logs/stage-6-*.jsonl` under the system temporary
  directory. All records carry a new session_id for each start, and rechecks
  retain unique transition IDs and sequence numbers.
- Event-time snapshots remain separate from delayed attempts/results. Event
  argument errors are logged with traceback while still attempting the raw
  event-time snapshot.
- Only strings and snapshot data are retained for document identity, not
  Document/Product/Sketch references. Names are diagnostic only; Python wrapper
  identity and saved-file names are not used as identifiers.
- Every identity check freshly enumerates open documents on Fusion's main
  thread. An unusable entry prevents proving uniqueness; there is no guessed
  fallback to a name, data file, or previously known document.
- For a known classification, freshly cast activeProduct to Board, Schematic,
  Library, EcadDesign, or Design before checking ownership. For PCB, cast the
  fresh activeDocument to BoardDocument, require its Board to be valid, and
  derive the product-document identity from that BoardDocument. Do not compare
  separate Board wrappers; installed Fusion returned false in both equality
  directions even when both were valid. Missing/invalid boards and API
  exceptions remain explicit failures. Other classifications retain
  parentDocument. No failed getter triggers a success-shaped fallback.
- The initial startup check uses the current document as its explicit target.
  Later document transitions require a documentActivating target. Workspace
  and command events preserve that target, not the potentially stale current
  document. Closure/deactivation invalidates it.
- For the future dispatcher, any document activation/deactivation/closure
  event is a cancellation barrier: invalidate the current generation and
  cancel queued, not-yet-started commands without needing to know the
  destination document. Each queued callback must recheck its captured
  generation before it executes. This observer currently cancels/supersedes
  context rechecks only; it has no command queue, so command cancellation is a
  Stage 7 requirement, not an implemented or tested capability. An event cannot
  revoke a command already executing.
- Normal bounded scheduling is unchanged: 100 ms initial/retry delay,
  at most 20 attempts, 2-second monotonic deadline, and a separate Python-only
  watchdog. Timers only queue custom events or perform Python-only work.
- Stage 2's observed False queue-return discrepancy is preserved: wait for
  actual guarded main-thread callback delivery within the deadline, not a
  success-shaped interpretation of the queue return.
- Command-starting/created/terminated observations request bounded checks,
  superseding earlier pending work. The commandStarting recheck was added
  after the Stage 9 command-line focus experiment on 2026-12-06: that action
  emitted no created/terminated event, leaving context transitioning under
  the original cancellation-only behavior. This is an investigation of event
  coverage, not proof that these events notify every sketch entry/exit.
- Session-bound extra handlers and transition guards reject old callbacks
  after supersession, closure, stop, or restart. Failed handler removals retain
  the engine/reference for a cleanup retry.
- Every state keeps **actions_available false**. Sketch observations always
  keep **switching_available false**, including a successful Sketch cast.
  The top-level product classification is not changed to sketch.

Copied documents that share creationId are deliberately unavailable even if
their names differ. This is a safe limitation, not support for every copied or
reopened document. A more general identity route requires separate evidence.

## First installed test: two mechanical documents

1. Stop Stage2Events and all other observer/diagnostic/test add-ins.
2. Open two disposable mechanical Design documents. Independently created
   documents are preferable; copied documents may have duplicate creationId.
3. Register Stage6Context through **Script or add-in from device**, under
   Fusion's **Scripts and Add-Ins**. Leave Run on Startup off.
4. Start the add-in with the first mechanical document active; dismiss the
   notice and wait briefly for its startup recheck.
5. Switch to the second mechanical document, wait about three seconds, then
   switch back and wait again. Repeat once.
6. Stop Stage6Context and share the log path/result. There is no system-Python
   execution of Autodesk APIs and no external package installation.

For each settled result, compare target_document with both snapshot
document_identity.creation_id and product_document_identity.creation_id.
All must agree, with identity status unique, no snapshot errors, compatible
workspace/product, and an in-bounds current transition ID. Retain any attempts
that show the old document/product; those must not become settled results.
If identity is ambiguous or event arguments disagree, record unavailable and
the reason instead of treating a timeout/failure as test success.

## Remaining manual validation

Record the actual Fusion build, OS, action order, event argument identities,
attempts, elapsed times, terminal outcomes, errors, and log names for each case.
The previously tested build is 2707.1.23 on Windows 11; Stage 6 logs the current
build independently. The first mechanical-switch run is recorded below; other
cases remain pending or only partially exercised.

| Case | Required evidence | Installed result |
| --- | --- | --- |
| Two mechanical documents | Each settled ID is the intended document, never the prior same-type document | Verified: four switches and startup settled with matching target/active/product-parent IDs |
| Two PCB documents | Repeat with independently created disposable boards and identity from each fresh BoardDocument | Verified for startup and two switches (A → B → A); see latest run. Rapid reversals and other lifecycle cases remain pending |
| Rapid reversals | Current generation wins; preserve old attempts/cancellations; distinguish true pending overlap from already-settled transitions | Partially verified: pending rechecks were superseded and A → B → A settled correctly; B had settled 337 ms before the reverse, so overlapping document activations remain unverified |
| Duplicate names / copied creationId | Names cannot settle the wrong document; duplicate IDs explicitly unavailable | Copied-document switching verified, but source and copy had distinct IDs; duplicate-ID behavior remains unverified |
| Close active document / empty workspace | Pending work canceled, observed fallback context classified safely, and state recovers after activation | Partial: closure invalidated PCB context; later run observed a transient null event snapshot followed by settled untitled mechanical Design. No stable no-document state observed |
| Unknown workspace / timeout | Render or another unmapped workspace ends unavailable within finite limits; known context can recover | Verified: Render timed out unavailable after 2 seconds; returning to Design settled in one attempt |
| Stop/restart / queued callbacks | Clean registrations, new session ID, no old-session settled results; mark queued delivery unverified if not reproducible | Two sequential runs on the same document settled with distinct session IDs and clean stops; queued-after-stop delivery remains unverified |
| Identity/property errors | Explicit failed/unavailable result and traceback, no stale settlement; simulated cases are not installed evidence | Transient product.parentDocument errors logged, failed checks left unavailable, later recovery verified; other error paths pending |
| Sketch create/finish/edit/Finish Sketch | Raw edit type and Sketch cast at event time and delayed attempts; note commands/events and whether entry AND exit are notified | Entry/exit observed for SketchCreate and existing-sketch SketchActivate/SketchStop; other command/event coverage remains unverified |

### Switching between a source document and its copy

Evidence: `stage-6-20261206T144222680117Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**; session `9db36a3ea32e4f498171a9a2ea9304ef`.
The source `test-mechanical-part` had creationId
`f35dea33-3b3d-4128-99dc-71d795a2607c`; its copy, `test-mechanical-part Copy`,
had creationId `4ffe18cb-64d6-5b07-a0a0-e8e34117e5bc`. Startup and switches
between them settled with the intended target, active-document, and
product-parent identities matching; each settlement took one attempt. No
snapshot errors occurred, and shutdown had no cleanup errors.

The copy had a distinct creationId, so this run verifies copied-document
switching but does **not** exercise the duplicate-creationId safeguard. That
case remains unverified unless Fusion produces two simultaneously open
documents with the same creationId.

### Render workspace timeout and recovery

Evidence: `stage-6-20261206T143709011889Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**; session `c219a1c606ba4e038c20221f110cc3c1`.
Starting in Design on `test-mechanical-part`, the observer settled the
mechanical Design context in one attempt. Switching to Render produced
`FusionRenderEnvironment` with a mechanical Design product, but Render is not
in the observed workspace/product compatibility map. The recheck therefore
remained unavailable and timed out at **2.00 seconds** after **17 attempts**,
with no snapshot errors and actions unavailable. Returning to Design settled
the same document identity in **one attempt (0.14 seconds)**.

The log also contains a later two-second timeout with zero attempts while
commands were being issued to stop the add-in; that is separate from the
Render test. Shutdown completed with no cleanup errors.

Investigate sketches separately after the identity test: in a disposable
mechanical document, create a sketch, remain editing briefly, finish it, edit
an existing sketch, then click **Finish Sketch**. Report the observed UI state alongside
sketch_observation and raw command events. If entry/exit is not reliably
observed, leave sketch-specific switching unavailable; do not add continuous
polling or infer mode from Design alone.

## First mechanical-switch result

Evidence: `stage-6-20261206T035533521044Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**, approximately 03:55:33-03:56:26 UTC on 2026-12-06.
The observer saw two mechanical documents with distinct creationIds and
documentActivating/documentActivated arguments that agreed on each target.

| Settled record | Document | Attempts | Elapsed seconds | Identity result |
| --- | --- | --- | --- | --- |
| 5 | test-mechanical-part (startup) | 1 | 0.1049210 | Target = active document = product parent |
| 44 | Chuck Key Holder for Drill Press | 1 | 0.1313394 | Target = active document = product parent |
| 83 | test-mechanical-part | 1 | 0.1101940 | Target = active document = product parent |
| 122 | Chuck Key Holder for Drill Press | 1 | 0.1174113 | Target = active document = product parent |
| 161 | test-mechanical-part | 1 | 0.1197731 | Target = active document = product parent |

All five settled snapshots had unique identities, compatible Design workspace/
product classification, and no snapshot errors. No settled result accepted a
different active or product-parent ID. All five delayed attempts ran on the
startup main thread. No record enabled actions.

The run was not error-free: 24 event-time snapshots temporarily reported a
document named Library and raised `RuntimeError: 2 : InternalValidationError :
adapter` while reading product.parentDocument. Those snapshots and tracebacks
were retained. Eight activation checks failed explicitly without attempts;
later command/document events recovered to the correct mechanical target.
This is installed evidence of an additional transient API state, not support
for Library classification or a reason to weaken the identity guard.

There were 41 terminal checks: 5 settled, 8 failed, 27 superseded, and 1 timed
out. The final SelectCommand-created recheck queued a callback but made no
snapshot attempt before its watchdog timed out at 2.0016962 seconds during
the ScriptsManager/stop sequence. The precise reason for absent callback
delivery is unverified; do not infer that matching event-time identities prove
settlement. All six queue returns were False, preserving the previously
observed discrepancy. Stop reported no cleanup errors.

These observations verify the four ordinary same-type mechanical switches and
safe failure/recovery in this run, not rapid pending reversals, copied-ID
ambiguity, PCB transitions, sketch changes, or already-queued delivery after
stop/restart.

## First PCB-switch result and getter correction

Evidence: `stage-6-20261206T040127638544Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**, approximately 04:01:27-04:02:17 UTC on 2026-12-06.
The two boards were test-pcb and 2.1 inch gauge driver board. Four
documentActivating events captured distinct, unique target creationIds in
alternating order, but **no PCB context settled**.

All 30 checks failed before delayed attempts. All 64 observation snapshots
(startup plus 63 events) raised `InternalValidationError : adapter` when
reading product.parentDocument; the 30 terminal records retained those errors.
Actions stayed unavailable and stop reported no cleanup errors. This verifies
safe refusal, not functioning PCB identity settlement.

The traceback resolves to the installed generic `_core.Product__get_parentDocument`
getter. The installed Board wrapper has a separate
`_electron.Board__get_parentDocument` getter, as do the other known concrete
product types. The observer previously read the generic activeProduct without
casting it, despite the documented Board.parentDocument candidate.

The correction casts the fresh product to its classified concrete type before
the parent read. It does not replace the parent identity with activeDocument,
ignore errors, or weaken target/active/product-parent agreement. Focused mocks
reproduce the failing generic getter with a working concrete Board getter,
including an old Board parent that must not settle after activeDocument changes.
Missing and invalid concrete casts also fail explicitly.

This cast-only correction did not resolve the installed failure; the next run
is recorded below. Its passing mocks did not model the inherited property
descriptor and were not proof that the installed getter route worked.

## Repeated PCB result and documented ownership alternative

Evidence: `stage-6-20261206T040742645424Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**, approximately 04:07:42-04:08:27 UTC on 2026-12-06.
Four alternating documentActivating targets were unique, but all 30 checks
again failed before delayed attempts. All 64 observation snapshots raised the
same generic Product getter error, also retained in the 30 terminal records.
No context settled, actions remained unavailable, and stop had no cleanup errors.

The traceback now points at the updated observer line, confirming the cast
change was loaded. Inspection of the installed wrappers explains why casting
was insufficient: Product.parentDocument is a property bound to
Product._get_parentDocument, and Board inherits that descriptor without
rebinding it to Board._get_parentDocument. The public property therefore still
invokes the failing `_core.Product__get_parentDocument` getter. This is an
installed Python wrapper/documentation discrepancy, not evidence that the
separate native Board getter would succeed. Do not edit Autodesk's wrappers or
call private getters as an integration shortcut.

The experimental comparison route required two Board wrappers to compare equal
before recording ownership. Its mocks reproduced equality behavior but did not
reflect Fusion's installed result; it is superseded by the document-owned route
below. The first tests of the inherited `Product.parentDocument` route failed
both before and after concrete casting.

## Third PCB result: Board equality did not establish ownership

Evidence: `stage-6-20261206T042339594380Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**, approximately 04:23:39-04:24:05 local time on
2026-12-05. The observer saw activation targets for both `test-pcb` and
`2.1 inch gauge driver board`, each with a unique creationId.

There were **51 delayed attempts**, **16 terminal checks** (13 superseded,
3 timed out), and **no settled results**. All snapshots were free of API
exceptions, but the BoardDocument membership check returned `mismatch` for
every attempt. The active document identity matched the intended target in
the inspected attempts, yet the active Board and `BoardDocument.board`
compared unequal. Both document and Board reads passed the helper's missing/
invalid guards; the comparison result itself was false. Stop had no cleanup
errors and no record enabled actions.

This is not evidence that the user was on the wrong board: it shows only that
the documented object equality route did not prove that the active Board and
the active document's Board are the same Fusion object in this installed
preview implementation. It also means the run did not verify PCB identity-safe
settlement. Do not ignore the mismatch or declare the document identity
verified from matching document IDs alone.

The three attempted ownership strategies have therefore reached an installed
API boundary: generic Product.parentDocument throws, the inherited typed
property still calls that failing getter, and BoardDocument.board equality
returns false. Further identical transition runs will not resolve this. The
observer now captures the needed bounded diagnostics: active document and
BoardDocument object types, active/document Board object types, and equality
in both directions. Both comparisons must be true; asymmetric results remain
unavailable, and thrown comparisons are explicitly logged.

The follow-up diagnostic run with Board types and both equality directions is
recorded next. It did not establish ownership, so retain the fail-closed guard;
do not infer the active Board's document from matching document IDs alone.

## Fourth PCB result: instrumented Board equality

Evidence: `stage-6-20261206T045038708100Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**, approximately 04:50:38-04:51:05 UTC on 2026-12-06.
The observer captured startup and switches between the same two PCB documents.
The active document was a valid `adsk::electron::BoardDocument`; its cast
matched, and both Board objects were valid with type `adsk::electron::Board`.
Both equality directions returned `false` on every observed attempt.

There were **46 delayed attempts**, **16 terminal checks** (13 superseded,
3 timed out), and **no settled results**. The latest timeouts had 14, 16, and
16 attempts respectively. No snapshot had API errors, no action was enabled,
and stop reported no cleanup errors. The test target and active document IDs
matched in the inspected attempts, but that does not prove which document owns
the active product.

This confirms the prior mismatch with the requested diagnostics. Repeating
the same PCB switching test is not useful. The installed preview API routes
available to this experiment do not currently prove PCB product/document
ownership, so PCB commands remain unavailable. A context-only profile signal
may still be safe to derive from a fresh, unique active-document ID and
compatible workspace/product classification; that is a different guarantee
from verifying the exact Board to receive a command. Keep those guarantees
separate if the implementation proceeds.

## Current PCB identity route

The observer now derives PCB ownership from the active document itself:
`BoardDocument.cast(activeDocument)`, then its documented `.board` property,
which must return a valid Board. Product-document identity is taken from that
same BoardDocument and must match both the activation target and the freshly
enumerated active-document identity. It no longer compares that Board with the
separate `activeProduct` Board. This is a conservative use of the documented
document-to-board relationship and avoids relying on the observed-false
cross-wrapper equality result.

Focused tests model a stale activeProduct from PCB A while activeDocument is
PCB B and verify that identity is derived from B's BoardDocument; invalid or
missing Board data remains unavailable. The route was verified in the installed
two-PCB run below. Next proceed to rapid reversals, closure/recovery,
stop/restart, and the sketch investigation. Keep Stage 7 dispatch unimplemented
until Stage 6's remaining installed checks and limitations are recorded.

### Installed verification: two PCB documents

Evidence: `stage-6-20261206T050222740868Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**. Startup was on `test-pcb`; the observed activation
targets were `2.1 inch gauge driver board` and then `test-pcb`.

| Result | Document | Attempts | Elapsed seconds | Identity |
| --- | --- | --- | --- | --- |
| Startup | test-pcb | 1 | 0.1101774 | Target = active document = BoardDocument identity |
| Switch A → B | 2.1 inch gauge driver board | 1 | 0.2608844 | Target = active document = BoardDocument identity |
| Switch B → A | test-pcb | 1 | 0.2510472 | Target = active document = BoardDocument identity |

All three settled snapshots classified as `pcb`, had unique creationIds, a
valid BoardDocument cast and `adsk::electron::Board`, and used
`active_document_board` as the identity source. The event argument IDs matched
their intended targets. No snapshot errors or timeouts occurred; 13 other
rechecks were superseded. The observer kept actions unavailable, and stop
reported no cleanup errors.

This verifies the document-owned PCB identity route for these two documents
and these ordinary switches. It does not complete Stage 6: rapid reversals,
closure/no-document recovery, queued callback behavior across stop/restart,
unknown-workspace timeout/recovery, and sketch entry/exit remain unverified.

### Rapid PCB reversal run

Evidence: `stage-6-20261206T140533741621Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**. Startup on `test-pcb` settled in one attempt
(0.1134425 s). The observer then captured activation of
`2.1 inch gauge driver board` and return to `test-pcb`; both event targets had
unique IDs.

The intermediate board settled in one attempt (0.2733615 s after its recheck
began), and the return board settled in one attempt (0.2442428 s). In total,
there were 12 superseded rechecks, 3 settled checks, and 1 timeout. No snapshot
errors occurred, no action was enabled, and cleanup reported no errors. The
final timeout was a zero-attempt check queued after `ScriptsManagerCommand`
terminated while opening the Scripts and Add-Ins UI; callback delivery did
not occur before the 2-second deadline.

This run demonstrates that pending rechecks were superseded and the observed
A → B → A transitions settled only on their matching target IDs. However, B
settled about **337 ms before** the activation back to A, so the two document
activation generations did not overlap. It does not prove the harder case
where a second document activation arrives before the first activation settles.

### Close and recovery run

Evidence: `stage-6-20261206T140910571204Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**. The observer started on `test-pcb`. Closing it
produced document-closing/deactivation events and Fusion activated
`2.1 inch gauge driver board` with its unique event identity. That PCB was
closed before it produced a settled result; pending checks were superseded or
failed unavailable, and no stale PCB context settled.

After the PCB documents closed, Fusion exposed an Electronics `Library`
document rather than a null/no-document context. Its product-parent reads
raised errors, so the context remained unavailable; it did not publish a
settled Library or stale PCB state. A later activation of
`Chuck Key Holder for Drill Press` settled as `mechanical_design` with matching
target, active-document, and product-parent identities in one attempt
(0.323 seconds).

The run ended with **2 settled, 23 failed, and 15 superseded** rechecks; the
37 identity errors were confined to repeated Library snapshots. No commands
were available, and stop had no cleanup errors. This partially verifies
closure invalidation, safe unavailability during the Library fallback, and
recovery to a known mechanical document. It does **not** verify the PCB
fallback settling after close or closure with queued work surviving into a
restart.

The user reports that closing all documents automatically opens an untitled
mechanical Design. A later run captured that fallback and is recorded below.

### Close-all and untitled Design fallback run

Evidence: `stage-6-20261206T141412782051Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**. The observer started on `test-pcb`; closing
documents invalidated its target and produced a target activation for the other
PCB, which was also closed before it settled. As the last PCB documents closed,
the event-time snapshot briefly had no active document. Fusion then activated
`Untitled` with creationId
`391dec2b-1dba-4d45-9763-a40bfa3a3619` as a mechanical Design.

The observer recorded two settled `Untitled` snapshots, each with matching
unique target, active-document, and product-parent identities (0.151 and
0.338 seconds). There were **3 settled, 15 failed, and 14 superseded**
rechecks, with no snapshot errors, no actions enabled, and no cleanup errors.
The brief null event snapshot remained unavailable; no stable no-document UI
state was observed. This verifies safe handling of the transition snapshot and
classification/recovery to Fusion's untitled mechanical Design fallback.

### Sketch entry and exit observation

Evidence: `stage-6-20261206T141655818543Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**. The observer started on `test-mechanical-part`
with `activeEditObject` reported as `adsk::fusion::Component` and
`Sketch.cast` false. During the observed sketch edit, settled snapshots
reported `adsk::fusion::Sketch` and `Sketch.cast` true; the product remained
`mechanical_design` and sketch switching stayed unavailable. After the
`SketchStop` command terminated, a settled snapshot again reported Component
and Sketch.cast false.

The raw command stream included `SketchCreate` at entry and `SketchStop` at
exit, with `CommitCommand`, `SelectCommand`, and a `CircleCenterRadius` command
also observed during the edit. The termination reason values were logged
without interpreting their enum meanings. No separate edit-existing-sketch
entry can be identified in this first log; it was captured in the follow-up
below.

The user confirms Fusion exits sketch mode with the **Finish Sketch** button;
there is no separate sketch-cancellation action. `CircleCenterRadius` ending
in the first log was a command termination while the Sketch cast remained
true, not evidence of exiting or canceling sketch mode.

There were **5 settled, 19 superseded, and 1 timed-out** rechecks; the timeout
was a zero-attempt check after the Scripts and Add-Ins UI command. No snapshot
errors occurred, no action or sketch switching was enabled, and cleanup had no
errors. This first run verifies the activeEditObject/Sketch.cast candidate signal for
one observed entry/exit path, not complete sketch-event coverage.

### Existing sketch activation and exit

Evidence: `stage-6-20261206T141957422609Z.jsonl`, Fusion **2707.1.23**,
Windows **11 (10.0.26200)**. Startup was settled in the component edit context.
The raw command stream then reported `SketchActivate`; by its termination,
`activeEditObject` was `adsk::fusion::Sketch` and `Sketch.cast` was true.
Four settled snapshots while editing preserved that observation. `SketchStop`
started with Sketch/true and terminated with Component/false; the subsequent
settled snapshot confirmed the exit. The top-level context remained
`mechanical_design`, and sketch switching remained false throughout.

This confirms entry and exit notifications for the observed existing-sketch
activation/Finish Sketch path. It does not establish how every other command
behaves; raw termination reasons remain uninterpreted. The run had **6 settled
and 13 superseded** rechecks, no errors/timeouts, no enabled actions, and clean
shutdown. A separate zero-attempt timeout after opening Scripts and Add-Ins
was not part of the sketch transition.

### Same-document stop/restart

Evidence: `stage-6-20261206T143120452272Z.jsonl` and
`stage-6-20261206T143144289162Z.jsonl`, Fusion **2707.1.23**, Windows
**11 (10.0.26200)**. Stage6Context was started and stopped twice on the same
`test-mechanical-part` document. Both sessions settled that document in one
attempt with matching unique target, active-document, and product-parent IDs.
The session IDs differed; neither run recorded snapshot errors or cleanup
errors.

This verifies ordinary stop/restart on a stable document. The test did not
reproduce a callback already queued across stop/restart, so that installed
delivery case remains unverified; simulated tests cover old-session callback
rejection.

## Automated checks and exit

focused tests simulate same-type/same-name document lag, product-parent lag,
duplicate/missing IDs, conflicting activation arguments, rapid reversals,
closure, bounded timeout, queued callbacks, restart, sketch casts/errors, wrong
thread delivery, and failed cleanup. Stage 2 regression tests cover the shared
scheduler's original modes. These are implementation checks, not API evidence.
Validation: **35 focused Stage 2/6 tests passed** (16 Stage 6 cases and 19
existing Stage 2 observer/scheduling cases). Pylance found no syntax errors in
the changed Python files, resolved shared-engine call signatures were compatible,
and the add-in manifest parsed as JSON. No new dependencies were installed.

## Stage 6 exit decision

Stage 6 is closed as **complete with documented limitations**. Installed
Fusion evidence demonstrates identity-safe settlement for the tested
same-type mechanical and PCB document switches, fail-closed behavior and
recovery for the unmapped Render workspace, ordinary stop/restart, and
observed sketch entry/exit paths. The implementation and tests also preserve
the rule that uncertainty does not enable actions; actions and sketch
switching remain unavailable.

This does not mean every edge case was reproduced in Fusion. True overlapping
document activations, two simultaneously open documents sharing a
`creationId`, a callback already queued at stop, a stable no-document state,
and broader identity-error and sketch-event paths remain unverified or
partially verified as recorded above. The copied-document test had distinct
IDs. These limitations are not claims of support.

Stage 7 may proceed with these limits explicit. Its dispatcher must retain
the document-switch cancellation barrier described in the project
instructions: invalidate the current generation on document lifecycle
notifications, cancel queued commands that have not started, and have each
queued callback recheck its captured generation before execution. An already
executing command cannot be retroactively canceled.
