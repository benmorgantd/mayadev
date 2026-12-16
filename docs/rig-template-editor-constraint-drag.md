# Rig Template Editor: setting up constraints by dragging (design, not built)

Status: proposal for the author's sign-off. Nothing here is implemented. Sibling page: [`rig-template-editor.md`](rig-template-editor.md) (what the editor does now).

## 1. What it is today

- A constraint or pose solver is a **pill** under its target module (`items.PillItem`, one line, label `base name · driver count`). Selecting a pill draws its **driver edges** (`graph.DRIVER`, amber, from the driver's socket to the pill's left anchor). Edges are hidden otherwise (`show_constraint_edges`).
- Modules connect by dragging a socket onto a plug or the reverse (`NodeItem.mousePressEvent` -> `scene.begin_connect` -> `finish_connect` -> `connectRequested` -> `window._on_connect` -> `edit.connect` through `apply_edit`, one undo step). A drop on a module body but not on a port opens `port_chooser`.
- Everything about a constraint's drivers is in the sidebar: `DriverList` rows (ref chooser, label, weight) -> `edit.set_constraint_drivers`, which rewrites the whole list. Target: a `FilterCombo` or `JointSelector` -> `edit.set_constraint_target`.
- Known gaps: a drop on a pill is treated as a drop on its module (the pill is a child of the `NodeItem`, and `finish_connect` only looks for a `NodeItem`), so a socket cannot be dropped on a pill. The driver list is ordered, with a weight and a label per row, and the graph says nothing about either.

## 2. Principles

1. The pill is the constraint's **drop target for drivers**, the way a plug is for parents. A driver is a socket dragged onto it.
2. Order, weight and label are properties of the *list*, not of the edges. The graph shows them on a **driver card** under the selected pill; edges only say where each driver comes from.
3. One gesture, one undo step, one `edit` call. The sidebar and the graph call the same functions, so they cannot disagree about a rule.
4. Refuse what is certainly wrong with a one-line reason in the status line (as `connectRefused` does). Accept what only the build can judge and mark it with a problem on the pill.
5. No second copy of RigModules' tables. Sockets and plugs come from the schema (`node.socket_choices`, `graph.ref_choices`).

## 3. The pill and its card

```
 module  arm_00_L_MOD
 +--------------------------+
 o start            end  o  |
 o ik               ...      |
 +--------------------------+
  (o)( armSpace · 2    )(o)      <- pill: driver-in port left (hollow), target handle right
                                    one pill per constraint under the target module
 selected:
  (o)( armSpace · 2    )(o)
   +-----------------------------------------+
   |  Orient                           mirror|   <- card, floats over the scene (no layout change)
   |  = World    layout_00_M_MOD.end  [0.00] x|   o-- edge
   |  = Chest    spine_00_M_MOD.end   [1.00] x|   o-- edge
   |  drop a socket here to add a driver     |
   +-----------------------------------------+
```

- **Pill**: gains a hollow port on its left (the drop point for drivers, today's `anchor()`), and a small plug glyph on its right, the **target handle**. A pill with errors keeps its red outline.
- **Card**: appears under a selected pill, painted by a `DriverCardItem` (child of the pill, high z, does not take part in layout so nothing moves when you select). One row per driver in list order: grip, label, ref, weight, remove. Each row has its own edge end, so edges fan out to the rows instead of one anchor. Below LOD 0.5 the card is not drawn (as pill text hides at 0.35) and the pill alone takes drops.
- Inline editing uses a transient `QLineEdit` or `QDoubleSpinBox` placed over the row in the view's viewport, not a `QGraphicsProxyWidget` (focus and style problems in a GUI Maya; compare the `addAction(text)` trap in memory notes). Weight also scrubs by dragging horizontally on its cell.
- Solvers get the same card with their columns: `source`, `weight` (above 0), `space` (matrix mode); float mode shows `control.channel` rows and takes no socket drops.
- Colours only from `theme` (`GRAPH_PILL_*`, `EDGE_DRIVER`, `GRAPH_SELECT`, `GRAPH_ERROR`); the card fill and the drop-hint colours are new `theme` tokens if the existing ones do not fit, never literals. Tooltips and the help text for the gestures go through the `helpmenu` helpers (`add_action(menu, text, slot, tip)`), and the gestures are listed in the Help entry of the editor.

## 4. Interactions

| # | Gesture | Result | Edit (all via `window.apply_edit`, one undo step) |
|---|---|---|---|
| 1 | Drag a socket, drop on a **pill or its card** | Adds a driver, last in the list, label and weight unset | `edit.add_driver(template, name, ref)` |
| 2 | Same, dropped **between two card rows** | Inserts at that position | `edit.add_driver(..., index=i)` |
| 3 | Drag a row's grip up or down in the card | Reorders; a drop line shows | `edit.move_driver(template, name, old, new)` |
| 4 | Drag a row out of the card, release on empty canvas | Removes the driver (also the row's x, and Delete on a selected driver edge) | `edit.remove_driver(template, name, index)` |
| 5 | Drag the socket end of a driver edge onto another socket | Replaces the driver's ref, keeps label and weight | `edit.set_driver_field(..., "driver", ref)` |
| 6 | Double-click label or weight, or scrub the weight | Sets it; empty label or cleared weight returns to the default | `edit.set_driver_field(template, name, index, "label"/"weight", value)` |
| 7 | Drag the pill's **target handle** onto a plug of a module | Retargets; the pill moves under that module and stays selected | `edit.set_constraint_target` (solver: `edit.add_solver_target`) |
| 8 | Same, dropped on a module body | `port_chooser` lists the plugs that can take it | as 7 |
| 9 | Ctrl+drag a socket onto a plug | New constraint on that plug with that driver; a type menu first | `add_constraint` + `set_constraint_target` + `add_driver` as one `apply_edit` |

Notes:
- Rows are addressed by **index**, not ref: the same ref may appear twice with different labels, and the list is ordered.
- Order has meaning: with weights unset the first driver is the active one (RigModules defaults: first 1, the rest 0). The card tooltip says so, and a reorder that changes the first driver names it in the status line.
- When adding the second driver to a constraint with `mirror: true`, the new row opens its label editor, because RigModules needs explicit labels there (`docs/templates.md`, "Driver labels").
- Scrubbing shows the value live and pushes **one** command on release; a label edit pushes on commit.
- The existing Delete action (`delete_selected`) learns to delete a selected driver edge (one row), as it already deletes a selected connection.
- 9 is optional (phase 3). Shift already means matrix parent on a connection drag, so Ctrl is free.

## 5. What a drop means, and what is refused

Order of hit testing in `finish_connect`: pill/card row first, then the module. A drop on a pill never reaches the module's plug chooser.

**A socket dropped on a constraint pill** (1, 2):

| Case | Result |
|---|---|
| Socket of another module, pill has a `target` plug | Added |
| Socket of the pill's own target module | Refused: "A module cannot drive its own child plug." (`targetControl`: allowed only for an earlier control of the same module, which a socket cannot name, so also refused here; use the sidebar) |
| The same ref is already a driver | Refused: "Already a driver. Give it a label in the card to add it twice." (labels are unique per constraint, the default is the ref) |
| Layout `end` | Added (a normal World driver) |
| Matrix-only socket (`aim`, ReverseFoot `ankle`) | Added (valid driver, never a DAG parent) |
| Module downstream of the target module (it depends on what the constraint feeds) | Added, and the pill gets a problem: "It would be its own driver through ...". Module level is a conservative test, so this does not refuse (see questions) |
| Pill has no target yet | Added; the missing target is already a problem |
| Dropped on a **solver** pill, mode `float` | Refused: "A float driver is control.channel." |
| Dropped on a solver, matrix mode | Added as `source`, weight and space unset |
| Dropped on a collision or remap | These are not pills and take no sockets: falls through to the module chooser as today |

**A plug dropped on a pill**: refused, "Drag a socket to a pill. A plug takes its parent from a socket." The reverse of a parent drag, because a plug is never a driver.

**The target handle** (7, 8):

| Drop on | Result |
|---|---|
| A plug with a control | Retarget |
| A matrix-only plug (`is_controlless`) | Refused: "This plug has no control." |
| A plug another constraint already targets | Refused: "Another constraint already targets X." (a solver: "a plug is the target of one solver at most") |
| A plug of a module that is one of the constraint's drivers | Refused: same own-plug rule, other direction |
| `pole` / `settings` of a TwoBoneIk (take no constraint) | Refused when the schema says so (see 6); until then accepted and flagged by validation |
| A control with no plug (FkChain control after the first) | Cannot be dropped on: the graph has no control rows. Keep `targetControl` in the sidebar (open question) |
| Empty canvas | Nothing, no edit |
| Solver pill | The plug is **added** to `targets`; Alt replaces the list; dragging a target edge off removes one |

Refusals go to the status line and the cursor shows not-allowed. While dragging, valid pills pulse the select colour, refused ones dim: `scene._light_drop` already lights a node, so it learns the pill and asks `graph.driver_refusal(...)`.

## 6. Candidates from RigModules, no copies

| Need | Source today | Gap and proposal |
|---|---|---|
| Sockets and plugs of a module | `schema.ports(type, args)` -> `Node.socket_choices`, `plug_choices`, `graph.ref_choices` | None. The drop uses what the dragged socket already is |
| Plugs with a control | `is_controlless` from `Port.matrixOnly` | None |
| Constraint types | `schema.constraint_types()` | None |
| **Driver catalog entries** (`spine_00_M`, the TwoBoneIk IK handle, ...) | Not in the schema. Today the sidebar chooser lists sockets only and catalog names are typed by hand | **Ask RigModules** to add the catalog per module to `getRigTemplateSchema(moduleType, moduleArgs)["ports"]`' sibling (`"catalog": [names]`, with `portsComplete`), since names derive from control names. The card's ref editor and a pill context menu "Add driver > module > entry" then use it |
| Plugs that take no constraint (TwoBoneIk `pole`, `settings`) | Prose in `templates.md` only | Ask for a flag on the port (`"constrainable": false`) so the drop can refuse |
| `getRigConstraintCandidates` | Takes a built control (`hero:arm_00_L_CTRL`), so it cannot answer for a template that has no rig | Not used for template editing. Optional later: with a built rig active, "Check against rig" calls it per constraint to catch cycles the template cannot see. Its cycle rule is the authority |

The refusal logic (own module, duplicate, float, plug rules) lives in one Maya-free function in `core/rigtemplate/graph.py`:
`driver_refusal(graph, pill_id, ref, index=None) -> str | None` and `target_refusal(graph, pill_id, plug) -> str | None`. The sidebar choosers filter with the same functions. The module-level downstream check is added to `_check_constraint` as a problem, so it also shows for hand-written templates.

## 7. New `edit.py` functions

All are thin: they read the entry's rows, change the list, and call the existing `set_constraint_drivers` / `set_solver_drivers`, so cleaning (drop empty rows, keep only set keys) stays in one place. Each takes the entry `name` and works for constraints and solvers (the row key is `driver` or `source`).

- `add_driver(template, name, ref, index=None)`
- `remove_driver(template, name, index)`
- `move_driver(template, name, old, new)`
- `set_driver_field(template, name, index, key, value)` (`driver`/`source`, `label`, `weight`, `space`; None clears)
- `add_solver_target(template, name, target)` and `remove_solver_target` over `set_solver_targets`

`EditError` for an index out of range or a duplicate label. The window validates with a trial copy first, as `_on_connect` does, and refuses without pushing. The new-constraint gesture composes existing functions in one `apply_edit` callable. No template key, name or shape changes, so saved templates are unaffected; no RigModules change is needed for phases 1 and 2.

## 8. Phases

1. Socket -> pill drop (1), refusal functions, `add_driver`, status messages. Edges and the sidebar already show the result.
2. Driver card: rows, reorder, remove, inline label and weight (2 to 6).
3. Target handle (7, 8) and Ctrl+drag new constraint (9). Solver targets.
4. Needs RigModules: catalog and `constrainable` in the schema.

## 9. Failure modes

- **No plugin loaded**: no schema, so only the ports the template names exist; drops of named sockets still work, the module chooser and type menu are empty and say why. Nothing is checked.
- **Pill under a collapsed group or minimal node**: not hit-testable; selecting the group does not open a card. Expand first (status hint).
- **Zoomed out**: pill and card below the LOD limits are not drawn; the pill hit area stays, enlarged while a drag is active.
- **Drop covered by a card**: the card takes it (adds a driver). Cards close on deselect, and while a connection is dragged cards of other pills are hidden so they never hide a node.
- **Mirrored constraints**: the ref written is the authored module's socket; the edge says `via_mirror`. Dragging from a mirrored (R) side is not possible, the graph shows only authored modules. Mirror with several drivers and a missing label is a problem, already planned for `check`.
- **`parent:` drivers**: no edge, so the row shows the text with an "other rig" tag. Label and weight editable, reorder and remove work, ref only by typing.
- **Unresolved ref** (module deleted or renamed by hand): row red, remove works, `remove_module` already drops drivers on delete.
- **Last driver removed**: allowed in the template (it is only a problem there; RigModules' "keeps one driver" is a built-rig rule), the pill goes red.
- **Undo during a drag**: Ctrl+Z is ignored until release. After undo or redo `scene.load` rebuilds all items and the card, so index-addressed rows never point at stale data. The selected pill stays selected via `select`.
- **Retarget moves the pill to another module**: the view frames the pill after the edit; the card stays open.
- **Float values**: weights are `float`, clamped 0..1 for constraints, above 0 for solvers; a bad typed value reverts the editor with a message, no edit.

## 10. Tests to write (with the build)

Maya-free (`tests/core`, extending `test_maya_rigtemplate_edit.py`, `_graph.py`, `_constraints.py`, `_solvers.py`):
- each new edit function: add, insert, remove, move (including to the ends), duplicate ref, same ref with two labels, out-of-range, solver rows (`source`, `space`), unknown keys survive.
- `driver_refusal` and `target_refusal`: every row of the section 5 tables, with and without a schema.
- the downstream-module problem and the mirror-label problem.
- round trip: edit then `build_graph` gives the expected DRIVER edges in order.

Qt (`test_maya_rigtemplate_editor_view.py`, `_inspector.py`, offscreen, `port_chooser` replaced as today):
- drop on a pill (simulated `finish_connect` at the pill centre) adds a driver and does not open the chooser; drop beside it still connects.
- one `QUndoStack` command per gesture, undo restores template and selection; scrub = one command.
- card row hit tests, reorder, remove by drag out, Delete on a driver edge.
- refusal messages reach `connectRefused`.
- sidebar and graph show the same list after either edits it.
- a GUI-Maya check for the transient editors, per the PySide notes.

## 11. Open questions for the author

1. **Card or no card?** I propose a floating card on the selected pill for order, weight and label. The alternative is to keep those only in the sidebar and make the graph do add, remove and target only. The card is the bulk of the work (phase 2).
2. **Downstream check**: refuse a driver whose module is downstream of the target module, or accept and flag? Module level is conservative (a TwoBoneIk `pole` plug and `end` socket are different paths), so I lean on flag, not refuse.
3. **Default weight on drop**: leave it unset (first driver 1, rest 0 by RigModules' defaults) or write 0 for a driver added after the first, as `addRigConstraintDriver` does on a built rig? I propose unset.
4. **Label on a drop**: leave blank (label defaults to the ref), or prefill from the module's base name (`spine`) so the animator sees `space_spine`? Blank is the truth of the template; prefill is friendlier.
5. **`targetControl`** (controls with no plug): keep sidebar-only, or ask RigModules to list the controls per module so the card can offer them?
6. **RigModules schema additions** (catalog per module, `constrainable` per plug): OK to request them? Phase 4 depends on it.
7. **Ctrl+drag to create a constraint** (9): wanted, or does Add > constraint plus a drag cover it?
8. **Solver targets**: handle adds to the list, Alt replaces. Fine, or one gesture only?
9. **Edges always visible?** Edges still show only for the selected pill by default. With the card, should the card's rows show a small `module.socket` tag so edges are not needed to read it?
