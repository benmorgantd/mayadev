# Pose Solvers editor

A docked window (RigModules menu, panels, **Pose Solvers**; `bmaya.maya_ui.posesolvers.show_window`) for authoring the poses of a rig's pose solvers (RigModules D98, its design `rbf-and-remap.md` section 8.2 and its page `docs/pose-solver.md`). It calls only RigModules commands (`getRigPoseSolverCandidates` and `setRigPose(fromControls=True)` among them), plus one write of control channels for Go to Pose (below).

## Layers

| Layer | Module | Holds | Test |
|---|---|---|---|
| core (no Maya, no Qt) | `bmaya.core.posesolvers` | `PoseSolverSession`: the solvers of a scene, the selected solver and poses, every edit and the command it sends, undo chunks, the ghosts. `commands` is injected | `tests/core/test_core_posesolvers.py`, plain Python, over `tests/core/fake_posesolver_commands.py` |
| maya | `bmaya.maya.posesolvers` | `make_session()`: `maya.cmds`, the active rig's namespace, the asset's `poses/` folder | by hand in a GUI Maya |
| maya | `bmaya.maya.posesolvertools` | The tools of the RigModules menu's pose solvers submenu, and the helpers the window shares (`create_pose_solvers`, `edit_solver_interactive`, `delete_solver_interactive`) | `tests/core/test_maya_posesolvertools.py`, mayapy |
| maya | `bmaya.maya.posefiles` and `assethandlers.PoseFilesHandler` | The scene side of the pose files (what each solver holds, where its file is, Save and Load) through the `poses` file type's handler, shared with the Asset Editor's Poses row ([`assets.md`](assets.md#pose-files)) | `tests/asset/test_maya_asset_poses.py`, mayapy |
| maya_ui | `bmaya.maya_ui.posesolvers` | The window, thin: it shows the session, and each button is one session call | `tests/core/test_maya_posesolvers_view.py`, mayapy offscreen, no plugin |

## The window

- **Menu bar.** **Tools** holds what is needed now and then: Select Target Controls (the controls of the selected solver's targets, to pose them), Save Poses to Asset, Load Poses from Asset, Save Poses As, Load Poses From, Mirror All Poses to Twin, Copy Poses to Solver, Solver Settings, Copy Template Entry, Create Solvers from File (a template, a list of `poseSolvers` entries, or the `<name>.rigsolver.json` saved beside a pose file; scene only; a pose file itself is refused in plain words), Check Solver, Print Solver and Print Remap (to the log and the status line). Each is described under *Mirroring, copying and settings* below. **Help** opens this page and the RigModules pages it relies on (`pose-solver.md`, `remap.md`, `templates.md`, `commands.md`) in the default app; an entry is off when the install has no copy of the page. The same Tools-and-Help layout is the rule for the editors (`.claude/rules/ui.md`).
- **Toolbar:** the rig's namespace, **New solver** (below), **Ghosts** (optional, off to start: a toggle: `showRigPoseSolvers` / `hideRigPoseSolvers`), **Zero** (every control of the rig back to rest, one undo step: the pose tools' Zero, on this rig whatever is selected) and Refresh.
- **Solvers:** name, mode, status. A status that is an id mismatch or an error is red.
- **Poses:** name, kind (Base, Combo, Undefined) and a live weight bar. **Double click a pose to go to it** (Go to Pose). **Add** (an undefined slot), **Combo** (the 2 to 4 selected base poses, captured now), **Rename** (F2 too), **Remove** (confirms; several at once, combos first), **Mirror to** (named for the other side's solver, off with none in the scene).
- **Pose file.** A line under the solver list names the selected solver's file in the asset (`poses/<solver>.rigposes.json`, or the template's `poseFile`) and how it stands: saved, scene differs, not saved, file missing, stale, unreadable or mirrored ([`assets.md`](assets.md#pose-files)). Red for a missing, stale or unreadable file. It shows only for a rig built from an asset. **Tools > Save Poses to Asset** and **Load Poses from Asset** use that file with no dialog (the same save and load as the Asset Editor's Poses row: the old poses folder is kept as a local version; Load is one undo step). Each asks first when it would replace something (a file, or poses edited in the scene). **Every save of poses also writes the solver beside them**, `poses/<solver>.rigsolver.json` (a list of one `poseSolvers` entry: name, mode, drivers with space and weight, targets, kernel, radius; no `poseFile`, never the template), because a pose file holds poses and the ids they name, not the solver. After a new scene and a rebuild the rig has no solver unless its template lists one, and Load Poses is off until there is one: use **Create Solvers from File** on that `.rigsolver.json` (or on the pose file, which finds it beside it), then **Load Poses from Asset**. To keep the solver across rebuilds, paste its entry (**Copy Template Entry**, after a save) into the rig template's `poseSolvers`: the editor never writes the template. A solver the template mirrors has no file of its own: save its other side. **Save Poses As...** and **Load Poses From...** still ask for any file.
- **Detail** of the first selected pose: drivers, combo parents and fixups as read from the solver. **Go to Pose** and **Capture**.
- The window reads the scene every 400 ms while it shows, so the bars move with the rig and an undo, a redo or an edit made elsewhere shows. A weight that moved less than the two decimals shown is not a change.
- The ghosts are not needed to author a fixup (below); they stay for the pose display (the weight bars) and for a fixup moved by hand. They are drawn as the `Pivot` shape (three flat double arrows, one per axis, so they show direction) at half opacity, not RigModules' orange sphere: the editor sets `shapeType` and `wireframeAlpha` on the `*_ghost` nodes when it shows them, and leaves a ghost alone once it is styled. Display only.
- Every edit shows the ghosts again when they are on (the pose display is a snapshot).
- **Closing the window.** Closing it, destroying it (a docked window goes with its workspace control, often with no close event) or Maya exiting hides the ghosts and stops the 400 ms timer. On Maya's exit the window is also closed and deleted before Maya takes its Qt windows down (`host.delete_at_maya_exit`, [`framework.md`](framework.md#host)), and its dialogs with it; left for the teardown, a docked window crashes Maya at exit.

## Capturing a pose

One **Capture** does both halves, in one command (`setRigPose capture=True, fromControls=True`): it reads the **drivers as they are now** (the pose's location) and **the targets' own controls** (its fixups: the control's offset from rest), then puts each moved control back to rest in the same undo step. So:

1. **Add** a pose (an undefined slot), and select it.
2. **Pose the rig** so the drivers are where this pose should be. A matrix pose needs the drivers off rest (capturing at rest is an error).
3. **Pose the target's control** (translate, rotate, scale) to where the target should sit, as an animator would. **Tools > Select Target Controls** selects them. No ghost is needed. A target whose control is left at rest keeps its fixup, so a capture with no move records the location only.
4. **Capture.** To refine later, double click the pose (Go to Pose), pose a control again and **Capture again**: the new offset is added to the stored fixup, and the drivers are read again from the rig as it is then, so go to the pose first.

RigModules refuses the capture, and changes nothing, in two cases; the window shows each in the status line and the log, with the fix:

| Refused | Fix |
|---|---|
| A target's ghost and its control are both moved | Put one back: set the ghost to 0 (or hide the ghosts), or put the control back to rest |
| A moved control has a translate, rotate or scale channel that is locked, keyed or driven and off rest (it could not go back to rest) | Unkey or unlock the channel, or put the control back to rest and move the target's ghost instead (Ghosts on). A keyed control at rest is fine |

**Ghosts stay, as an option.** The toggle, the style and the re-show after an edit were already there and cost nothing to keep: a ghost still shows the weight bars, and a fixup moved on a ghost is still read when its control is at rest. The window no longer tells the user to move one.

The Capture button reads "Capture location" for an undefined pose and "Capture again" for a base pose, and a line under it says what to do for the selected pose's kind.

## New solver

**New solver** makes a pose solver on the active rig (the picked namespace, if you picked one) without hand-writing a template. It is the way from an empty window to a solver whose poses can be authored. The dialog asks for:

| Field | What it takes |
|---|---|
| **Name** | `<camelCaseName>_<##>_<L\|R\|M>_CON`, such as `shoulderFix_00_L_CON` (RigModules `docs/naming.md`). It starts as the first free `poseFix_00_M_CON`, and the first target you add suggests one (`deltoidHelperFix_00_L_CON`) until you type your own. A name that is not in the convention, or that the rig's solvers already have, is refused in the dialog |
| **Mode** | `matrix` (drivers are sockets or controls, measured as motion since rest) or `float` (drivers are control channels) |
| **Drivers** | One or more. Matrix: any control or bind joint (socket) of the rig, such as `armFk_00_L_MOD.start` or the control entry `spine_00_M_MOD.spine_00_M`, and an optional **measure relative to** entry. Without it the driver's motion is measured from its rest in the world; with it, in that entry's frame, so the pose holds when that entry (the spine, say) moves. It does not switch the pose on or off by space. Float: a `control.channel` id like `armFk_00_L_CTRL.rotateZ`, and no space |
| **Targets** | One or more child plugs, like `deltoidHelper_00_L_MOD.start`. A plug is the target of one solver at most, and a module cannot drive its own child plug: both are refused in the dialog |

The pickers are searchable (type words in any order to filter the list; the arrow opens it whole) and list the rig's real controls and sockets (the candidates `getRigConstraintCandidates` gives, asked of one control per module) and control channels (`rigmodules.query.get_channels`). They are editable, so an id can be typed. **Tab** in one takes the first match and keeps focus there (`FilterCombo`), and Enter then adds it. The target picker comes from `getRigPoseSolverCandidates`: only child plugs that have a control, and not the ones a solver corrects already (those are named in the same **Left out of the lists** notice). Once a target is added, the matrix driver picker offers only the drivers that would not make a dependency cycle with the targets (`getRigPoseSolverCandidates` with `target`). A driver typed anyway, or added before the target, is refused by Check and Create with the same reason, before `createRigPoseSolvers` is called. If the query fails the pickers are not filtered and the plugin has the last word. Ids carry no namespace, as in a template; one typed with a namespace has it dropped.

Create builds the entry (`bmaya.core.posesolvers.build_solver_entry`, checked before anything is sent) and calls `createRigPoseSolvers` through `bmaya.maya.posesolvertools.create_pose_solvers`, the function Create Pose Solvers (menu) uses too. It is one undo step with the ghosts shown again. The new solver is selected in the list. No `mirror` key is made: the command does not accept it, so make each side's solver.

**It is in the scene only.** A solver made here is not in the rig's template, so a rebuild from the template loses it. After creating, the window says so and offers **Copy template entry**: the solver's exact `poseSolvers` entry as JSON on the clipboard (with `poseFile` once its poses are saved to the asset, so the pasted entry makes a rebuild read them), to paste into the template's `poseSolvers` list by hand. Nothing here writes a template file.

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

## Edit and delete a solver

- **Edit Solver Drivers and Targets** (Tools menu, or right-click the solver or a pose) opens the New Solver dialog on the selected solver, titled `Edit Pose Solver: <name>`. The name and mode are fixed; the lists start as the solver's drivers (with their spaces) and targets, and the button is **Apply**. Add and remove entries as in New Solver, then Apply calls `editRigPoseSolver` (`bmaya.core.posesolvers.PoseSolverSession.edit_solver`) in one undo step with the ghosts shown again.
- **What the pickers leave out.** A target the current drivers (or their spaces) depend on, and a driver a target depends on, are not offered, because a fixup there would make a dependency cycle. A one-line notice under the lists (a `NoticeBar`, **Left out of the lists: ...**, with a count of each kind) says what was left out; its info icon opens a dialog that names each plug and the reason, so the author is not left guessing why a plug is missing. The question is asked of RigModules (`getRigPoseSolverCandidates` with `space`, `solver` and `mode`), not worked out here. A plug another solver corrects is left out as well; the solver's own targets are not.
- **Apply refuses** a cycle, a plug another solver corrects, no driver or no target, or an edit that would leave the poses unsolvable, and nothing changes. The mode cannot change: make a new solver.
- **Recapture.** Poses are fitted to the new lists as a pose file load fits them. A base pose made with other drivers is named in the status line: capture it again.
- **Delete Solver...** (Tools menu, or right-click) asks first, then calls `deleteRigPoseSolver`: the solver, its fixups, ghosts and draw go in one undo step, and the corrected plugs are as before the solver. Something else that read the solver's weights is left unconnected, and the log says which.
- Both act on the scene only, like New Solver: a rebuild from the template brings the template's solver back, so copy the change into the template by hand. The menu tools **Edit Solver...** and **Delete Solver...** (`bmaya.maya.posesolvertools.edit_solver_interactive` and `delete_solver_interactive`) do the same through prompts for the solver, the change and a candidate.

## Check, mirror, copy and settings

- **Check (dry run).** The New Solver dialog has a **Check** button: it runs the same checks Create makes (name, ids, a plug taken by another solver, a driver on a target's own module), then looks each id up in the rig's lists. What Create would refuse shows in red as a problem; an id the lists do not show (a driver, a space, a child plug) is a *note*, because the lists are incomplete (RigModules has no query for every plug) and the plugin has the last word. Check creates nothing: it only reads (`getRigPoseSolverCandidates`, which also finds a target with no control and a dependency cycle, both problems). **Tools > Check Solver** does the same lookup of ids for the selected solver's drivers and targets and reports its status; a mismatch or error is a problem.
- **Mirror All Poses to Twin.** Every pose of the selected solver to its other-side solver (`_L_` and `_R_` swapped), one `mirrorRigSolverPose` per pose in one undo step, base poses first so a combo finds its parents. Poses of the same name on the twin are replaced. The window then shows the twin. The command reflects across X and pairs drivers and targets by position, so the two solvers need the same mode and numbers of drivers and targets.
- **Copy Poses to Solver.** The selected poses (every pose when none is selected) to a solver you pick from those with the same mode and numbers of drivers and targets, such as a second solver on a mirrored rig, or a centre solver. The copy is **always reflected across X**: `mirrorRigSolverPose` is the only copy RigModules has, so a copy to a solver that should not be reflected is not offered. A combo is copied only when its parents are copied with it or already on the other solver.
- **Solver Settings.** The kernel (`gaussian`, `inverseQuadratic`, `linear`) and the radius (0 is **auto**, the mean nearest-pose distance times 1.5) of the selected solver, set on its `kernel` and `radius` attributes in one undo step. This changes the scene's node only: a rebuild reads the template's `kernel` and `radius` keys, so copy the values there to keep them.

## Not built yet

These came out of the first trial in a GUI Maya and are waiting on RigModules changes or the template editor, so the window does not do them:

- **Any control as a target.** A fixup sits on a child plug, so a control with no child plug (a mid-chain FkChain control) cannot be a target. This is a pass of its own on RigModules, with a matrix input array if needed.
- **A per-pose falloff** (softness per pose) and **setting a solver's kernel and radius in the template from the window.** The window sets the scene's node only (RigModules R4/R5).

## Not built yet: the rig template editor

Solvers created from the window are scene-only, and pasting the entry into the template is a manual step. A tool that **writes the rig template** (so a solver, and later other rig data, is authored once and kept) is an important design of its own, and has **not been designed**. This window deliberately stops short of it. Such a tool would have to settle at least: what it writes (one entry, or the whole template, and which file of which asset variant); how it round-trips with the JSON the builder reads (key order, comments, formatting, keys it does not know, a `poseFile` path relative to the asset); how it interacts with `mirror` and `parentStructure` (a mirrored entry has one source of truth, and a solver's targets depend on the module graph); undo and versioning (a file write is not an undo step, and asset saves keep local versions); and how it stays consistent with the scene it also changes (the template, the built rig and a solver made by hand disagree until a rebuild).


**Pose files and the template.** The Asset Editor's Poses row and this window read the template's `poseSolvers` entries (`poseFile`, `mirror`) to find each solver's file and say when a named file is missing, and they never write the template. Saving poses makes the file; the entry gets its `poseFile` only when the artist pastes **Copy template entry** and saves the Template row. Waiting on the template editor: writing `poseFile` or a whole entry, checking a name against every constraint, collision and remap in the template, keeping a `mirror: true` pair as one entry, and noticing a scene-only solver a rebuild would lose.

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
6. `setRigPose` with `capture=True` (always with `fromControls=True`) on an existing undefined pose captures it, and with `combo` on an existing combo captures it again (the docs say an existing pose is captured again).
7. `mirrorRigSolverPose` replaces a pose of the same name on the other solver (documented) and keeps the name, so the window selects the pose on the source solver afterwards.
8. `showRigPoseSolvers` is safe to call again with ghosts already out (documented: a ghost that exists stays), and `hideRigPoseSolvers` with none is not an error.
9. `saveRigSolverPoses` accepts a path in forward slashes and makes the folder; the window starts the dialog in `<asset folder>/poses` (D98).
10. (Checked in a standalone mayapy against the d5c7d68 build, on RigModules' `layout_rig`; not in a GUI Maya.) `getRigPoseSolverCandidates` returns ids without a namespace and a `control` with it, and a failure of the query (an older plugin) leaves the pickers unfiltered. `setRigPose(fromControls=True)` words its two refusals as `docs/commands.md` and RigModules' source do ("both its control and its ghost are moved", "locked, keyed or driven"): the editor recognises them by those phrases and passes any other error on unchanged.
