# UVW Box Map

A modifier-based UV projection workflow for Blender, inspired by traditional UVW mapping tools for environment art and hard-surface modeling.

**Version:** 1.0.71 · **Maintainer:** Peter Gatchev · **Target:** Blender 5.2 and newer (runtime compatibility must be verified).

## Features

- Box, Plane, Sphere, Cylinder and adaptive Pipe projection using Geometry Nodes.
- Interactive move, rotate and scale guides, vertex/grid corner snapping, fit and size presets.
- UV channel selection, directional UV island orientation, flip and reset, optional island separation.
- Topology-aware box seam routing, marked seams, sharp cuts and evaluated UV seam display.
- Viewport-only checker preview with independent U/V tiling and custom image selection.
- Plane normal transfer and UV baking.

## Installation

Download the extension ZIP from Releases. In Blender, open Preferences > Add-ons > Install from Disk and select the ZIP. Select an object in Object Mode, add UVW Box Map from Add Modifier > Edit (or the main Add Modifier menu on builds without an Edit category) and use the UVW Box Map — Settings & Tools panel in Modifier Properties. The optional N-panel is disabled by default.

Existing scenes: save a backup first; use Repair / Upgrade UVW Modifier only when the panel requests it. Turn checker preview off before baking.

### Corner dragging

Enable Show Box Gizmo > Move > Corner Snap Handles. Drag a corner freely with live UV updates; nearby vertices or grid intersections attract it. A green diamond marks a snap target; an amber marker tracks free movement. Hold Shift to bypass snapping, Ctrl to switch Vertex/Grid, release to confirm, or Esc/right-click to cancel. Move preserves size; Fit keeps the opposite corner fixed. Snap Radius controls attraction in screen pixels (default 56, range 12–120) for both Vertex and Grid. X-Ray Active Vertices, enabled by default, searches the active mesh including occluded vertices; disable for surface ray picking only. The active mesh has priority. For evaluated meshes above 250,000 vertices and other objects, the picker uses nearby surface rays rather than scanning the entire scene.

### Combined modifier controls

The Settings & Tools panel combines live Size, Offset, Rotation, UV Map, advanced seam inputs and all existing add-on operators. It requests a position below the native modifier stack. Collapse the native UVW Box Map modifier if you prefer a single working panel; the mapping remains active. Blender does not expose a supported way to insert arbitrary Python operator buttons inside a native Geometry Nodes modifier panel. No replacement modifier UI or third-party integration is installed.

## Limitations

Adaptive Pipe requires supported continuous quad rings or a supported beveled spline; unsupported topology falls back to another projection. Rebuild pipe coordinates after geometry edits. Routing and island transforms require single-user mesh data and suitable modifier order. Island separation preserves scale and may extend outside 0–1; it cannot resolve self-overlap inside an island. The live seam overlay reads evaluated UVs. Live routing is optional and limited to the active object.

## Development and validation

See `CHANGELOG.md` and `README.txt` for history and detailed feature notes. The GitHub source distribution includes standalone algorithm tests. Blender is required for runtime checks; from the source repository root:

```sh
python -m unittest discover -s tests -v
blender --command extension validate uvw_box_map
blender --command extension build --source-dir uvw_box_map
```

Code is GPL-3.0-or-later; bundled checker asset is CC0 (see `LICENSE.txt` and `ASSET_LICENSE.txt` in the extension directory). No external services or paid dependencies are required. The extension reads the bundled checker texture from its installation folder.

For submission testing, disable checker preview before disabling the add-on if you want to restore the normal viewport materials. Preview modifiers are saved with the scene, like other Geometry Nodes modifiers.



## Multiple UVW Box Map modifiers (1.0.69)

Click the **+** button beside the modifier selector in Settings & Tools to add another instance. Select each modifier from the dropdown, then set its projection, UV map, transform and vertex group. The viewport gizmo follows the selected instance (enable Show Box Gizmo for that instance). On the same UV map, the lower enabled modifier wins on overlapping faces; use non-overlapping groups to preserve earlier projections. An unmasked later modifier overwrites the entire UV map.

If a native duplicated modifier shares helper attributes, select it and click **Make UVW Instance Independent** before routing, rebuilding pipe coordinates, or transforming islands. Existing modifiers can be upgraded without changing their legacy attribute names. Live topology routing is paused with multiple UVW modifiers; use manual routing. Routing/island presets, checker preview and normal transfer remain object-level. Bake in stack order.

## Vertex Group Mask (1.0.68)

In Modifier Properties > UVW Box Map — Settings & Tools, enable Use Vertex Group, choose a mesh vertex group, and set Weight Threshold (default 0, strictly greater than threshold). Only complete faces whose vertices all pass the threshold are mapped. Invert maps the complementary faces. An invalid or empty group name selects nothing when the mask is enabled. Disable the mask to map the whole object. Existing UVs outside the selected faces are preserved; if a new UV map is created, unselected corners start at zero. Island orientation and reset are restricted to the selected faces. Fit, topology routing, checker preview and normal transfer still operate on the full object; the mask restricts UV writes, not geometry or materials. Existing modifiers: click Repair / Upgrade UVW Modifier to expose the new inputs. This release is based on 1.0.66, without the experimental custom stack.


1.0.71 audit follow-up: Checker preview no longer synchronizes on the background timer. When the selected UV channel changes, use Refresh Checker UV Set in Settings & Tools, or toggle the checker off and on. Live seam routing remains opt-in and writes outside a separate Undo step; disable it for Undo-sensitive work. Empty/missing seam overlays are cached until invalidation. The first overlay rebuild still evaluates the mesh. Blender runtime validation remains pending.
