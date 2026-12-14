# UVW Box Map

![UVW Box Map — projection workflow](assets/featured.png)

![Version 1.0.65](https://img.shields.io/badge/version-1.0.65-orange) ![License GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)

A modifier-based UV projection workflow for Blender, inspired by traditional UVW mapping tools for environment art and hard-surface modeling.

**Version:** 1.0.65 · **Maintainer:** Peter Gatchev · **Target:** Blender 5.2 and newer (runtime compatibility must be verified).

## Features

- Box, Plane, Sphere, Cylinder and adaptive Pipe projection using Geometry Nodes.
- Interactive move, rotate and scale guides, vertex/grid corner snapping, fit and size presets.
- UV channel selection, directional UV island orientation, flip and reset, optional island separation.
- Topology-aware box seam routing, marked seams, sharp cuts and evaluated UV seam display.
- Viewport-only checker preview with independent U/V tiling and custom image selection.
- Plane normal transfer and UV baking.

## Installation

Download `uvw_box_map-1.0.65.zip` from the repository’s Releases page (not GitHub’s automatically generated source archive). In Blender, open Preferences > Add-ons > Install from Disk and select the ZIP. Select an object in Object Mode, add UVW Box Map from Add Modifier > Edit (or the main Add Modifier menu on builds without an Edit category) and use the UVW Box Map — Tools panel in Modifier Properties. The optional N-panel is disabled by default.

Existing scenes: save a backup first; use Repair / Upgrade UVW Modifier only when the panel requests it. Turn checker preview off before baking.

### Corner dragging

Enable Show Box Gizmo > Move > Corner Snap Handles. Drag a corner freely with live UV updates; nearby vertices or grid intersections attract it. A green diamond marks a snap target; an amber marker tracks free movement. Hold Shift to bypass snapping, Ctrl to switch Vertex/Grid, release to confirm, or Esc/right-click to cancel. Move preserves size; Fit keeps the opposite corner fixed. Snap Radius controls attraction in screen pixels (default 56, range 12–120) for both Vertex and Grid. X-Ray Active Vertices, enabled by default, searches the active mesh including occluded vertices; disable for surface ray picking only. The active mesh has priority. For evaluated meshes above 250,000 vertices and other objects, the picker uses nearby surface rays rather than scanning the entire scene.

## Limitations

Adaptive Pipe requires supported continuous quad rings or a supported beveled spline; unsupported topology falls back to another projection. Rebuild pipe coordinates after geometry edits. Routing and island transforms require single-user mesh data and suitable modifier order. Island separation preserves scale and may extend outside 0–1; it cannot resolve self-overlap inside an island. The live seam overlay reads evaluated UVs. Live routing is optional and limited to the active object.

## Development and validation

See [CHANGELOG.md](CHANGELOG.md) and [README.txt](uvw_box_map/README.txt) for history and detailed feature notes. The GitHub source distribution includes standalone algorithm tests. Blender is required for runtime checks; from the source repository root:

```sh
python -m unittest discover -s tests -v
blender --command extension validate uvw_box_map
blender --command extension build --source-dir uvw_box_map
```

Code is GPL-3.0-or-later; bundled checker asset is CC0 (see `LICENSE.txt` and `ASSET_LICENSE.txt` in the extension directory). No external services or paid dependencies are required. The extension reads the bundled checker texture from its installation folder.

## Promotional assets

The repository includes AI-generated promotional artwork in `assets/` for the listing, README and GitHub social preview. These graphics illustrate the workflow rather than showing an exact viewport capture. They are separate from the installable extension; the bundled checker asset license applies only to the checker.
