# Stage 4 - UPDATE feasibility investigation

Status: **Complete for the tested single-library cosmetic footprint-update scope; broader interaction and rollback behavior remain unverified**

## Intent and safety

The intended operation is to update components from their libraries, not a
general refresh or schematic/PCB synchronization command. The user confirms
that both the test PCB and its linked schematic are disposable.

No button or endpoint is implemented. A separate disposable-fixture execution
script is now available after the manual prerequisite was confirmed.
UPDATE no-op invocation is verified through the API for the tested fixture.
Applying the tested cosmetic footprint change through the API is verified.
Broader library updates and their interaction risks are not promoted for later
integration.

## Documented candidate

Autodesk's [UPDATE reference](https://help.autodesk.com/cloudhelp/ENU/Fusion-ECAD/files/ECD-CLI-U.htm#update)
documents these relevant forms:

- `UPDATE` without the terminating semicolon opens a library-selection dialog.
- `UPDATE;` checks all parts against their library objects.
- `UPDATE library_name..;` restricts the check to specified libraries.
  Names containing spaces require single quotes; a full file name or downloaded
  managed-library URN is also documented.

The tested manual candidate is exactly **`UPDATE;`** in the disposable PCB
editor. It avoids the unspecified library-selection form, but non-interactive
behavior is not guaranteed for every board or library change. The reference
describes dialogs for ambiguous library matches and possible pin/pad/gate
mapping decisions.

Important documented limitations:

- With active forward/back annotation, updating in the PCB or schematic acts
  on both. Do not test if either is a production design.
- The all-library form silently skips missing libraries. A successful no-op
  cannot prove that a changed library object was applied.
- Managed libraries must already be downloaded. Do not add automatic downloads
  or assume that the command fetches the latest cloud library version.
- UPDATE may change library-derived component definitions and geometry.
  Autodesk recommends DRC and ERC after an actual update.
- The reference is evidence of syntax, not proof of installed API compatibility.
  The last tested Fusion build was 2707.1.23 on Windows 11; record the actual
  build for this experiment.

## Manual prerequisite

1. Stop the earlier observer/diagnostic add-ins. Open `test-pcb` in the PCB
   editor and confirm its linked schematic is also disposable.
2. Record the board and schematic's before-state. If a known library change is
   available, record the component, library identity/version, and expected
   difference. Otherwise label this an initial invocation/no-op test.
3. Enter **`UPDATE;`**, including the semicolon, in the Electronics command line.
4. Record all notifications, errors, library selection, mapping, or confirmation
   dialogs. Do not enable automatic confirmation. If a dialog appears, capture
   it before proceeding; cancel the experiment rather than guessing a mapping.
   Cancellation is not proof that earlier changes were rolled back.
5. Inspect both PCB and schematic for changes. Do not save automatically.
   If components changed, run manual DRC/ERC and record the results separately.

Report whether the exact command completed without interaction, all visible
messages, and whether there was a known update or no visible change.

## API experiment

The manual test completed with **"Library update completed. Nothing to do."**
The user confirms that it finished on its own with only that notification, and
that no library had been edited. This verifies non-interactive invocation for
the unchanged fixture, not applying a changed library. The manual run's exact
build was not captured independently; the next API report records it.
The user reports that the fixture's components come from a single library.
Multi-library fixtures are untested. Multiple libraries alone are not a
documented reason for a selection dialog with the all-library `UPDATE;` form;
ambiguous matches and mapping decisions remain possible interaction risks.

1. Keep the disposable `test-pcb` active in the PCB editor.
2. Register [Stage4Update.py](../fusion-addin/stage4/Stage4Update/Stage4Update.py)
   through **Script or add-in from device**, then run it inside Fusion.
3. Type **`test-pcb`** to confirm both PCB and linked schematic are disposable.
4. Type **`UPDATE`** (no semicolon) to authorize the fixed **`UPDATE;`** batch
   and confirm the manual command completed without dialogs in this fixture.
5. Record any Electronics notification/dialog and inspect both documents.
   Capture and cancel unexpected mapping/selection dialogs instead of guessing.
6. Share the report from the system temporary directory under
   `FusionDeck/logs/stage-4-*.json`.

No external packages are required. The script dynamically loads Stage 3's
existing Board guard, command-batch executor, and report writer, and Stage 1's
snapshot/notification helpers. Keep these sibling stage directories together.
It executes no DISPLAY, RATSNEST, automatic confirmation, save, or network
operation. A name check cannot prove either design is disposable; the explicit
pair confirmation is required. Library changes and capability status remain
unverified in the report even when the batch succeeds.

The implemented safety/logging policy is:


- Fix the exact tested command string; do not accept arbitrary user commands.
- Require a valid active Board and explicit disposable-pair authorization.
- Recheck context after confirmation, using the Stage 3 safety pattern.
- Reuse Stage 3 batch execution/logging helpers rather than duplicating them.
- Explicitly set and read back `stopOnError` and `rollbackOnError` as true.
- Log build, context, input, every command status/message, batch messages,
  success, started-command count, and rolledBack.
- Record both documents' observed side effects separately from API success.
  Rollback true on input is a configured policy, not observed rollback.
  A successful batch is not automatically undone.

If the all-library form prompts, investigate a fully specified library form
using the fixture's actual library identity and repeat the manual prerequisite.
Do not invent a library name, suppress dialogs, or declare a successful no-op
to be a demonstrated library update. If no reproducible non-interactive form is
found, record UPDATE as unsupported for the tested scope and add no placeholder.

## Evidence

| Experiment | Exact command | Build / fixture | Result / interaction | Side effects / rollback | Status |
| --- | --- | --- | --- | --- | --- |
| Command-reference investigation | `UPDATE;` | Current Autodesk reference; installed run pending | All-part check documented; conditional dialogs documented | May affect linked schematic and PCB | Candidate only |
| Manual invocation | `UPDATE;` | Build not independently captured / disposable pair | User confirms no dialogs; "Library update completed. Nothing to do." | No library edited; no update application demonstrated; rollback not tested | Invocation verified, no-op only |
| API batch | `UPDATE;` | 2707.1.23 / Windows 11 / test-pcb | success true; status 0; no API messages; UI "Library update completed. Nothing to do." | No changed library supplied; rolledBack false; rollback policy true | No-op invocation verified |
| Manual changed-library test | `UPDATE;` | Build not independently captured / test-pcb / disposable library | User confirms completion without additional dialogs | Added footprint text TEST appeared beside J1 on the PCB | Manual library-change effect verified |
| API changed-library test | `UPDATE;` | 2707.1.23 / Windows 11 / test-pcb | success true; status 0; no API messages; UI reports update completed and both documents modified | Footprint text TEST changed to TEST2; rolledBack false; rollback policy true | API cosmetic footprint-update effect verified |

API evidence: `stage-4-20261206T031159521419Z.json`, recorded on 2026-12-06
from 03:11:59 to 03:12:14 UTC (2026-12-05, 21:11:59 to 21:12:14 local time).
One `UPDATE;` command started and succeeded with status 0
(`SucceededEcadCommandStatus`). `stopOnError` and `rollbackOnError` were read
back as true; rolledBack was false. Per-command and batch messages were empty.
Initial, execution, and post-command snapshots matched the `test-pcb` Board
without context/cast errors. The screenshot shows the script's completed
notification and the same Electronics no-op notification as the manual run.
Neither the snapshot nor success proves that component definitions changed.

Next effect test requires a known, safe edit in a disposable library used by
the fixture. Record the specific component and before/after library change,
then verify the exact update form manually before repeating the API test.
Do not modify a shared production library or use pin/pad renaming or movement
for the first effect test; these can introduce mapping dialogs or connectivity
changes. Manual update may consume the pending change, so a separate known
revision or equivalent disposable fixture is needed for the API before/after
comparison.

Manual effect evidence: the user added literal **TEST** text beside the
four-pad connector footprint in a disposable library and confirmed the change
was saved and available for update. The library screenshot shows the marker;
the later PCB screenshot shows TEST beside J1. The user confirms it appeared
after manual `UPDATE;`, without library selection, mapping, or approval dialogs.
The user also tested **UPDATE without the semicolon**: it opened a
library-selection dialog, which the user canceled. They then entered
**UPDATE;**, which applied the change without popups. This directly verifies
the documented distinction between these two forms on the installed fixture;
the execution script must retain the terminating semicolon.
This verifies one cosmetic footprint update, not arbitrary library edits or
schematic-side effects. DRC/ERC results and rollback remain unrecorded.

For the API effect comparison, change the marker to **TEST2**, save/make the
revision available, and keep TEST on the PCB as the before-state. Run the Stage 4
script without applying another manual update first. Record the PCB's transition
from TEST to TEST2 and the matching API log; inspect the schematic separately.

API effect evidence: the user reports editing the library marker to **TEST2**
and rerunning Stage4Update. The screenshot shows TEST2 beside J1 and the script's
completed notification. Fusion's Info notification reads **"Library update
completed. The schematic and the board have been modified; please run a Design
Rules Check."** Matching report `stage-4-20261206T031922582690Z.json`
(2026-12-06, 03:19:22 to 03:19:40 UTC) records one successful `UPDATE;` command
with status 0, true stop/rollback policies, rolledBack false, empty API messages,
and valid Board snapshots without errors on build 2707.1.23. The PCB marker
transition verifies an actual library-derived change, not a no-op. Modification
of both documents is reported by Fusion; schematic contents have not yet been
independently inspected. The screenshot does not establish whether any
additional dialog appeared earlier in the run.

The report's `library_change_effect` and `capability_status` remain unverified
because the script does not inspect footprint text or promote capabilities
automatically. This manually observed evidence is recorded separately here.
The user subsequently reports that **DRC and ERC had no messages at all** after
the API update. This is a reported clean check result for the fixture, not an
automated API test of DRC/ERC or proof of all possible electrical correctness.
Schematic contents have not been independently compared; Fusion's
both-documents-modified notification remains the evidence for that side effect.

Stage 4 is complete for the tested single-library cosmetic footprint-update
scope: syntax and manual interaction were established, the fixed API command
was tested for both no-op and actual update, results/policies/messages were
logged, and the observed side effects and post-update checks were recorded.
Failure/rollback and ambiguous-library/mapping cases remain untested in Fusion.
No general unattended UPDATE capability is promoted. Stage 5 should carry
these limits into the capability matrix.

The focused Stage 3/4 unit suite passes 14 tests using simulated Fusion objects;
the manifest parses as JSON. These checks do not establish installed API
behavior.
