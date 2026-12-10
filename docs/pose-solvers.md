# Pose Solvers editor

A docked window (RigModules menu, panels, **Pose Solvers**; `bmaya.maya_ui.posesolvers.show_window`) for authoring the poses of a rig's pose solvers (RigModules D98, its design `rbf-and-remap.md` section 8.2 and its page `docs/pose-solver.md`). It calls only RigModules commands, plus one write of control channels for Go to Pose (below).

## Layers

| Layer | Module | Holds | Test |
|---|---|---|---|
| core (no Maya, no Qt) | `bmaya.core.posesolvers` | `PoseSolverSession`: the solvers of a scene, the selected solver and poses, every edit and the command it sends, undo chunks, the ghosts. `commands` is injected | `tests/core/test_core_posesolvers.py`, plain Python, over `tests/core/fake_posesolver_commands.py` |
| maya | `bmaya.maya.posesolvers` | `make_session()`: `maya.cmds`, the active rig's namespace, the asset's `poses/` folder | by hand in a GUI Maya |
| maya_ui | `bmaya.maya_ui.posesolvers` | The window, thin: it shows the session, and each button is one session call | `tests/core/test_maya_posesolvers_view.py`, mayapy offscreen, no plugin |

## The window

- **Toolbar:** the rig's namespace, **Ghosts** (a toggle: `showRigPoseSolvers` / `hideRigPoseSolvers`), **Save**, **Load**, Refresh.
- **Solvers:** name, mode, status. A status that is an id mismatch or an error is red.
- **Poses:** name, kind (Base, Combo, Undefined) and a live weight bar. **Add** (an undefined slot), **Combo** (the 2 to 4 selected base poses, captured now), **Rename** (also a double click), **Remove** (confirms; several at once, combos first), **Mirror to** (named for the other side's solver, off with none in the scene).
- **Detail** of the first selected pose: drivers, combo parents and fixups as read from the solver. **Go to Pose** and **Capture**.
- The window reads the scene every 250 ms while it shows, so the bars move with the rig and an undo, a redo or an edit made elsewhere shows.
- Every edit shows the ghosts again when they are on (the pose display is a snapshot). Closing, or destroying, the window hides them.

## Design answers

**(a) Go to Pose is in this window.** The pose's `controlPose` snapshot is stored for this: capture is a two step job (pose the rig, move the ghosts), and returning to a pose to refine it or to capture a combo is the commonest repeat. The animation pose tools read markup-keyed `*.controlpose.json` files, which this snapshot is not, so they cannot take it. RigModules has no command that applies a stored snapshot, so Go to Pose sets the snapshot's channels on `<namespace>:<control>` itself, in one undo chunk, keying nothing. This is the one place the editor writes plugs. It is off for a pose with no snapshot.

**(b) Combo parents are picked by multi-select in the pose list.** Select 2 to 4 base poses and press **Combo**: only then is the button on, so a wrong parent (an undefined pose, a combo, five poses) cannot be picked, and no dialog is needed. The name is asked, and the combo is captured at once, since `combo` needs `capture`. A combo's parents cannot be changed afterwards (the command has no such edit): remove it and add it again. **Capture** on a combo passes its parents again.

**(c) Solvers are found with `cmds.ls(type="rigPoseSolver")` and grouped by namespace.** The window shows one namespace at a time: the active rig's (the session listens to `ActiveRigTracker.changed`) unless the user picked another in the combo, which stays picked until the active rig changes. Ghosts follow the namespace. A scene with no rig, or rigs with no solvers, lists nothing. A solver sits in the rig's namespace, so `showRigPoseSolvers(namespace=...)` takes the same one.

**(d) Undo: one edit, one undo step.** Each edit is wrapped in an undo chunk that holds the command and the `showRigPoseSolvers` that redraws the display, so one Ctrl + Z takes both back, and the display returns to the state before. The poll then picks the undo up. Load is one chunk. Save is not undoable and makes no chunk; the status line says what it wrote. The queries make none.

## What each command is assumed to do

The RigModules docs are the source. These are the places they do not say enough, so the code assumes and a GUI Maya with the plugin has to confirm (none of this was run against the real plugin):

1. `getRigPoseSolver` returns `drivers` and `targets` as lists whose items are an id string, or an object with `id`, `source`, `name` or `target`. The docs show `[...]`.
2. `poses` is `{"version": 1, "poses": [...]}` with each pose `{name, drivers, fixups, combo, controlPose}`; a pose's kind is read from that (a `combo` list is a combo, a non-empty `drivers` is base, otherwise undefined). `weights` maps pose name to a number, and a pose missing from it is 0.
3. `status` is `""` or `ok` when healthy; a status containing `mismatch`, `error`, `fail` or `invalid` is shown as a problem.
4. `controlPose` keys are control names without the namespace, each a map of channel name to number, as in the pose file example.
5. Solver node names from `cmds.ls` (short names, `ns:name`) are accepted by every command, and the side token of a solver name is `_L_` or `_R_` (the naming convention), so the twin is found by swapping it.
6. `setRigPose` with `capture=True` on an existing undefined pose captures it, and with `combo` on an existing combo captures it again (the docs say an existing pose is captured again).
7. `mirrorRigSolverPose` replaces a pose of the same name on the other solver (documented) and keeps the name, so the window selects the pose on the source solver afterwards.
8. `showRigPoseSolvers` is safe to call again with ghosts already out (documented: a ghost that exists stays), and `hideRigPoseSolvers` with none is not an error.
9. `saveRigSolverPoses` accepts a path in forward slashes and makes the folder; the window starts the dialog in `<asset folder>/poses` (D98).
