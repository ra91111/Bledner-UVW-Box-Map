# Changelog

## 1.0.81 - Overlay caching and validation

- Share cached seam positions between areas in the same window and separate retry timing from draw data. Defer missing viewport requests and evict one cache entry at a time.
- Remove empty, local, unreferenced helper collections from the active scene during orphan cleanup.
- Compare island transforms numerically with a downstream topology change and exercise the Bake confirmation in a windowed Blender job.

## 1.0.80 - Nested helper cleanup

[Run 11](https://github.com/ra91111/Bledner-UVW-Box-Map/actions/runs/50072757386) passed all 48 algorithm tests and the Blender 4.5.0, 5.0.0, 5.1.0, 5.2.5 and 5.3.0 jobs.

- Recognize indirect scene membership for generated helpers inside collections. Preserve helpers still referenced by other objects or datablocks.
- Supersedes 1.0.79, which failed the owner deletion regression in GitHub Actions run 10.

## 1.0.79 - Bake and export safeguards

- Confirm replacement of existing UV coordinates in the UI and guard shape keys.
- Add an undoable scene checker cleanup tool and export warnings.
- Group new normal-transfer planes in UVW Normal Helpers for export filtering.
- Clean unused local projection groups after upgrade and report rollback failures.
- Reduce redundant island updates and distinguish viewport seam requests.
- Extend CI to Blender 5.0 and 5.1 and add release safety regressions.

## 1.0.78 - UV safety and Edit Mode

[GitHub Actions run 9](https://github.com/ra91111/Bledner-UVW-Box-Map/actions/runs/50070392005) passed 48 Python tests and all three Blender jobs. Local Blender 4.5.18 and 5.3.1 also passed. Eevee background checks on 5.3.1 matched across modes. Interactive viewport behavior remains a manual check.

- Keep the 1.0.77 fix for the default UVMap target.
- Avoid non-UV name conflicts during initialization. Protect existing UVs and skip shared meshes.
- Check blank, oversized and conflicting names before baking with the add-on, including names entered in native modifier fields.
- Add regression tests for Edit Mode, duplicate modifiers, shared meshes and invalid targets.

## 1.0.77 - UV target validation

Adding a modifier now succeeds when the target already matches the socket default. The operator verifies the resulting UV name and keeps automatic native UV initialization.

## 1.0.76 - Automatic native UV initialization

- Initialize missing native UV layers when explicitly adding a modifier to editable single-user meshes. Preserve existing maps, protect shared data and roll back on failure.

## 1.0.75 - Eevee compatibility test

- Add explicit undoable native UV layer initialization for missing target UV maps. Existing maps and shared mesh data are protected.

## 1.0.74 - Edit Mode visibility test update

- Enable Edit Mode and edit cage visibility for newly created mesh modifiers.
- Expose both visibility controls and respect Edit Mode visibility in overlays.
- Existing modifier settings are preserved.

## 1.0.73 — Submission and safety update

- Remove automatic topology-routing scene writes and persistent polling. Use the existing undoable Route Topology Seams action after geometry or rotation changes. Live UV projection and evaluated seam visualization remain available.
- Defer evaluated mesh extraction and CPU seam calculations outside the viewport draw callback, through a bounded, on-demand read-only timer queue. GPU batch creation remains in draw context.
- Add explicit seam overlay refresh and clear pending work on invalidation/unregister.
- Add confirmed, undoable cleanup for local ownerless UVW normal-source helpers; skip referenced, linked and fake-user objects.
- Preserve the 4.5 minimum, node graph revision, vertex group masks, multiple modifiers and native UI.
- Update documentation, standalone tests, compatibility smoke test and publication assets.

## 1.0.72 — Blender 4.5 compatibility

- Add shared legacy ID-property / modern RNA modifier input adapter.
- Bind the entire add-on UI to version-appropriate per-modifier inputs.
- Preserve legacy vector storage and numeric types, and tag changed legacy inputs for reevaluation.
- Lower manifest minimum to Blender 4.5.0 for compatibility testing.
- Keep checker preview removal accessible if the last mapping modifier is removed.
- Keep the existing projection graph revision, multi-instance support and native modifier stack.
- Add twelve standalone tests and a Blender compatibility/checker smoke test. 45 standalone tests passed.
- Previous 1.0.71 passed official validation and two smoke tests on Blender 5.3.1; 1.0.72 subsequently passed all five automated checks on Windows Blender 4.5.16 LTS, 5.2.5 LTS and 5.3.1 (user-provided reports).

## 1.0.71 — Audit follow-up

- Cache empty, missing-layer and failed seam overlay evaluations until invalidated.
- Remove automatic checker scene writes from the routing timer; explicit undoable Refresh Checker UV Set action.
- Remove unnecessary package-local file permission and unused preference/global declaration.
- Warn that opt-in live routing writes outside separate Undo steps; preserve existing mapping behavior and node graph revision.
- Blender runtime tests and official validation remain required.

## 1.0.70 — Submission audit and optimization

- Bulk complete-face vertex group masking, preserving threshold and invert behavior.
- Reuse socket lookup tables within modifier conflict checks, routing fingerprints and UI drawing.
- Avoid computing a routing fingerprint after manual routing when live routing is disabled; throttle settled live routing checks to once per second.
- Checker synchronization no longer changes native active modifier selection and tolerates missing UV Map inputs.
- Avoid redundant visibility assignments after seam capture; add copyright metadata.
- Retain projection graph revision 32 and native modifier interface; no changes to other add-ons.
- Standalone tests expanded; Blender runtime and official validation remain required.

## 1.0.69

- Add multiple UVW Box Map modifiers to the same object. The Settings & Tools selector and its + button target individual modifiers; native modifier selection is used when available.
- Separate projection transforms, UV channels, vertex-group masks and generated pipe, seam and island attributes. New modifiers share the node graph, not the helper attribute names.
- Native duplicates that share helper attributes can be separated using Make UVW Instance Independent, which copies existing helper data before editing.
- Manual seam routing and island transforms can work after earlier UVW-only modifiers; other enabled preceding modifiers still require the existing stack-order checks. Live routing is paused in multi-UVW stacks. Routing and island operator presets remain object-level.
- Existing modifiers retain their legacy attribute names when upgraded. Projection revision 32. Native modifier UI and Modifier List remain unchanged.
- Added eight standalone selection/namespace regression tests and an unexecuted Blender multi-instance smoke test.

## 1.0.68

- Based on 1.0.66; no custom stack override.
- Optional vertex group mask with whole-face selection, weight threshold and invert.
- Existing UVs outside the mask are preserved in all projection modes.
- Island orientation and reset restrict writes to masked faces.
- Upgrade existing UVW modifiers to projection revision 31 while retaining settings.

## 1.0.66

- Unified projection transform and UV map inputs, advanced seam settings and existing tools in the Settings & Tools panel. The fields edit the original modifier RNA values directly.
- Set a high panel order to request placement after the modifier stack. The native modifier can be collapsed while using the combined panel. Native modifier UI and Modifier List remain unchanged.
- No Geometry Nodes revision change or scene migration. Blender runtime placement and UI behavior still require verification.

## 1.0.65

- Register UVW Box Map in Blender’s native Add Modifier > Edit category, using the UV Project icon. Fall back to the root Add Modifier menu when the category is unavailable. Menu callbacks are removed on unregister.
- Third-party replacement menus may require their own integration; no monkey-patching of other add-ons.

## 1.0.64

- Added adjustable screen-space Snap Radius (12–120 pixels, default 56) for Vertex and Grid.
- Added X-Ray Active Vertices: cached bulk projection of active evaluated mesh vertices, including occluded vertices; near-coincident targets prefer the front vertex. Active mesh has priority.
- Expanded silhouette ray search for other objects and dense meshes; respects viewport visibility. Evaluated meshes above 250,000 vertices fall back to surface picking to bound cache costs.
- Larger corner hit area and snap marker; previous free dragging, Move/Fit and modifier keys retained.
- Added six standalone screen-space picking tests. Geometry Nodes revision unchanged.

## 1.0.63

- Corner handles now move freely at the original view depth when no snap candidate is found, updating the projection and UVs during the drag.
- Added screen-distance grid attraction, nearby vertex ray fallback, and a visible snap/free marker.
- Hold Shift to bypass snapping; Ctrl still switches Vertex/Grid. Release confirms free or snapped motion; Esc/right-click restores initial size and offset.
- Preserved Move and Fit behavior, including the opposite corner and inactive plane axis.
- Geometry Nodes revision unchanged.

## 1.0.62

- Vectorized UV island edge matching using bulk mesh reads; retained non-manifold matching and deterministic direction splitting.
- Used union-by-size when joining islands and avoided an unnecessary full affine array copy.
- Reused ring centers, centerline segment lengths and bend weights during adaptive pipe seam selection.
- Cached viewport projection guide GPU batches until projection parameters or object transform change.
- Avoided redundant update tags and redraws when moving, scaling or snapping to an unchanged projection value.
- Slowed the inactive live-routing/checker synchronization polling interval to one second; preserved active live routing and its settling delay.
- Avoided writing disabled modifier visibility flags during routing capture.
- Updated maintainer metadata and documented bundled checker file access.
- Replaced the previous checker with an original procedural CC0 checker to avoid unverified third-party asset rights.

The Geometry Nodes projection revision remains unchanged (30); no scene migration is required solely for these optimizations. Blender runtime, viewport/GPU, and official extension CLI validation have not been performed in this environment.
