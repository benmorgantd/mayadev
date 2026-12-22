# Guides in the outliner: separating the guides from the pins and helper nodes

**Status:** Decided and built (2026-12-21): the leaf-hiding alternative below, in mayadev (`GuidesModel.hide_helpers`, run when the Guides tab reads the scene). The rest is the record of the options. Option B (proxies) is not built. Touches D93 (guides) and D97 (guide handling). It is a RigModules scene change, so the page belongs in RigModules `design/` once it is accepted (it is in mayadev `docs/` now because the RigModules branch it would sit on, `guide-pin-types`, is not mine to edit). Read first: RigModules `docs/guides.md` ("What is in the scene"), `design/skeleton-guides.md`, `design/guides-authoritative.md`, `design/guide-pin-types.md`.

## The wish

Select a guide in the Maya outliner or the viewport, and have one outliner row per guide, nested by which guide hangs from which. The pins and the helper nodes the system needs (sockets, plane, roll pins, drawing) live somewhere else, so they do not bury the guides. The properties panel follows what is selected. **Amended by the author:** the tree may not become fully redundant, so it stays as one way to select. The tools that were on its right-click menu (Add Guide, Duplicate, Rename, Delete, Create Guides from Skeleton, Mirror, Fit Lengths) are in the Guides tab's **Tools** menu and act on the guides selected in the scene, wherever they were picked. They must keep working, and clean up after themselves, when guides and pins live in separate hierarchies.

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
- Nothing in the C++ sets `inheritsTransform`. It colors each guide node in the outliner by role and hides the later pins, the draw transforms and limb planes.

## Why the obvious move is risky: reparenting changes the computation

Moving the pins into another group changes what they are relative to. A node's world matrix is its local matrix, then its `offsetParentMatrix`, then its parent's world matrix when `inheritsTransform` is on. The guide hierarchy works because the child guide's pin sits under the parent's socket. If the pins move to a "helpers" group and nothing replaces that parenting, a child guide stops following its parent joint, and the saved file's `parent` (read from the DAG) is lost: `readGuides` would warn "saved as a root guide" for every guide. So whatever moves must keep the parent-socket relationship in some form, and `inheritsTransform` is the switch that decides which form.

## The three options

### A. Outliner only: hide the helpers, change no DAG

Set `hiddenInOutliner` (a standard dag attribute) on sockets, the plane, the draw transform, and the non-handle pins and roll pins, when they are made. The DAG, the computation, the file, `getRigGuides` and every command stay as they are. The outliner shows `guides_00_M_GDE`, then each guide's handle, nested.

- **Spike result (2026-12-21, GUI Maya, a floating outliner panel grabbed from the screen): it fails.** With `root > guideA > socketA > guideB > socketB > guideC` and `hiddenInOutliner` on both sockets, the outliner shows `root > guideA` and nothing below: hiding a node hides its whole subtree, so `guideB` and `guideC` vanish. Hiding a leaf node (a pin with no children) works. A guide hangs under a socket, so A cannot show the guide hierarchy. Option A is dead; it could still hide the leaf pins and the draw transform, which is not what the wish asks for.
- Cost if it had worked: tiny (one attribute at creation, one pass on load, one for guides already in a scene). Breaks nothing.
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

## Selection mapping and the tools' cleanup, under each option

**The rule the tools follow today.** A tool acts on `GuidesModel.selected`, the guides the scene selection touches (a node belongs to the guide whose name it equals or starts with, then `_`). It reads the scene again before it acts, so a tree row, an outliner pick and a viewport pick are the same thing. Each tool is one RigModules command per guide, in one undo step: `duplicateRigGuide`, `renameRigGuide` (one guide), `deleteRigGuide`, `setRigGuideMirror`, `fitRigGuideLengths`, `createRigGuidesFromSkeleton`. The tools hold no cleanup rule: the commands do, and the split must keep it there.

**Mapping the selection to guides.** A: unchanged (every node, handle, pin or helper, carries the guide's name). B: the same, plus a proxy name maps to its guide. C: the same by name, since helper nodes keep the guide's name as a prefix. A selected follower, or a node of one, maps to its Left guide in every option (today it maps to nothing, which is a gap this page asks to close: the tools would then act on the Left guide, as `renameRigGuide` already asks of the user). A selection that is only a hanging helper such as a `_socket` is the guide's too.

**Decided (author):** deleting a guide deletes the guides hanging from it, with their pins, followers and markers. There is no re-parenting. This is what `deleteRigGuide` does today, so no command changes, and the Delete tool's tool tip says so.

**What each tool must leave, in each option** (the target is "no orphan helper node, one undo step"):

| Tool | Must do | A (hide) | B (proxies) | C (matrix parenting) |
|---|---|---|---|---|
| Delete | Remove the guide's pins, roll and plane nodes, sockets, draw transform and shape, solver, its follower (all its nodes), and every node of the guides hanging from it, or hand those guides to a new parent | Today's `deleteRigGuide` already does this by the DAG: deleting the handle deletes the pins, sockets and draw under it. No change | Also delete the proxy, and proxies of the deleted children and follower. A proxy left with no handle is an orphan, so the command removes it, and a delete callback is not relied on | The handle no longer owns its pins and sockets by the DAG, so the command must delete them by name or by message connection, and the child guides by the connection (`offsetParentMatrix` sources), not by `childrenOf(socket)` |
| Hanging guides on delete | Decided: they are deleted with it (rule above) | Their proxies go too | Found by the matrix connection, deleted the same way |
| Duplicate | Copy the guide and every guide under it, its follower, with the lowest free index, selected afterwards | Unchanged | Also make the proxies, in the same place in the proxy tree | Copy the helper group, and re-point the copied children's matrix sources at the copied sockets, not the originals (a likely bug if done by name) |
| Rename | Rename every node of the guide and its follower, the guides under it staying under it | Unchanged (the name is the prefix of every node) | Also rename the proxy, and the tools' name mapping must not see a half-renamed set | Unchanged by name, but anything that finds nodes by message connection must still resolve after the rename |
| Create from Skeleton | Make guides, then their helpers, in the layout | Unchanged | Make proxies too | Make the new layout |
| Mirror On or Off | Make or bake the follower with its sockets, draw and wiring | Unchanged | The follower has no proxy today (it is not a guide row); baking it into its own guide must then make one | Follower anchors in the helper group |

**Undo.** Each command is one undo step (a single `MDagModifier` plus attribute edits). A tool over several guides is a loop of them: the panel's `apply_calls` wraps its loop in one chunk, and the model's Delete, Duplicate, Mirror and Fit Lengths loops are wrapped the same way (`undo_chunk`). B and C add nodes to every one of these commands, so each must stay inside its own one modifier, or a half-deleted scene is left on a failure.

**What the split changes the most.** A follower, a proxy and a child guide are three things that can be left behind by a delete that follows the wrong relationship. Under A there is nothing new to leave. Under B the proxies are the new orphan risk. Under C the DAG no longer owns what a delete must remove. That is the strongest argument for A, then B, and against C.

## Recommended path

1. **Spike A: done, failed** (see option A). A needs no further work.
2. **Build B**, which needs the author's go-ahead first: it adds a proxy transform per guide and the sync points listed under B (create with a parent, hand reparent, delete, rename, duplicate, mirror), all in RigModules `GuideScene.cpp` and its commands. Do not build C unless the author wants hand `parent` removed as the way to rehang a guide.
3. **Alternative to B, no scene change:** a dedicated outliner view in mayadev is what the Guides tab tree already is. If B's sync cost is not wanted, keep the tree as the guide-shaped view and only hide the leaf helpers (pins other than the handle, roll pins, draw) with `hiddenInOutliner`, which the spike shows works.
4. **Either way, mayadev:** the Guides tab keeps its tree as one way to select, and its Tools menu (already built, acting on the scene selection) is how the tools run. The multi-guide Tools loops are already one undo chunk. No other mayadev change is needed first.

## Questions for the author

1. Is the guide row a pin acceptable, or must it be a node of its own (B or C)? A is the only option that leaves the handle as the guide.
2. Should a follower (`wing_00_R_GDE`) show a row, as a node the user can select? Today it picks no guide in mayadev.
3. Is it fine to keep rehanging a guide with Maya's own `parent` in the outliner (A, and B with a callback), or is a command wanted?

## Built: hide the leaf helpers (the author chose it over B)

`GuidesModel.hide_helpers` sets `hiddenInOutliner` on each guide's non-handle pins and draw transform (the roll pins stay shown, since an author turns them to fix a joint's orientation), and on every socket that has no guide under it. A socket with a guide under it stays shown (the spike: hiding it would hide the guide), so the outliner shows `guides > arm > arm_socket2 > hand`, one socket row per hanging guide. It runs on every read of the tab, so a socket that gains or loses a hanging guide is shown or hidden; it is not undoable and changes only the outliner row. Checked by eye in a GUI Maya (the screenshot showed exactly that tree) and by a real-plugin test. Limits: it runs only while the Guides tab reads the scene, so guides made by a command with the tab closed stay unhidden until it next shows; a Right follower's sockets and draw are not hidden. The proper home is RigModules `GuideScene.cpp` at creation, which is not mine to edit.
