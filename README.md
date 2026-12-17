# UVW Box Map

![UVW Box Map — modifier-based UV projection](assets/featured.png)

A modifier-based UV projection workflow for Blender, inspired by traditional UVW mapping tools for environment art and hard-surface modeling.

**Version:** 1.0.81 · **Maintainer:** Peter Gatchev · **Target:** Blender 4.5 LTS and newer.

## Edit Mode and UV safety

Adding a modifier to an editable single-user mesh with no UVs now creates a native UV layer automatically. With an existing active UV map, adding a modifier leaves the stored coordinates intact and targets that map for live projection. **Bake UVs replaces the target map's coordinates.** The interactive button asks for confirmation. To preserve the original, create a separate UV set with the + next to the UV selector before baking. Direct Python execution skips interactive confirmation. Shared meshes skip automatic creation. Make the mesh single-user first if it needs its own UV layer.

For a modifier saved in an older file, select the mesh in Object Mode. In the modifier tools, click **Initialize Native UV Layer** if shown. Enable **Show Projection in Edit Mode** and check the material in Material Preview or Rendered shading. Initialization alone does not bake the projected coordinates into the UV Editor.

Choose a non-empty target that does not conflict with a non-UV attribute. Blender's native Geometry Nodes input can bypass the add-on setter. If the panel reports a name conflict, choose a different target before applying the modifier. Use the add-on's **Bake UVs** button for target validation.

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

Adaptive Pipe requires supported continuous quad rings or a supported beveled spline; unsupported topology falls back to another projection. Rebuild pipe coordinates after geometry edits. Routing and island transforms require single-user mesh data and suitable modifier order. Island separation preserves scale and may extend outside 0–1; it cannot resolve self-overlap inside an island. The live seam overlay reads evaluated UVs. Topology routing runs only on explicit request (Route Topology Seams); reroute after geometry or rotation changes. Live UV projection and seam visualization remain available.

## Export

Before exporting, turn off checker previews. Exporters that evaluate viewport modifiers may include the checker material even though render visibility is off. **Remove Scene Checker Previews** removes the previews on editable objects across the current scene. This can affect objects shared with other scenes. Check for skipped objects and use selected-only export when appropriate.

New normal-transfer helper planes live in **UVW Normal Helpers**. Keep this collection out of exports by exporting selected meshes only. Existing linked helpers stay in their collections to preserve saved scenes. Exclude these from exports. Use **Clean Orphaned Normal Sources** after deleting owners.

## Development and validation

The install ZIP contains only the extension. [Source tests](https://github.com/ra91111/Bledner-UVW-Box-Map/tree/main/tests) run from the repository root. See [GitHub Actions](https://github.com/ra91111/Bledner-UVW-Box-Map/actions/workflows/blender-runtime.yml) for results by commit. [Run 11 for 1.0.80](https://github.com/ra91111/Bledner-UVW-Box-Map/actions/runs/50072757386) passed 48 algorithm tests and Blender 4.5.0, 5.0.0, 5.1.0, 5.2.5 and 5.3.0 background jobs. Background renders cannot verify interactive viewport refresh.

```sh
python -m unittest discover -s tests -v
blender --factory-startup --command extension validate uvw_box_map
blender --command extension build --source-dir uvw_box_map
```

Code is GPL-3.0-or-later; bundled checker asset is CC0 (see `LICENSE.txt` and `ASSET_LICENSE.txt` in the extension directory). No external services or paid dependencies are required. The extension reads the bundled checker texture from its installation folder.

For submission testing, disable checker preview before disabling the add-on if you want to restore the normal viewport materials. Preview modifiers are saved with the scene, like other Geometry Nodes modifiers.



## Multiple UVW Box Map modifiers (1.0.69)

Click the **+** button beside the modifier selector in Settings & Tools to add another instance. Select each modifier from the dropdown, then set its projection, UV map, transform and vertex group. The viewport gizmo follows the selected instance (enable Show Box Gizmo for that instance). On the same UV map, the lower enabled modifier wins on overlapping faces; use non-overlapping groups to preserve earlier projections. An unmasked later modifier overwrites the entire UV map.

If a native duplicated modifier shares helper attributes, select it and click **Make UVW Instance Independent** before routing, rebuilding pipe coordinates, or transforming islands. Existing modifiers can be upgraded without changing their legacy attribute names. Use manual topology routing for all modifier stacks. Routing/island presets, checker preview and normal transfer remain object-level. Bake in stack order.

## Vertex Group Mask (1.0.68)

In Modifier Properties > UVW Box Map — Settings & Tools, enable Use Vertex Group, choose a mesh vertex group, and set Weight Threshold (default 0, strictly greater than threshold). Only complete faces whose vertices all pass the threshold are mapped. Invert maps the complementary faces. An invalid or empty group name selects nothing when the mask is enabled. Disable the mask to map the whole object. Existing UVs outside the selected faces are preserved; if a new UV map is created, unselected corners start at zero. Island orientation and reset are restricted to the selected faces. Fit, topology routing, checker preview and normal transfer still operate on the full object; the mask restricts UV writes, not geometry or materials. Existing modifiers: click Repair / Upgrade UVW Modifier to expose the new inputs. This release is based on 1.0.66, without the experimental custom stack.



## Compatibility (1.0.72 onward)

One package targets Blender 4.5–5.1 using legacy modifier ID properties and Blender 5.2+ using RNA modifier inputs. Both branches retain independent per-modifier values and bind UI fields directly to the modifier. The projection graph revision is unchanged. The checker-removal control remains available after deleting the last UVW modifier.


## Submission safety update (1.0.73)

Automatic topology routing has been removed to prevent changes outside Undo and background mesh hashing. Press Route Topology Seams manually to refresh routing. Existing routed attributes remain intact. The optional live seam overlay uses an on-demand, read-only timer to extract evaluated mesh data; the draw callback uploads/draws cached GPU geometry. Click the refresh icon next to seam overlay options after a transient failure. The evaluation still runs on Blender's main thread and may be noticeable on dense meshes.

Use Mesh Normals > Clean Orphaned Normal Sources to remove ownerless, unreferenced generated planes. This is explicit and undoable; linked or referenced helpers are skipped. The normal-source lookup and some Python topology/vertex-group loops remain unchanged. Interactive viewport controls and Undo require manual testing.
