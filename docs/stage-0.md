# Stage 0 — repeatable test setup

## Run

Run `Stage0Setup` from Fusion's **Scripts and Add-Ins** workflow. It writes a
timestamped report to the system temporary directory under
`FusionDeck/logs/` and displays the report path in Fusion. The script only
reads the Fusion version and checks whether `adsk.electron` and its expected
types are importable; it does not inspect or modify any design.

## Result

Status: **Setup script completed in Fusion; fixture details pending**

The user reports that the mechanical design, Electronics schematic, and
disposable PCB fixture have been created. The PCB's unrouted connection and
polygon have not yet been confirmed.

| Item | Result |
| --- | --- |
| Fusion version/build | 2707.1.23 |
| OS | Windows 11 |
| Electronics preview API | Available; Board, Schematic, Library, and EcadDesign types present |
| Mechanical fixture | Created, per user |
| Electronics schematic fixture | Created, per user |
| Disposable PCB fixture | Created, per user; unrouted connection and polygon not yet confirmed |
| Script outcome | Completed; report recorded at 2026-12-05 14:44:12 UTC |
| Production designs changed | None reported; script is read-only |

The report was saved as `stage-0-20261205T144412765649Z.log` in the system
temporary directory under `FusionDeck/logs/`. Python version: 3.14.7.
API availability confirms that the types can be imported, not that Electronics
operations have been tested. Failure logging and the exit criterion remain
unverified in Fusion.
