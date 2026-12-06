# Stage 3 - Electronics command batches

Status: **Complete for the tested command-batch scope; polygon recalculation and rollback-on-failure remain unverified**

## Safety and run

1. Stop all Stage 2 observer/diagnostic/test add-ins.
2. Open the disposable `test-pcb` board in the PCB editor. Record the visible
   airwires and polygon appearance before running. Do not use production designs.
3. Add [Stage3Commands.py](../fusion-addin/stage3/Stage3Commands/Stage3Commands.py)
   through Fusion's **Script or add-in from device**, then run it.
4. Type `test-pcb` in the first confirmation. The script refuses other document
   names, missing products, and invalid/non-Board products. The name check is
   not proof of disposability; your explicit confirmation is also required.
5. The first batch runs **`DISPLAY ALL;`** to show all layers. It changes view
   visibility, not board geometry. Inspect the resulting display.
6. Only after that batch succeeds, type **`RATSNEST`** in the second prompt to
   execute **`RATSNEST;`** in a separate batch. Cancel to stop after DISPLAY.
7. Record its visual effect on airwires and signal polygons, and share the log
   from the system temporary directory under `FusionDeck/logs/stage-3-*.json`.

No external libraries, networking, generic UI command execution, arbitrary
command input, save operation, or automatic document/workspace switching is
included. Each command is fixed, fully specified, and executed through
`board.createCommandInput()` and `board.executeCommands(input)`.
The active document/product is re-read after every modal confirmation.
`RATSNEST;` is never run after a failed initial batch.

Both batches explicitly set **`stopOnError = True`** and
**`rollbackOnError = True`**, matching the documented defaults. Rollback applies
to the failing batch; it does not undo a previously successful DISPLAY batch.
A successful command is not automatically rolled back.

## Evidence

The log records Fusion build, OS, fixture, fresh workspace/product/cast snapshots,
exact command strings, read-back policies, batch `success`, `rolledBack`,
`startedCommandCount`, every per-command status and message, and every batch
message. Numeric/string status and severity values have a lookup table in the
report derived from the installed API enums. Errors retain tracebacks and any
results already collected; user cancellation is recorded explicitly.

Autodesk's [command-batch documentation](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/ElectronicsCommands_UM.htm)
documents these signatures and result properties. The installed
`adsk.electron` Python wrapper also exposes them; execution of the two fixed
commands is verified below for the tested build and fixture.
The [DISPLAY reference](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-CLI-D.htm)
documents layer visibility. The [RATSNEST reference](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-CLI-R.htm)
documents airwire and polygon calculations and notes that calculated data
does not mark the drawing modified. Verify installed behavior rather than
assuming those effects or parsing localized message text as a stable protocol.

## Results to record

| Experiment | Fusion build / OS | Batch result / messages | Visual/data effect | Status |
| --- | --- | --- | --- | --- |
| DISPLAY ALL; | 2707.1.23 / Windows 11 (10.0.26200) | success true; rolledBack false; startedCommandCount 1; SucceededEcadCommandStatus; no messages | User confirms hidden ct Top became visible again | Verified batch execution and visibility change |
| RATSNEST; | 2707.1.23 / Windows 11 (10.0.26200) | success true; rolledBack false; startedCommandCount 1; SucceededEcadCommandStatus; no API messages | Repeat-run screenshot shows Fusion Info notification: "4 airwires"; no before/after airwire/polygon change demonstrated | Tested-but-limited: execution and UI feedback verified, recalculation effects not demonstrated |
| Wrong/missing/non-Board context | Pending | Must refuse without executing | Pending | Simulated tests only |
| Incorrect fixture confirmation | 2707.1.23 / Windows 11 (10.0.26200) | Refused DISPLAY_ALL instead of required test-pcb; no batches executed | No command effects | Verified refusal for this input |

First-run evidence: `stage-3-20261205T180536400833Z.json`, recorded on
2026-12-05 at 18:05:36 UTC. The PCB context was valid, but the user entered
`DISPLAY_ALL` in the fixture-confirmation prompt. The script stopped before
creating a batch and logged the confirmation error. This was a safety-gate
refusal, not an Electronics command API failure.

Layer-visibility test: the user hid **ct Top**, ran the script, and canceled the
RATSNEST confirmation after DISPLAY completed. The user confirms the hidden
layer became visible again. Matching log `stage-3-20261206T025720506766Z.json`
records outcome `display_only`, with exactly one successful DISPLAY batch at
02:57:27 UTC on 2026-12-06 (20:57:27 local time on 2026-12-05). Both policies
were true; status was 0, rolledBack false, and messages empty. No RATSNEST batch
was executed. This verifies both the visibility effect and the stop-after-DISPLAY
confirmation path on this fixture.

Successful-run evidence: `stage-3-20261205T180907376271Z.json`, recorded on
2026-12-05 between 18:09:07 and 18:09:33 UTC. Both batches executed on the
confirmed `test-pcb` Board. `stopOnError` and `rollbackOnError` were read back
as true for both. Each had exactly one per-command result, status 0
(`SucceededEcadCommandStatus`), with empty per-command and batch message lists.
No context/cast errors were reported.

Repeat-run evidence: `stage-3-20261205T181128015993Z.json`, recorded on
2026-12-05 between 18:11:28 and 18:11:42 UTC, again reports both batches
succeeded with empty per-command and batch message lists. The user's screenshot
shows a separate Fusion Info notification reading "4 airwires" after RATSNEST.
The user confirms that manually running RATSNEST in Fusion's UI produces the
same notification. The batch therefore reproduces the observed manual-command
feedback on this fixture; manual execution is a comparison, not a substitute
for the tested Electronics command-batch API.
This is observed UI feedback, not an API message captured in the batch result.
It reports four unrouted airwires; it does not demonstrate that their count or
geometry changed, or that a polygon was recalculated.

Controlled-fixture evidence: the user added a GND polygon and one routed trace.
Screenshots show the filled polygon, then outline-only display after manual
`RIPUP @;`, with the trace preserved. The subsequent batch log,
`stage-3-20261205T182051248630Z.json` (18:20:51 to 18:21:07 UTC), reports both
commands succeeded with status 0 and empty message lists. The user reports
"3 airwires" in the UI, but the fill did not return. Manual RATSNEST produced
the same behavior. The changed count confirms feedback for the edited fixture,
not that RATSNEST itself removed an airwire.

Polygon calculation remains unverified. Autodesk's
[SET reference](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-CLI-S.htm)
documents `SET POLYGON_RATSNEST OFF | ON;`; the RATSNEST reference states that
OFF disables polygon calculation by RATSNEST. The fixture's current setting has
not been checked, so this is a diagnostic hypothesis, not an established cause.
For a controlled follow-up, record the original setting if accessible, enable
it manually with `SET POLYGON_RATSNEST ON;`, ensure the polygon remains in
outline mode using `RIPUP @;`, then rerun the unchanged batch script. Treat SET
as an editor-setting change and restore the original setting after testing.

The user repeated both batch and manual RATSNEST after the requested ON-setting
test and reports that neither restored the fill. Follow-up log
`stage-3-20261205T182345435600Z.json` (18:23:45 to 18:23:55 UTC) again records
both batches succeeding with status 0 and no messages. The log does not read
back the editor setting, but the attempted setting change did not resolve the
observed behavior. No batch-specific polygon failure has been demonstrated.

An Autodesk support article,
[Polygon does not fill in Fusion electronics](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Polygon-does-not-fill-in-Fusion-electronics.html),
recommends checking the polygon's **Show Fill** property. This recommendation
was available in the search excerpt; direct article retrieval returned HTTP 403.
The next diagnostic is to inspect polygon properties before changing them,
including Show Fill, signal, layer, and pour mode. A fill restored by toggling
Show Fill alone would establish a display-setting effect, not proof that the
RATSNEST batch recalculated the polygon.

The subsequent polygon-properties screenshot confirms **Polygon Edge / Copper
Pour**, layer **ct Top**, signal **GND**, and **Show Fill unchecked**. Hatched,
Orphans, and Fast fill are also unchecked; Thermals is checked. Hidden fill is
therefore an observed display setting, not merely a hypothesis. The next
controlled observation is to check Show Fill and apply, without changing other
properties, then inspect whether calculated copper appears. This alone must
not be recorded as proof of a RATSNEST-induced fill transition.

The user then confirmed that copper appeared **immediately after enabling Show
Fill, before running the plugin**. The screenshot shows the filled polygon and
the retained trace. This verifies that Show Fill controlled the missing visual
fill. It does not establish whether an earlier RATSNEST calculated the polygon
or whether enabling Show Fill triggered calculation; RATSNEST-specific polygon
recalculation remains unverified.

The user directly observed that `RIPUP @;` unchecks **Show Fill** on the copper
pour polygon in this build. The proposed RIPUP/RATSNEST visual test therefore
changes a display property that neither tested manual nor batch RATSNEST
restored. It is not a reliable standalone before/after test of polygon
calculation here. Do not repeat it or interpret the hidden fill as calculation
failure; retain the verified batch results and explicitly limited polygon
evidence.

Fully routed feedback test: after the requested manual routing of the remaining
connections, the user's screenshot shows Fusion Info **"Nothing to do!"**.
The matching batch log, `stage-3-20261205T183324179180Z.json`
(18:33:24 to 18:33:39 UTC), records both commands succeeding on `test-pcb`,
one started command per batch, status 0, no rollback, and empty message lists.
Stop/rollback policies were true. Together with the earlier four- and
three-airwire notifications, this verifies UI feedback for differing fixture
routing states, including the fully routed case. It does not verify DRC
correctness, attribute routing to RATSNEST, or prove polygon recalculation.

No obvious visual change is not evidence of failure or proof of recalculation:
the fixture may already have been in a calculated state. A known before/after
state is needed to demonstrate airwire or polygon effects. Do not infer an
airwire count from the empty messages. Rollback was configured but not exercised
by these successful batches; installed failure/rollback behavior remains unverified.

Completion scope: the user accepts successful documented API execution and
matching manual-command behavior as sufficient for the Stage 3 proof of concept.
The exit criterion is clarified accordingly in the staged instructions.
Real-Fusion logs verify both fixed commands, DISPLAY's visibility effect, and
RATSNEST feedback consistent with the edited fixture's routing states. Manual
RATSNEST comparisons agree with batch behavior in the tested cases. This
establishes command-batch feasibility, not independent verification of Autodesk's
recalculation algorithm. Polygon recalculation and rollback-on-failure remain
explicit limitations, not blockers for this accepted scope. Stage 4 can now be
investigated separately; no UPDATE support is implied.
