# Stage 1 - context snapshot and classification

Status: **All three fixture classifications verified; no-document context unverified in Fusion**

## Run and compare

1. In Fusion's **Scripts and Add-Ins**, choose **Script or add-in from device**
   and add [Stage1Snapshot.py](../fusion-addin/stage1/Stage1Snapshot/Stage1Snapshot.py).
2. Activate the mechanical design fixture and its modeling workspace, then
   click the script's **Run** button.
3. Repeat with the schematic fixture and disposable PCB fixture, ensuring the
   intended editor is active before each run. Capture other relevant workspaces
   and the Electronics design document if available.
4. Each run shows the classification and saves a timestamped `stage-1-*.json`
   file in the system temporary directory under `FusionDeck/logs/`.
5. Also run with no active document and in other relevant workspaces.
6. Compare the raw workspace identifiers, product type, and all five cast
   results. Record each observed result below before starting Stage 2.

The script does not modify designs, run commands, register events, or use
networking. Fusion supplies the `adsk` modules; no pip installation is needed.

Classification uses only successful Electronics casts: `pcb`, `schematic`,
`library`, or `ecad_design`, plus `adsk.fusion.Design.cast(activeProduct)` for
`mechanical_design`. A Design match identifies a product, not an editing mode;
active sketch detection remains unverified and is not implemented. Mechanical
classification requires no Electronics match. Cast errors and ambiguous
multiple matches are logged and leave classification `unknown`; workspace
labels are never used to infer context. No active product is recorded explicitly,
with casts marked `not_attempted`.

## Observations

These observations include the Design cast and all four Electronics casts.

| Fixture / editor | Fusion build / OS | Workspace id / name / productType | Product type | Cast results | Classification | Log / errors |
| --- | --- | --- | --- | --- | --- | --- |
| test-mechanical-part / modeling | 2707.1.23 / Windows 11 (10.0.26200) | FusionSolidEnvironment / Design / DesignProductType | adsk::fusion::Design | Design matched; four Electronics casts not_matched | mechanical_design | stage-1-20261205T151607234553Z.json / none |
| test-schematic | 2707.1.23 / Windows 11 (10.0.26200) | SchEditorEnvironement / Schematic Editor / ElectronSchDocProductType | adsk::electron::Schematic | Schematic matched; other four casts not_matched | schematic | stage-1-20261205T151628679531Z.json / none |
| test-pcb | 2707.1.23 / Windows 11 (10.0.26200) | BoardLayoutEnvironement / PCB Editor / ElectronPcbDocProductType | adsk::electron::Board | Board matched; other four casts not_matched | pcb | stage-1-20261205T151617814310Z.json / none |

The snapshots were captured on 2026-12-05 between 15:16:07 and 15:16:28 UTC.
Workspace IDs above preserve the installed API's spelling.

The schematic and PCB casts distinguish the two editors without relying on
localized workspace names. The mechanical fixture's Design cast matched and
correctly produced `mechanical_design`, without an Electronics match.
All three snapshots contain an empty error list.

The three required fixture classifications are verified. Missing and ambiguous
contexts produce `unknown` in unit tests with simulated API objects only.
The user could not find a way to run the script with no active document;
this remains an installed-UI testing limitation, not verified API behavior.
Library, Electronics design project, other workspaces, and no-document behavior
remain **unverified in Fusion**. These observations do not establish event order,
command support, or compatibility with other Fusion builds.
