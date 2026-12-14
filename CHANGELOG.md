# Changelog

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
