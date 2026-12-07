# streamdeck-fusion360-plugin
A context-aware Stream Deck integration for Autodesk Fusion, with a focus on electronics workflows. Designed to adapt controls as you move between PCB, schematic, and modeling workspaces.

The verified Fusion proof of concept includes a local REST/WebSocket bridge
and RATSNEST tested on a disposable `test-pcb` fixture. The first Stream Deck button
works on the MK.2, with context rejection and restart recovery verified.
RATSNEST is now available on any settled, identity-verified PCB; this expanded
scope has not yet been verified on other boards in Fusion.
Stages 9 and 10 are complete for the tested single-device proof of concept.
Some failure cases and multi-device behavior remain mock-tested only.

- [Fusion bridge setup and verified results](docs/stage-8.md)
- [Stream Deck button installation and testing](docs/stage-9.md)
- [Automatic profile setup and testing](docs/stage-10.md)
