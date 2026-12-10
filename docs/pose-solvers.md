# Pose Solvers editor

A docked window (RigModules menu, panels, **Pose Solvers**; `bmaya.maya_ui.posesolvers.show_window`) for authoring the poses of a rig's pose solvers (RigModules D98, its design `rbf-and-remap.md` section 8.2 and its page `docs/pose-solver.md`). It calls only RigModules commands, plus one write of control channels for Go to Pose (below).

## Layers

| Layer | Module | Holds | Test |
|---|---|---|---|
| core (no Maya, no Qt) | `bmaya.core.posesolvers` | `PoseSolverSession`: the solvers of a scene, the selected solver and poses, every edit and the command it sends, undo chunks, the ghosts. `commands` is injected | `tests/core/test_core_posesolvers.py`, plain Python, over `tests/core/fake_posesolver_commands.py` |
| maya | `bmaya.maya.posesolvers` | `make_session()`: `maya.cmds`, the active rig's namespace, the asset's `poses/` folder | by hand in a GUI Maya |
| maya_ui | `bmaya.maya_ui.posesolvers` | The window, thin: it shows the session, and each button is one session call | `tests/core/test_maya_posesolvers_view.py`, mayapy offscreen, no plugin |

## The window

- **Toolbar:** the rig's namespace, **New solver** (below), **Ghosts** (a toggle: `showRigPoseSolvers` / `hideRigPoseSolvers`), **Save**, **Load**, Refresh.
- **Solvers:** name, mode, status. A status that is an id mismatch or an error is red.
- **Poses:** name, kind (Base, Combo, Undefined) and a live weight bar. **Add** (an undefined slot), **Combo** (the 2 to 4 selected base poses, captured now), **Rename** (also a double click), **Remove** (confirms; several at once, combos first), **Mirror to** (named for the other side's solver, off with none in the scene).
- **Detail** of the first selected pose: drivers, combo parents and fixups as read from the solver. **Go to Pose** and **Capture**.
- The window reads the scene every 250 ms while it shows, so the bars move with the rig and an undo, a redo or an edit made elsewhere shows.
- Every edit shows the ghosts again when they are on (the pose display is a snapshot). Closing, or destroying, the window hides them.

## New solver

**New solver** makes a pose solver on the active rig (the picked namespace, if you picked one) without hand-writing a template. It is the way from an empty window to a solver whose poses can be authored. The dialog asks for:

| Field | What it takes |
|---|---|
| **Name** | `<camelCaseName>_<##>_<L\|R\|M>_CON`, such as `shoulderFix_00_L_CON` (RigModules `docs/naming.md`). It starts as the first free `poseFix_00_M_CON`, and the first target you add suggests one (`deltoidHelperFix_00_L_CON`) until you type your own. A name that is not in the convention, or that the rig's solvers already have, is refused in the dialog |
| **Mode** | `matrix` (drivers are sockets or controls, measured as motion since rest) or `float` (drivers are control channels) |
| **Drivers** | One or more. Matrix: a socket id like `armFk_00_L_MOD.start`, and an optional `space` socket whose frame the motion is measured in. Float: a `control.channel` id like `armFk_00_L_CTRL.rotateZ`, and no space |
| **Targets** | One or more child plugs, like `deltoidHelper_00_L_MOD.start`. A plug is the target of one solver at most, and a module cannot drive its own child plug: both are refused in the dialog |

The pickers list the rig's real sockets (the candidates `getRigConstraintCandidates` gives, asked of one control per module) and control channels (`rigmodules.query.get_channels`). They are editable, so an id can be typed. RigModules has no query for a module's child plugs, so the target picker comes from a table of the module types' plugs (`bmaya.core.posesolvers.CHILD_PLUGS_BY_MODULE_TYPE`, from `docs/modules.md`): a plug it lacks (a ReverseFoot's) is typed. Ids carry no namespace, as in a template; one typed with a namespace has it dropped.

Create builds the entry (`bmaya.core.posesolvers.build_solver_entry`, checked before anything is sent) and calls `createRigPoseSolvers` through `bmaya.maya.posesolvertools.create_pose_solvers`, the function Create Pose Solvers (menu) uses too. It is one undo step with the ghosts shown again. The new solver is selected in the list. No `mirror` key is made: the command does not accept it, so make each side's solver.

**It is in the scene only.** A solver made here is not in the rig's template, so a rebuild from the template loses it. After creating, the window says so and offers **Copy template entry**: the solver's exact `poseSolvers` entry as JSON on the clipboard, to paste into the template's `poseSolvers` list by hand. Nothing here writes a template file.

```json
{
  "name": "deltoidHelperFix_00_L_CON",
  "drivers": [
    { "source": "armFk_00_L_MOD.start", "space": "spine_00_M_MOD.end" }
  ],
  "targets": [
    "deltoidHelper_00_L_MOD.start"
  ]
}
```

## Not built yet: the rig template editor

Solvers created from the window are scene-only, and pasting the entry into the template is a manual step. A tool that **writes the rig template** (so a solver, and later other rig data, is authored once and kept) is an important design of its own, and has **not been designed**. This window deliberately stops short of it. Such a tool would have to settle at least: what it writes (one entry, or the whole template, and which file of which asset variant); how it round-trips with the JSON the builder reads (key order, comments, formatting, keys it does not know, a `poseFile` path relative to the asset); how it interacts with `mirror` and `parentStructure` (a mirrored entry has one source of truth, and a solver's targets depend on the module graph); undo and versioning (a file write is not an undo step, and asset saves keep local versions); and how it stays consistent with the scene it also changes (the template, the built rig and a solver made by hand disagree until a rebuild).

## Design answers

**(a) Go to Pose is in this window.** The pose's `controlPose` snapshot is stored for this: capture is a two step job (pose the rig, move the ghosts), and returning to a pose to refine it or to capture a combo is the commonest repeat. The animation pose tools read markup-keyed `*.controlpose.json` files, which this snapshot is not, so they cannot take it. RigModules has no command that applies a stored snapshot, so Go to Pose sets the snapshot's channels on `<namespace>:<control>` itself, in one undo chunk, keying nothing. This is the one place the editor writes plugs. It is off for a pose with no snapshot.

**(b) Combo parents are picked by multi-select in the pose list.** Select 2 to 4 base poses and press **Combo**: only then is the button on, so a wrong parent (an undefined pose, a combo, five poses) cannot be picked, and no dialog is needed. The name is asked, and the combo is captured at once, since `combo` needs `capture`. A combo's parents cannot be changed afterwards (the command has no such edit): remove it and add it again. **Capture** on a combo passes its parents again.

**(c) Solvers are found with `cmds.ls(type="rigPoseSolver")` and grouped by namespace.** The window shows one namespace at a time: the active rig's (the session listens to `ActiveRigTracker.changed`) unless the user picked another in the combo, which stays picked until the active rig changes. Ghosts follow the namespace. A scene with no rig, or rigs with no solvers, lists nothing. A solver sits in the rig's namespace, so `showRigPoseSolvers(namespace=...)` takes the same one.

**(d) Undo: one edit, one undo step.** Each edit is wrapped in an undo chunk that holds the command and the `showRigPoseSolvers` that redraws the display, so one Ctrl + Z takes both back, and the display returns to the state before. The poll then picks the undo up. Load is one chunk. Save is not undoable and makes no chunk; the status line says what it wrote. The queries make none.

## What each command is assumed to do

The RigModules docs are the source. These are the places they do not say enough, so the code assumes and a GUI Maya with the plugin has to confirm (none of this was run against the real plugin):

0. `createRigPoseSolvers` returns the new solver's node names, `namespace:name` as `ls` shows them, and `getRigConstraintCandidates` ids have no namespace (the docs' example). The New Solver pickers rely on both.

1. `getRigPoseSolver` returns `drivers` and `targets` as lists whose items are an id string, or an object with `id`, `source`, `name` or `target`. The docs show `[...]`.
2. `poses` is `{"version": 1, "poses": [...]}` with each pose `{name, drivers, fixups, combo, controlPose}`; a pose's kind is read from that (a `combo` list is a combo, a non-empty `drivers` is base, otherwise undefined). `weights` maps pose name to a number, and a pose missing from it is 0.
3. `status` is `""` or `ok` when healthy; a status containing `mismatch`, `error`, `fail` or `invalid` is shown as a problem.
4. `controlPose` keys are control names without the namespace, each a map of channel name to number, as in the pose file example.
5. Solver node names from `cmds.ls` (short names, `ns:name`) are accepted by every command, and the side token of a solver name is `_L_` or `_R_` (the naming convention), so the twin is found by swapping it.
6. `setRigPose` with `capture=True` on an existing undefined pose captures it, and with `combo` on an existing combo captures it again (the docs say an existing pose is captured again).
7. `mirrorRigSolverPose` replaces a pose of the same name on the other solver (documented) and keeps the name, so the window selects the pose on the source solver afterwards.
8. `showRigPoseSolvers` is safe to call again with ghosts already out (documented: a ghost that exists stays), and `hideRigPoseSolvers` with none is not an error.
9. `saveRigSolverPoses` accepts a path in forward slashes and makes the folder; the window starts the dialog in `<asset folder>/poses` (D98).
