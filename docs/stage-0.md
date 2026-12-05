# Stage 0 — repeatable test setup

## Run

Run `Stage0Setup` from Fusion's **Scripts and Add-Ins** workflow. It writes a
timestamped report to the system temporary directory under
`FusionDeck/logs/` and displays the report path in Fusion. The script only
reads the Fusion version and checks whether `adsk.electron` and its expected
types are importable; it does not inspect or modify any design.

To test failure logging, add `Stage0FailureTest` through **Script or add-in
from device** and run it. Keep both Stage 0 script folders together: the test
loads `Stage0Setup` from its sibling folder. The test deliberately raises an
exception after collecting the same metadata and uses the setup script's error
handler. An **Expected Stage 0 failure test** message and a traceback in its
log are the intended outcome, not a Fusion API failure. Neither script changes
a design.

## Result

Status: **Completed for the tested setup and intentional failure**

The user reports that the mechanical design, Electronics schematic, and
disposable PCB fixture have been created, and confirms that the PCB has an
unrouted connection and a polygon.

| Item | Result |
| --- | --- |
| Fusion version/build | 2707.1.23 |
| OS | Windows 11 |
| Electronics preview API | Available; Board, Schematic, Library, and EcadDesign types present |
| Mechanical fixture | Created, per user |
| Electronics schematic fixture | Created, per user |
| Disposable PCB fixture | Created, with an unrouted connection and a polygon, per user |
| Script outcome | Completed; report recorded at 2026-12-05 14:44:12 UTC |
| Failure test | Expected exception displayed and logged with traceback at 2026-12-05 14:52:16 UTC |
| Production designs changed | None reported; script is read-only |

The report was saved as `stage-0-20261205T144412765649Z.log` in the system
temporary directory under `FusionDeck/logs/`. Python version: 3.14.7.
API availability confirms that the types can be imported, not that Electronics
operations have been tested. The intentional failure report was saved as
`stage-0-20261205T145216077318Z.log` in the same directory. Fusion displayed
the expected error message; this verifies the tested error path, not every
possible failure mode.
