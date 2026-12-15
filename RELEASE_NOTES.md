# UVW Box Map v1.0.73 — Submission and safety update

- Removes persistent automatic topology routing to avoid unsupervised scene writes and Undo issues. Use **Route Topology Seams** after geometry or rotation changes.
- Keeps interactive projection and live UV seam visualization. Moves CPU seam extraction out of the viewport draw callback into a bounded, on-demand read-only queue.
- Adds seam overlay refresh and explicit orphaned normal-source cleanup.
- Preserves five projection modes, vertex groups, multiple modifiers, snapping and legacy/modern modifier input compatibility.
- Updates documentation and publication assets.

**Compatibility:** Blender 4.5.0 minimum; 1.0.72 passed the official validator and all runtime smoke tests on Windows Blender 4.5.16 LTS, 5.2.5 LTS and 5.3.1. Version 1.0.73 passed 48 standalone tests and compilation; new Blender runtime checks are pending. Blender 5.0 and 5.1 are not independently tested.

**Installation:** Download the installable ZIP and choose Install from Disk in Blender Preferences. Do not install the GitHub source ZIP as an extension.
