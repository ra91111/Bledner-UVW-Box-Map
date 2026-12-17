UVW Box Map 1.0.78 — Edit Mode and UV target safety
==================================================
Maintainer: Peter Gatchev. Target minimum: Blender 4.5.0.
See CHANGELOG.md and ASSET_LICENSE.txt.
New modifiers automatically initialize missing native UVs on editable single-user meshes. For existing modifiers use Initialize Native UV Layer in Object Mode.
1.0.73: Automatic routing removed. Use Route Topology Seams manually.
Live seam overlay CPU work is deferred; refresh with the overlay refresh button.
Clean Orphaned Normal Sources is available under Mesh Normals.
Historical notes below describe behavior of earlier versions.

UVW Box Map 1.0.45 — collapsed advanced seam settings
Existing modifiers: use Repair / Upgrade UVW Modifier in Object Mode. Expand Advanced Seam Settings to access the unchanged seam controls.

UVW Box Map 1.0.42 — corner initialization
========================================
Target: Blender 5.2 LTS / 5.3. GPL-3.0-or-later.
Install the ZIP via Preferences > Add-ons > Install from Disk.
For existing modifiers: Repair / Upgrade UVW Modifier in Modifier Properties.
Save a backup of production scenes before upgrading.

This revision preserves the v1.0.40 projection methods and seam controls.
Changes: cached GPU seam batches; selective cache invalidation; shared node
calculations; routing dialog invocation; routed-seam toggle migration;
registration rollback; shared mesh bake guard; routing attribute validation;
reduced Python allocation for pipe corner data.

Known limits: box projection cannot guarantee clean global edge loops; routed
seams are calculated on demand. Re-route after geometry or rotation changes.
Rebuild pipe UVs after topology changes. Pipe requires continuous quad rings;
unsupported topology falls back to cylindrical mapping. Editable spline mode
supports a single open round-beveled spline. Planar projection can overlap
front/back faces and stretch steep relief; it does not straighten arbitrary
silhouettes. Existing UV channels may be overwritten when deliberately selected.
The live seam overlay reads final evaluated UVs, including downstream modifiers.

Validation: 28 standalone algorithm checks, Python compilation and ZIP/manifest
checks. Blender runtime and GPU performance have NOT been tested in this build
environment. Before production use, test enabling/disabling, all five modes,
modifier upgrades, UV channels, undo/redo, save/reopen, corner snapping, rotation,
scale, live seams, routing, curve baking and mesh baking on representative assets.

1.0.42: new mesh modifiers start at local minimum bounds by default,
retaining 3 x 3 x 3 size. Disable Start Projection at Object Corner in
preferences to restore origin-centered placement. Snap Projection to Object
Corner realigns existing Box/Plane projections without resizing or rotating.
Plane uses the midpoint of the bounds along its unused axis. Bounds corners
need not coincide with a real vertex on irregular shapes.

Quick Size Presets: 0.5, 1, 1.5, 2, 2.5, 3, 4, 4.5 m in Modifier Properties and optional N-panel. Box and Plane presets preserve the minimum projection corner; other modes preserve the center.

1.0.46: Sphere size now controls UV tiling explicitly. The 3 m default
retains the original angular mapping. U scales inversely with the mean
X/Y diameter, V with Z diameter. Nonuniform dimensions also affect angular
projection. Fractional repeats may expose the longitude seam. Upgrade older
modifiers to regenerate the node graph.

1.0.47: cached edge/turn costs, boundary-only routing, bounded multi-size
quad strip proposals, consistent seam-energy acceptance and bulk coordinate
and normal extraction. Routing capture bypasses the UV write branch in the
new node revision; upgrade existing modifiers to enable that optimization.
Standalone regular quad-grid benchmark (10,000 faces): 0.557 s to 0.119 s,
133 initial seam edges to 100 for both implementations. This is not a
Blender runtime or GPU benchmark. Routing remains on demand and is not a
globally optimal solver. Reroute after changes to topology or rotation.

1.0.48: Route settings are now stored per object. Enable Use Routed Seams and Live Routed Seams for automatic updates on the active mesh in Object Mode, after a configurable debounce. The face limit protects dense meshes; manual routing remains available. Live writes cached face attributes on the main thread (not a separate undo step). Disable live routing for long edit sessions or if the solver causes a pause. Advanced Routing exposes passes, seam length, distortion cost, junction cost, strip length and crease preference. No node group upgrade is necessary for 1.0.47.

1.0.49: Box topology routing adds Seams on Sharp Edges (off by default), Sharp Angle (60 degrees), and Include Marked Sharp. Repair / Upgrade UVW Modifier first, then route again, or enable Live Routed Seams. Uses a cached face-domain integer U chart offset, preserving periodic texture phase but potentially changing UDIM tile assignments. Non-separating marked cuts may require extra connecting seams. Does not mark base-mesh seam flags. Disabling the feature and rerouting clears offsets. Applies only to routed Box mapping, not other modes. Sharp detection uses local mesh dihedral angles and marked Sharp edges.

1.0.50: Marked Seams Only in Box routing. Upgrade modifier first. Uses one projection axis per connected marked-seam chart, suppresses automatic cuts and sign flips. Incomplete non-separating cuts are reported, not extended. Curved charts may stretch, overlap or mirror; integer offsets may change UDIM tiles. Live routing tracks seam flags.

1.0.51: Use Sharp Angle independently toggles automatic angle cuts. Disable it and keep Include Marked Sharp enabled to cut only manually marked Sharp edges within the sharp-cut feature. Existing settings retain previous behavior by default. Reroute or enable live routing to apply. Automatic projection boundaries may still occur; Marked Seams Only is a separate mode.

1.0.52: Routing reports specific blockers and offers Prepare and Route Seams with confirmation. This can move UVW first, enable viewport visibility and make shared mesh data independent. Disabled preceding modifiers no longer block routing. Live routing never changes the stack or mesh ownership automatically.

1.0.53 — Optional checker preview
Use Show Checker Preview in UVW Box Map — Tools.
Use Material Preview shading. The bundled A1–H8 image is packed
into the blend file when first used. The preview uses a separate viewport-only
Geometry Nodes modifier at the end of the stack; original materials are not
edited. Hide Checker Preview before baking. The active object's preview follows
changes to the target UV name through the existing update timer in Object Mode.
Remove the preview modifier before uninstalling if no longer needed. Do not
apply the preview modifier. The checker included in 1.0.62 is a new procedural CC0 asset; see ASSET_LICENSE.txt.

1.0.54: Mesh Normals tools write custom split normals to single-user editable meshes in Object Mode. Use Undo to restore prior custom normals and smooth flags. Reset returns directions to automatic, not previous custom normals. Downstream modifiers may alter the result.

1.0.55: Auto Plane Normal Transfer creates a hidden source plane and native Data Transfer modifier, Custom Normals only. Auto uses the plane projection orientation or the thinnest local bounding-box axis. F9 adjusts direction, flip and strength. Uses object-local transfer coordinates. Re-run to refresh the source plane. Use the native modifier Apply command if permanent normals are desired; review modifier order first. Existing direct mesh normal tools remain available.

1.0.56: Auto Plane Normal Transfer fits an area-weighted best-fit plane to original mesh triangles, including baked rotations. Chooses facing direction from surface area, with deterministic fallback for ambiguous front/back. Source is a single flat quad at the outward extent, aligned to the target transform. F9 Flip Direction resolves ambiguity. Re-run after mesh changes.

1.0.57: Auto Plane Normal Transfer reuses one owned source object per target, even after applying or removing the transfer modifier. Refreshes its mesh data and orientation. Removes legacy direct Apply Flat Plane Normals and Reset to Automatic Normals tools. Existing duplicate source objects are not deleted automatically.

1.0.59: Per-object checker U/V repeat controls and optional custom checker image. Load an image in Blender and select it in Custom Checker; clear it to restore the bundled checker. Actual UV coordinates are unchanged.

Version 1.0.60 — UV Island Orientation
In Modifier Properties > UVW Box Map — Tools > UV Island Orientation,
choose Vertical or Horizontal to align the long axes of connected UV islands.
Flip X (U) and Flip Y (V) mirror each island around its own UV bounds center.
Reset Orientation removes the stored per-corner transforms. No baking needed.
Existing modifiers are upgraded automatically on first use. Object Mode, mesh
objects and single-user mesh data are required. Place UVW Box Map above other
enabled modifiers. Reset/reorient after changing projection, target UV set or
mesh topology. Rotating islands can create overlaps; this is not a packing tool.

Version 1.0.61 — Directional UV splitting
Enable Split by Direction, then click Horizontal or Vertical. The default
45-degree threshold separates neighboring elongated UV faces with different
principal directions, even when coplanar. Ambiguous near-square faces inherit
an adjacent direction. This is a geometric heuristic, not semantic wood-part
recognition. No mesh seams or topology are modified. Prevent Overlap arranges
island bounding boxes in a row or column with a configurable gap, preserving
texel density and allowing coordinates outside the 0–1 tile. It does not fix
self-overlap inside a single island. Flip X/Y preserve the individual centers.
Reset Orientation before changing the split threshold or recomputing from the
original projection. Settings are per object and applied on button click.



## Multiple UVW Box Map modifiers (1.0.69)

Click the **+** button beside the modifier selector in Settings & Tools to add another instance. Select each modifier from the dropdown, then set its projection, UV map, transform and vertex group. The viewport gizmo follows the selected instance (enable Show Box Gizmo for that instance). On the same UV map, the lower enabled modifier wins on overlapping faces; use non-overlapping groups to preserve earlier projections. An unmasked later modifier overwrites the entire UV map.

If a native duplicated modifier shares helper attributes, select it and click **Make UVW Instance Independent** before routing, rebuilding pipe coordinates, or transforming islands. Existing modifiers can be upgraded without changing their legacy attribute names. Live topology routing is paused with multiple UVW modifiers; use manual routing. Routing/island presets, checker preview and normal transfer remain object-level. Bake in stack order.

## Vertex Group Mask (1.0.68)

In Modifier Properties > UVW Box Map — Settings & Tools, enable Use Vertex Group, choose a mesh vertex group, and set Weight Threshold (default 0, strictly greater than threshold). Only complete faces whose vertices all pass the threshold are mapped. Invert maps the complementary faces. An invalid or empty group name selects nothing when the mask is enabled. Disable the mask to map the whole object. Existing UVs outside the selected faces are preserved; if a new UV map is created, unselected corners start at zero. Island orientation and reset are restricted to the selected faces. Fit, topology routing, checker preview and normal transfer still operate on the full object; the mask restricts UV writes, not geometry or materials. Existing modifiers: click Repair / Upgrade UVW Modifier to expose the new inputs. This release is based on 1.0.66, without the experimental custom stack.


1.0.71 audit follow-up: Checker preview no longer synchronizes on the background timer. When the selected UV channel changes, use Refresh Checker UV Set in Settings & Tools, or toggle the checker off and on. Live seam routing remains opt-in and writes outside a separate Undo step; disable it for Undo-sensitive work. Empty/missing seam overlays are cached until invalidation. The first overlay rebuild still evaluates the mesh. Blender runtime validation remains pending.
