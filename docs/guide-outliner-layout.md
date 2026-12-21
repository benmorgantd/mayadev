# Guides in the outliner: separating the guides from the pins and helper nodes

**Status:** Proposal, for the author's sign-off. Nothing here is built. Touches D93 (guides) and D97 (guide handling). It is a RigModules scene change, so the page belongs in RigModules `design/` once it is accepted (it is in mayadev `docs/` now because the RigModules branch it would sit on, `guide-pin-types`, is not mine to edit). Read first: RigModules `docs/guides.md` ("What is in the scene"), `design/skeleton-guides.md`, `design/guides-authoritative.md`, `design/guide-pin-types.md`.

## The wish

Select a guide in the Maya outliner or the viewport, and have one outliner row per guide, nested by which guide hangs from which. The pins and the helper nodes the system needs (sockets, plane, roll pins, drawing) live somewhere else, so they do not bury the guides. With that, the Guides tab's tree is redundant: the outliner is the tree, and the properties panel follows what is selected.

## What the scene is today (read from a live scene, `wing` as a Left chain of 6 with `mirror`)

```
|guides_00_M_GDE                         set root, a transform
  |wing_00_L_GDE                         the guide's FIRST PIN, a rigControlNode: the handle, carries the guide's transform
    |wing_00_L_GDE_draw                   a transform, under it wing_00_L_GDE_drawShape (rigDraw)
    |wing_00_L_GDE_pin1 ... _pin5         the other pins (rigControlNode)
    |wing_00_L_GDE_roll                   shared roll pin
      |wing_00_L_GDE_roll0 ... _roll5     per-joint roll pins (non-planar chains)
    |wing_00_L_GDE_socket0 ... _socket5    one transform per joint, driven by the solver (offsetParentMatrix)
      (the first pin of each guide that hangs from joint j is a child of socket j)
  |wing_00_R_GDE                         the mirror follower: a root transform, with its own _socket<j> and _draw, no pins
wing_00_L_GDE_solver                      a rigGuide node (DG only, not in the DAG)
```

What this shows, and what the rest of the system relies on (`GuideScene.cpp`, `readGuides`, about lines 640 to 710 and 960 to 1000):

- **A guide is its first pin.** There is no separate guide transform. The guide's name is the handle's name, and `renameRigGuide`, `deleteRigGuide`, `createRigGuide(parent=)` and every other command take that name.
- **The guide hierarchy is the DAG.** A child guide's first pin is a child of the parent guide's joint socket, so the child's world matrix is the parent joint's. `readGuides` reads `guide.parent` from the DAG parent of the first pin (`findSocketOwner`). Moving a parent guide carries its children. Only a cycle is refused.
- **Pins are what the user moves in the viewport**, so they are interaction nodes, not only helpers. What is pure helper: sockets, the limb plane transform, the draw transform and shape, the solver (not a DAG node at all).
- **A follower** (`wing_00_R_GDE`) is not listed by `getRigGuides` and has no pins.
- **Selection mapping in mayadev** (`GuidesModel._selected_guides`) is by name: a selected node belongs to the guide whose name it equals or starts with followed by `_`. That is why a pin, a socket or the handle all pick the same row, and why a follower picks none.
- Nothing in the C++ sets `inheritsTransform` or `hiddenInOutliner`.

## Why the obvious move is risky: reparenting changes the computation

Moving the pins into another group changes what they are relative to. A node's world matrix is its local matrix, then its `offsetParentMatrix`, then its parent's world matrix when `inheritsTransform` is on. The guide hierarchy works because the child guide's pin sits under the parent's socket. If the pins move to a "helpers" group and nothing replaces that parenting, a child guide stops following its parent joint, and the saved file's `parent` (read from the DAG) is lost: `readGuides` would warn "saved as a root guide" for every guide. So whatever moves must keep the parent-socket relationship in some form, and `inheritsTransform` is the switch that decides which form.

## The three options

### A. Outliner only: hide the helpers, change no DAG

Set `hiddenInOutliner` (a standard dag attribute) on sockets, the plane, the draw transform, and the non-handle pins and roll pins, when they are made. The DAG, the computation, the file, `getRigGuides` and every command stay as they are. The outliner shows `guides_00_M_GDE`, then each guide's handle, nested.

- **Unverified, and decides everything:** whether Maya shows a child of a hidden node in the outliner, and where. A child guide's handle hangs under a *socket*, so if hiding the socket hides its subtree, the guide hierarchy vanishes with it, and this option is dead. I tried to check it in a GUI Maya and could not: the outliner is a custom widget (`TpanelDagOutliner`), it has no item model to read, and its screenshot was empty in a scripted session. It needs a person to look at one scene, a ten minute spike (below).
- Cost if it works: tiny (one attribute at creation, one pass on load, one for guides already in a scene). Breaks nothing.
- Limit: the handle is a pin, so the "guide" row is still a pin (a sphere), and the viewport still shows every pin. Fine: that is what the user moves.

### B. A proxy guide hierarchy, the computing hierarchy left alone

Add one light transform per guide, in a new top group (`guides_view_00_M_GRP`?), nested like the guides, with no children that compute. The existing pin and socket hierarchy keeps computing where it is, and is hidden or put in its own top group. The proxy has `inheritsTransform` off, so a proxy's parent proxy cannot move it, and its `offsetParentMatrix` is connected from the handle's world matrix, so it sits on the guide in the viewport. Selecting a proxy in the outliner selects the guide (mayadev maps it by name or a message connection to the handle); selecting a pin in the viewport maps to the guide as now.

- Computation: unchanged, because nothing that computes is reparented and nothing reads the proxies. The proxies are read only by the UI and `renameRigGuide`, `deleteRigGuide` and `duplicateRigGuide` (they must keep them in step).
- Two nested trees exist, one of them hidden. Two things now say "who is the parent of whom": the proxies and the sockets. They must be kept equal on `createRigGuide(parent=)`, a hand reparent in the outliner (today a drag of a handle onto a socket is how Maya's own `parent` reparents a guide), delete, rename, duplicate, mirror and `setRigGuideMirror`. That sync is new code in C++ and a new way for the scene to be inconsistent. A hand reparent of a proxy must be refused or must reparent the real handle.
- The saved file and `readGuides` need not change (they keep reading the real hierarchy).

### C. Split the real hierarchy: pins in a helper group, parented by matrix

Put every pin and helper in a helper group, flat or per guide, and turn the guide parentage into a connection: the handle's `offsetParentMatrix` takes the parent socket's `worldMatrix`, with `inheritsTransform` off on the handle. This gives the same world matrix as the DAG parent (the local matrix is applied first, then the offset, in both), so the relative placement is unchanged. The guide group then holds one row per guide.

- Largest change: `readGuides`, `createGuides`, `findSocketOwner`, `renameRigGuide`, `deleteRigGuide`, `duplicateRigGuide`, the follower code, `Resize`'s child handling (it reparents children to a new socket) and mirror all use the DAG parent today. Every one of them would read the connection instead.
- Behaviour risk: a cycle is no longer refused by `reparent` but shows up as a dependency cycle at evaluation; and the guide-moving behaviour ("moving the first pin carries its pins and children") now depends on the matrix connections being right, rather than on the DAG, so a hand `parent` command in the outliner no longer reparents a guide. That drag is today's way to rehang a guide, and is documented.
- I do not recommend it: the user's goal is a readable outliner, and C pays a computation and file-format risk for the same picture B gives.

## `inheritsTransform`: the trade-off, in one place

| | Left on (today) | Off |
|---|---|---|
| A guide's world matrix | local, offset, then its parent's world | local, then its own offset only |
| A child guide follows its parent's joint | yes, by the DAG | only if a matrix connection carries it (option C) |
| Moving the set root or a parent guide carries the children | yes | no, unless connected |
| What `inheritsTransform` off is good for | | a proxy node that must not be moved by a group it sits in (option B's proxies, a "view" group), and a helper that must stay where its matrix puts it |
| Cost | | a node with it off ignores its DAG parent's move: a bug source if it is used on anything the author expects to carry |

Use it only on nodes that are read-only views (B's proxies). Never on a pin or a handle (that is option C, with its costs).

## What moves, what breaks

| Thing | A (hide) | B (proxies) | C (matrix parenting) |
|---|---|---|---|
| Guide nodes in the DAG | no move | proxies added, rest not moved | handles move to a helper group |
| `getRigGuides` | no change | no change (reads the solver) | the `parent` key reads a connection |
| Saved guide files | no change | no change | none if `readGuides` is updated, none to the format, but old scenes need a migration |
| `createRigSkeletonFromGuides`, `createRigMarkersFromGuides` | no change | no change | read through `readGuides`, so only if it is updated |
| Mirror followers | no change (their sockets and draw are hidden the same way) | proxy for the Left guide; the follower has none, as it has no row today | follower's anchors under the helper group |
| mayadev selection mapping | no change | add: a proxy name maps to its guide | helper-group pin names still prefix-match |
| A guide hung by Maya's `parent` in the outliner | works as today | the user drags a proxy: it must reparent the handle (new callback or refusal) | no longer works |
| Rename and delete | no change | proxies renamed and deleted in step | no change in the commands, new traversal |
| Scenes already open | one pass sets the attribute | one pass makes the proxies | a scene migration, plus a version bump |
| `createRigGuidesFromSkeleton` | no change | makes proxies | makes the new layout |

## Recommended path

1. **Spike A, by hand, now (10 minutes, no code in RigModules):** in a GUI Maya make a hierarchy `root > guideA > socketA > guideB > socketB > guideC`, set `hiddenInOutliner` on both sockets, and look at the outliner. If `guideB` and `guideC` still show, nested under `guideA` and `guideB` (or flat), the problem is solved with attributes alone. Also check that Show > Shapes, the outliner's filter and Maya's selection highlight do not undo it, and that a pin picked in the viewport reveals its handle with Show Selected.
2. **If the spike passes: build A** (an attribute on helper nodes at creation, in `GuideScene.cpp`, plus the same on load). It needs no sign-off beyond this page, no format change, no migration. The Guides tab can keep its tree or hide it later; its properties panel already follows the viewport and outliner selection.
3. **If the spike fails: build B**, and tell the author what it adds (the sync points above) before starting. Do not build C unless the author wants hand `parent` removed as the way to rehang a guide.
4. **Either way, mayadev:** the Guides tab keeps its tree for now. When the outliner view is what the author works in, the tree becomes an optional section (it is the same `CollapsibleSection` the Presets list uses). No mayadev change is needed first.

## Questions for the author

1. Is the guide row a pin acceptable, or must it be a node of its own (B or C)? A is the only option that leaves the handle as the guide.
2. Should a follower (`wing_00_R_GDE`) show a row, as a node the user can select? Today it picks no guide in mayadev.
3. Is it fine to keep rehanging a guide with Maya's own `parent` in the outliner (A, and B with a callback), or is a command wanted?
