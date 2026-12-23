# Code status

What each area of the code is worth keeping, who uses it, and the problems found reading it. It starts from the verdicts in RigModules' `design/mayadev-integration.md` and records where the code is now. "Nothing imports it" means a search of `py/scripts`, `toolsets` and `tests` found no importer, so it is a library, a script run by hand, or dead.

Verdicts: **Keep** (current, in use), **Deprecated** (replaced, kept for now), **Adapt** (the idea stays, the code is to be reworked to sit on RigModules), **Reference** (read it for requirements, don't extend it), **Unused** (nothing calls it).

## By area

| Area | Path under `py/scripts/bmaya` | Verdict | State |
|---|---|---|---|
| Asset model | `core/asset/` | Keep | Current, Maya-free, tested in plain Python ([`assets.md`](assets.md)) |
| Maya asset handlers and tools | `maya/assethandlers.py`, `assettools.py` | Keep | Current. The only code that crosses into RigModules besides `activerig` and `posetools` ([`rigmodules.md`](rigmodules.md)) |
| Active rig, pose tools | `maya/activerig.py`, `posetools.py` | Keep | Current, tested |
| Dev reload | `maya/devreload.py` | Keep | Current. Its menu half (`build_menus`, `reload_menus`) and the order of its hooks are tested; the reload itself has no tests |
| Startup | `userSetup.py` | Keep | Current ([`setup.md`](setup.md)) |
| Core utilities | `core/log.py`, `progressmanager.py`, `observable.py`, `prompts.py`, `decorators.py`, `util/` | Keep | In use, plain Python, tested |
| Registration pass | `maya/startup.py`, `maya_ui/startup.py` | Keep | Current, tested ([`architecture.md`](architecture.md#the-registration-pass)) |
| Tool registry, menus, editors | `core/tool_registry.py`, `core/tool_registry_edit.py`, `maya_ui/menus.py`, `maya_ui/tool_registry_editor.py` | Keep | Format version 2, checked on every read and write, tested ([`tools.md`](tools.md)) |
| Batch framework | `core/batch/`, `maya/batch/` | Keep | Used by one smoke test and the doc generator |
| mkdocs site and doc generator | `py/scripts/docs`, `py/scripts/mkdocs.yml`, `batch/docgen/` | Deprecated | Replaced by the top-level `docs/` ([`README.md`](README.md#the-old-mkdocs-site-deprecated)). Kept only for the generated API pages |
| Events registry | `maya/eventsregistry.py` | Keep | Used by the active rig tracker |
| Qt layer | `maya_ui/host.py`, `qtbase.py`, `prompter.py`, `widgets.py` | Keep | In use. The host, prompter and forms are tested offscreen; `qtbase` apart from what the editors use is not. `Tree` and `TreeItem` stay for the Menu Editor |
| Joint authoring | `maya/rigging/joint.py` | Keep the tools | One function is hard-coded (below). `label_joints` is replaced by `cmds.rigJointMarkup` |
| Skinning | `maya/rigging/weights/` | Adapt | Not in any menu. Nothing imports `weightio` or `weightutils`. Three files are Python 2 (below). Weight files for rigs are RigModules' (`saveRigSkinWeights`), so these are the editing tools, not the file format |
| Generic Maya utils | `maya/util/` | Keep the generic ones | Nothing imports them except `nameUtils`, by `joint.py`. Libraries for scripts run by hand |
| `matrixConstraint.py` | `maya/util/` | Unused | A Python matrix parent constraint. `rigConstraint` inside RigModules rigs replaces it. Nothing imports it |
| Modeling | `maya/modeling/blendBoundary.py` | Keep | Normal blending between meshes. Nothing imports it |
| Naming tool | `maya_ui/namingTool/` | Reference | Window for the older `name_side_type` convention. Nothing opens it |
| Naming constants | `core/constants.py` | Reference | The older rig builder's names (`L`/`R`/`M`, `JNT`, `ctrl`, `ROOT_JOINT`, layout controls). Used by `nameUtils`, `joint.py` and the naming tool. `ASSET_TYPES` has no user: the asset types are in `project.json` |
| Python API plug-ins | `py/plug-ins/`, `py/scripts/plug-ins/` | Reference | Older nodes: aim constraint, quatExtract, softIK, coneReader, rayIntersect, wheel, trig, collision, spring, prune and extrude weights. quatExtract (twist), softIK and coneReader are candidates for C++ when a RigModules module needs one |

The older rig builder, its modules, shape IO, the rig manager UI and the legacy asset layer are deleted. The tag `legacy-rig-builder` keeps them, for reading as a list of animator-facing requirements when a RigModules module goes through its gate. Nothing built with them needs migrating (D30).

## Known problems

Found reading the code and compiling it. None were fixed by the documentation change.

**Broken today**

- **Three files don't compile under Python 3**, so Maya 2026 can't import them and the doc generator can't document them: `maya/rigging/weights/skin/averageVertexSkinWeightCmd.py`, `bm_softCluster.py` and `cvshapeinverter.py` (`except Exception, e`, `print x` and `raise X, 'text'`). So does `py/plug-ins/cv_nodeTemplate.py`. The files beside them (`averageVertexSkinWeightBrush.py`, `cvshapeinverter_plugin.py`) don't import them, so those compile.
- **`weightutils.py`** imports `maya.api.OpenMaya` as `om` and then calls API 1 names on it, such as `om.MScriptUtil`, which API 2 doesn't have. `get_skin_cluster_weights` is one that does, so it should fail as written. This was read, not run: it needs a Maya session to confirm.
- **`joint.add_twist_joints`** hard-codes `skel:shoulder_00_L_JNT` and `skel:elbow_00_L_JNT`, so it works on one named skeleton only.

**Inconsistent**

- **`py/plug-ins/` and `py/scripts/plug-ins/`** hold different copies of the same plug-ins (`bmPruneWeights.py`, `bm_coneReader.py`, `bm_quatExtract.py`, `bm_rayIntersect.py`), and each has files the other lacks. Which is current is unknown.
- **`mayadev.mod` is not in the repo**, though the setup guide and RigModules' integration plan describe it. A fresh clone has to write it by hand ([`setup.md`](setup.md#module-files)).
- **Two install routes**: `py/easyInstall.py` writes a different `bm.mod`.
- **Animation properties JSON** is written unsorted with `indent=4`, where every other asset file is sorted with `indent=2`.

**Stale documentation**

The two guides under `py/scripts/docs/guides/` predate this folder:

- `Mayadev Env Setup.md` lists the RigModules submenus as asset, mesh, joints, weights, shapes, control and dev. The menu has **pose** and **clip** too, no **dev** (it is in the bmaya menu now), and the layout test pins eight submenus.
- Both are deprecated and superseded by [`setup.md`](setup.md), [`tools.md`](tools.md) and [`assets.md`](assets.md) ([`README.md`](README.md#the-old-mkdocs-site-deprecated)). They carry a banner saying so, and these two details are left as they were.

**Attachments (RigModules D55)**

- The registry entry for a rig (`Registry.get`) doesn't list its `parent`. Nothing reads it there yet.
- The active rig panel doesn't show a rig's parent, and a rig can't be attached or detached from it. Attaching means changing `rig.json` and rebuilding.
- A published attachment doesn't pin a published parent. The asset browser (RigModules D54 phase 8) will need that.
- The GUI checks under `tests/gui/` were not run for this change, and not in D54 phases 5 to 7.

**Audit of the non-UI code (2026-12-22)**

Fixed, each with a test (see the commits): Mirror Names undoing the user's last edit when its first rename failed, `mirror_joints` raising `IndexError` for a deleted joint, JSON files saved with a byte order mark read as invalid, wrong-shaped project.json, masks, pose files, layout sidecars, batch configs and usage aliases raising `AttributeError`, `KeyError` or `TypeError`, `boundingBoxUtils` never working (API 1 calls on API 2), `find_pole_vector` dividing by zero on a straight limb, `setup_quat_twist` naming and its missing `quatNodes`, `create_axis_visualizer` with a deleted shading group, `matrix_parent_constrain` moving a scaled child or a joint with a joint orient, Create Joint at Selection Center on an empty selection, `weightio.save` skipping the object after an unskinned one, and `version_file` overwriting a newer copy after an old one was deleted.

Found and not fixed:

- **`weightio.save`** names the weight file after the node's partial path, so a namespaced mesh (`hero:body`) gets `hero:body.json`, which Windows refuses, and `load` reads the mesh name back from the file name. A fix has to pick an encoding for the colon and read old files too. Nothing imports `weightio`.
- **`joint.size_joints`** passes `full_path=True` (not a `listRelatives` flag), assumes a `SKELETON` group and a `BIND_set` set, and fails on an empty set. Hard-coded for the older rig builder.
- **`mathUtils.setup_ik_twist`** needs every argument (`name=None` fails on `None + "_twist"`). **`reorder_matrix`** rotates 180 degrees about Y for every negative down axis and about X for every negative up axis; read, not checked against Maya, whether `-Y` down is right.
- **`devreload._tear_down`** runs `cmds.file(new=True, force=True)`, so a reload discards an unsaved scene without asking. By design for a developer's tool; the menu entry does not say so.
- **`guidepresets.rename_user_preset`** refuses a rename that changes only the case (`os.path.exists` is true for the same file on Windows).
- **`posesolvers.PoseSolverSession._edit`** does not rescan when the action raises, so a half-done edit shows the old state until the next poll.
- **`mirror_joints` and `add_twist_joints`** leave the nodes made so far when a Maya command fails midway (the chunk closes, nothing is rolled back).

## Test coverage

| Area | Tests |
|---|---|
| `bmaya.core.asset` | `tests/asset/test_asset_model.py` (44 tests) and `test_asset_animproperties.py` (16): plain Python |
| Layer rules | `tests/core/test_core_layers.py` (7 tests): plain Python, reads the source |
| Logger, prompts, `Event`, progress manager | `tests/core/test_core_slots.py` (15 tests): plain Python |
| Events registry | `tests/core/test_maya_eventsregistry.py` (12 tests): mayapy on real Maya callbacks, no plugin |
| Registration passes, reload hooks, the Qt prompter and forms | `tests/core/test_maya_ui_layer.py` (14 tests): mayapy, offscreen, no plugin |
| Handlers, tools, active rig | `tests/asset/test_maya_*.py` (21, 51 and 9 tests): mayapy with a plugin build, or skipped |
| Tool registry, checks, `run_tool` | `tests/core/test_core_tool_registry.py` (54 tests): plain Python |
| Editors, `build_menus` | `tests/core/test_maya_tool_editors.py` (28 tests): mayapy, offscreen, no plugin. `build_menus` runs with the menu drawing replaced, because standalone Maya has no `MayaWindow` |
| Menu layout and tools | `tests/rigging/rigmodules_menu` (43 tests): the layout checks run in plain Python, `check_calls` over the repo registry needs mayapy, the tool runs need the plugin |
| Some | `maya/util` (bounding boxes, metadata, the pole vector, quat twist, the matrix constraint) and `weightio` in `tests/core/test_maya_scene_util.py`, `fileUtils` and the batch configuration in plain Python |
| Nothing | The reload half of `devreload`, `qtbase` apart from what the editors use, `rigging/` apart from the joint menu tools and `weightio`, `modeling/`, the rest of `util/`, the rest of `batch/` |

## Proposed tests

For the author to accept. None are written.

| Check | Tier | Why |
|---|---|---|
| Every `cmds.*Rig*` call inside the functions the registry names is a command RigModules registers | mayapy with the plugin | `check_calls` checks that a tool's function exists and binds, not that the commands inside it exist ([`rigmodules.md`](rigmodules.md#when-a-rigmodules-name-changes)) |
| Every `.py` file under `py/plug-ins` and `py/scripts/plug-ins` compiles under Python 3 (`py_compile`) | Plain Python | `test_core_layers.py` pins the three Python 2 files under `py/scripts/bmaya` as a known list; the plug-in folders aren't checked |
| The asset examples in [`assets.md`](assets.md) run against a temporary projects root | Plain Python | Docs examples as tests, like RigModules' README quick start |
| The `animproperties` example in [`clips.md`](clips.md) round-trips through `read` and `write` | Plain Python | The same |
