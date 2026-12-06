# Stage 7 - minimal Fusion dispatch

Status: **Stage 7 complete; real-Fusion RATSNEST execution verified with a visual-effect limitation**

## Scope

Stage 7 is a small local proof of concept for one fixed action: `RATSNEST;` on
the disposable `test-pcb` board. It adds no network service or Stream Deck
plugin. The action is selected by the add-in; callers cannot supply command
strings.

The request carries an ID, action name, expected document ID, and captured
generation. The result records a status and, when execution begins, the
Electronics command batch result. The dispatcher runs the command only from a
Fusion custom-event callback on the main thread, after re-reading the active
document, unique creation ID, PCB workspace, BoardDocument, and Board. If
`BoardDocument.board` is missing or invalid, it can use the current active
Board only after that Board's `parentDocument.creationId` matches the active
document's unique ID. The selected source is recorded in the log.

After queuing, startup returns without displaying a modal dialog so Fusion can
process the custom-event callback. A result dialog is shown only after the
callback reaches a terminal action result.

Document or workspace transition events invalidate the generation and cancel
queued requests. The callback independently checks its captured generation
and fresh context before execution. A command already executing is not
retroactively canceled. The queued callback has a five-second timeout; if it
does not start before then, it is removed so a later callback cannot execute
it.

## Local checks

`fusion-addin/tests/test_stage7_dispatcher.py` covers the fixed action,
fresh-context mismatch, cancellation before callback delivery, callback
timeout, scheduling failure, non-main-thread rejection, and execution failure.
`fusion-addin/tests/test_stage7_addin.py` exercises the Fusion adapter with
mocks, including successful `RATSNEST;` batch execution, cancellation on a
document switch, and the identity-checked active-Board fallback. These checks
do not substitute for the installed Fusion test.

## Manual Fusion smoke test

1. Use a disposable board named `test-pcb`, activate it in the PCB workspace,
   and stop Stage 2/6 observers.
2. Register `Stage7Dispatch` from
   `fusion-addin/stage7/Stage7Dispatch/Stage7Dispatch.manifest` in Scripts and
   Add-Ins. Run on startup should remain off.
3. Start the add-in. It immediately queues the fixed RATSNEST action; no
   production-board or arbitrary-command path is available.
4. Check the result message (shown after the callback completes) and the
   `stage-7-*.jsonl` file under the system temporary directory at
   `FusionDeck/logs`. Confirm the request's document ID, the `RATSNEST;` batch
   status, and any command/batch messages.
5. Stop the add-in and confirm the log has no cleanup errors. Report the
   observed board effect separately from the API result.

The queued-switch cancellation is covered by the deterministic local test;
there is no need to attempt a rapid manual tab switch. The real-Fusion run
below verifies command-batch execution, not a visible change to the board.
Stage 8 can add a transport after this Fusion-side action path is verified.

## Fusion attempts

`stage-7-20261206T151033539848Z.jsonl` failed before a request was queued:
`BoardDocument.board` was missing or invalid for the active board document.
No RATSNEST batch ran. This log was created before startup metadata was
written, so it does not identify the Fusion build or document ID.

`stage-7-20261206T151409597922Z.jsonl` narrows the failure: on Fusion
`2707.1.23` / Windows 11, `BoardDocument.board` returned an object whose
`isValid` was false for `test-pcb` (creation ID
`d5782aa7-b9b5-4584-a1d4-c9e61cfdf9fd`). Startup stopped before context became
ready or a request was queued. A Stage 6 snapshot of that same document at
14:09 UTC had reported a valid Board owned by its BoardDocument, so the
invalid reference is not consistent across observations. Stage 7 now logs
startup cleanup results and can use the active Board as a fallback only after
its parent-document ID matches. That fallback still needs a real-Fusion run;
RATSNEST success remains unverified.

`stage-7-20261206T151918425106Z.jsonl` reached `context_ready` with the
BoardDocument-owned Board and queued the request, but the callback timed out
at the five-second deadline. `fireCustomEvent` returned `False`, which is
inconclusive by itself. The startup code also called a modal message box
immediately after queueing, likely blocking Fusion from processing the
main-thread callback; that dialog was removed. The add-in stopped with no
cleanup errors.

`stage-7-20261206T152150539218Z.jsonl` verifies a successful run on Fusion
`2707.1.23` / Windows 11, using the same `test-pcb` document ID. The
BoardDocument-owned Board was used. The batch ran `RATSNEST;` once with
`stopOnError=true` and `rollbackOnError=true`; the API reported `success=true`,
`rolledBack=false`, `startedCommandCount=1`, command status `0`, and no
command- or batch-level messages. Shutdown had no cleanup errors.

The accompanying screenshot shows Fusion's `Nothing to do!` notification.
It does not include a before/after comparison, so the visible board effect
was not independently verified. Stage 7 verifies guarded command dispatch and
the Electronics API result; it does not claim a visible geometry change.
