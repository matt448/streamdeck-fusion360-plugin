# streamdeck-fusion360-plugin
A context-aware Stream Deck integration for Autodesk Fusion, with a focus on electronics workflows. Designed to adapt controls as you move between PCB, schematic, and modeling workspaces.

The verified Fusion proof of concept includes a local REST/WebSocket bridge
and RATSNEST on a disposable `test-pcb` fixture. The first Stream Deck button
works on the MK.2, with context rejection and restart recovery verified.
Stage 9 is complete for the tested proof of concept; automatic profile
switching is the next stage.

- [Fusion bridge setup and verified results](docs/stage-8.md)
- [Stream Deck button installation and testing](docs/stage-9.md)
