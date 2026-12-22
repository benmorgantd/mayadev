# Tools and menus

How a tool is defined, how the two menus are built from it, what every RigModules menu tool does, and the active rig that most of them act on.

## Tool registry and menu layout

A tool is data, not a menu item: an id, labels and **one function call**. Two kinds of JSON file under `toolsets/` describe the menus, and both carry a `version` (now 2):

| File | Holds |
|---|---|
| `master_tool_registry.json` | Every tool. The source of truth |
| `bmaya_menu.json`, `rigmodules_menu.json` | A menu layout: which tools, in which submenus, in what order |

A tool can be in any number of layouts, or none. A menu item holds a call and no code, and the call is the same function a script or batch job uses.

### Registry entry

```json
{
    "version": 2,
    "tools": [
        {
            "id": "rigmodules.pose.mirror_left_to_right",
            "name": "Mirror Pose Left to Right",
            "short_name": "Pose L>R",
            "call": {
                "module": "bmaya.maya.posetools",
                "function": "mirror_pose_interactive",
                "kwargs": { "left_to_right": true }
            },
            "icon": null,
            "enabled": true
        }
    ]
}
```

| Key | Meaning |
|---|---|
| `id` | Identity, and how layouts (and a planned shelf) refer to a tool. Public, like a RigModules control name: renaming one breaks every layout that uses it |
| `name` | The menu label |
| `short_name` | The shelf label, kept for a planned shelf view. Required |
| `call.module`, `call.function` | The function the tool runs, by import path |
| `call.kwargs` | Keyword arguments, JSON values only (bool, number, string, null, lists and objects of those). An omitted argument takes the function's default. No positional arguments, so a reordered signature can't change what a tool does. Optional when reading, and `{}` is written |
| `icon` | Optional image path for the menu item |
| `enabled` | `false` greys the item out wherever it appears |

Every key is written on every save. `icon` and `enabled` may be left out when reading.

**Ids** are dot-separated lowercase segments (`^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$`), named `<area>.<topic>.<action>` by topic and not by menu position: `rigmodules.pose.flip`, `rigmodules.clip.capture_joint_clip`, `bmaya.joints.orient_to_world`, `bmaya.dev.reload_menu`. Within the registry an `id` and a `name` (compared case-insensitively) are unique. `short_name` is not checked until the shelf view exists. A rename is a hand edit of the registry and every layout, and the check below catches anything missed.

### Menu layout

```json
{
    "version": 2,
    "label": "RigModules",
    "items": [
        {
            "type": "submenu",
            "label": "pose",
            "items": [
                { "type": "tool", "tool": "rigmodules.pose.mirror_left_to_right", "enabled": true },
                { "type": "separator" }
            ]
        }
    ]
}
```

| Item `type` | Keys | Builds |
|---|---|---|
| `tool` | `tool` (a registry id), `enabled` (default `true`) | A menu item. Enabled only when both the tool's and the layout's `enabled` are true |
| `submenu` | `label`, `items` | A tear-off submenu. Sibling submenus have different labels |
| `separator` | | A divider |

A tool appears at most once in a layout, and every `tool` names an id in the registry.

### Checks and errors

Every file is checked before anything is built from it, and the check reports **every** problem, not the first. A problem names where it is:

```
toolsets/master_tool_registry.json: 2 problems
  tools[5] (bmaya.joints.orient_to_world): unknown key 'enabeld'
  tools[9]: id 'rigmodules.pose.flip' is already used by tools[4]
toolsets/rigmodules_menu.json: 1 problem
  items[6].items[2]: tool 'rigmodules.pose.flipp' is not in the registry
```

| Check | Covers | Runs |
|---|---|---|
| Structure (`check_registry`, `check_layout`) | Required and unknown keys, types, item types, the id format, every uniqueness rule above, layout references | On every read and before every write, so startup, Reload Menu and every Save run it |
| Calls (`check_calls`) | The module imports, the function exists, `kwargs` bind to its signature, required arguments are given, and each value fits a simple annotation (`bool`, `int`, `float`, `str`, `None`, unions and `Literal` of those) | The Registry Editor's Save, and the test suite. Not at startup, because it imports every tool module |

A missing file raises `FileNotFoundError` naming the path. A file that isn't JSON, or has a version it can't read, reports that one problem. A file without `version` is version 1, which is no longer read. A version newer than the code raises "written by a newer mayadev".

### Versions

Each format has its own version (`REGISTRY_VERSION`, `LAYOUT_VERSION`) and an update table (`REGISTRY_UPDATES`, `LAYOUT_UPDATES`), the Python form of RigModules' `FormatUpdate`. Reading runs the update steps from the file's version to the current one on the raw JSON, then the structure check, which sees only the current format. Saving always writes the current version, so updating a file on disk is open and save. A step works on raw JSON alone (it reads no other file and imports no tool module) and uses `.get`, because it runs before the check. The tables are empty at version 2, and the next format change adds the first step and a test with a file of the old version. There is no version per tool: a tool's contents are content, and only the shape of the file is versioned.

### Code

`bmaya.core.tool_registry` is plain Python, with no Maya import:

| Name | Is |
|---|---|
| `Tool`, `ToolCall`, `Registry` | Dataclasses. `Registry.tools` maps id to `Tool`, in file order |
| `Layout`, `ToolItem`, `Separator`, `Submenu` | Dataclasses. `Layout.tool_items()` yields every tool item, depth first |
| `read_registry(path)`, `read_layout(path, tool_ids)` | Read, update, check and build. Each returns a **new** object, so opening a file never merges into one already loaded |
| `write_registry(registry, path)`, `write_layout(layout, path, tool_ids)` | Check, then write a `.tmp` file in the same folder, flush, `os.fsync` and `os.replace` over the original. An invalid file is never written, and a failed write leaves the original. UTF-8, with `ensure_ascii=False` |
| `load_all(registry_path, layout_paths)` | Reads the registry and every layout and raises one `ToolDataError` for all the broken files |
| `check_registry`, `check_layout`, `check_calls`, `check_call` | The checks. They return `Issue(where, message)` lists (`check_call`, one tool's messages) |
| `resolve_call(call)`, `run_tool(tool)` | Import the module **on each run** and call `function(**kwargs)`. A missing module or function raises `ToolError("Tool <id>: no function '<name>' in <module>")`. An exception from the function is raised unchanged, with its own traceback. Nothing calls `exec` |
| `upgrade(data, current, updates)` | Runs update steps |

`bmaya.maya_ui.menus` draws the menus: `ToolMenu(menu_id, layout, registry).build_ui()` deletes any menu with that id and builds it on Maya's main menu bar, and `build_menus()` does it for every menu in `bmaya.maya.constants.MENUS`:

| `MenuSpec` | Maya menu id | Layout | Plugin |
|---|---|---|---|
| bmaya tool menu | `bmaya_menu` | `bmaya_menu.json` | none: always built |
| RigModules menu | `rigmodules_menu` | `rigmodules_menu.json` | `RigModules`: built only while it is loaded |

`build_menus()` reads the registry and **every** layout and checks them all before it touches a menu, so a bad edit leaves the current menus in place, and one reload shows every broken file. The layout of a menu whose plugin isn't loaded is still checked. A menu item's command is `run_tool(tool)`, so each click imports its module and a module that fails to import breaks only its own items.

### Editors

Both are Qt windows opened from the **bmaya tool menu**.

**Tool Registry Editor** (`bmaya.maya_ui.tool_registry_editor.show_window`): create, edit, run and delete tools. The window is widgets over a `bmaya.core.tool_registry_edit.RegistryEditSession`, which holds the state and every rule below (the picked tool, the unsaved flag, the status, the checked save) and runs in plain Python. Its `tools_changed`, `selection_changed` and `changed` events tell a view what to redraw. The editors are opened once: a second **Registry Editor** menu item closes the open one first, and raises it instead when it holds unsaved edits you keep.

| Part | Does |
|---|---|
| New Tool | Asks for the id, checked as you type, and the name. `short_name` starts as the name, and the call starts empty. The id is read-only afterwards |
| Module | A text field with a completer over every module under `bmaya` and `rigmodules`, found by reading the folders (nothing is imported). Any import path can be typed |
| Function | A drop-down filled when the module imports: the public functions defined in that module, with the first docstring line shown under it |
| Arguments | A form built from the function's signature: a widget chosen by annotation (check box for `bool`, spin box for `int` and `float`, text for `str`, drop-down for `Literal` and `Enum`, JSON text for anything else) and a **Set** check box. An unset row shows the default greyed and is **not saved**, so `kwargs` holds only what was chosen. A parameter with no default is always set. A saved kwarg the function no longer has shows as a red row with a Remove button |
| Status | `OK`, or the first problem of the tool's call. Run is enabled only on `OK`, and runs the tool as edited |
| Open Registry | Replaces the loaded registry with the file's, and asks first when there are unsaved edits. A file that fails its check is refused with the full report |
| Save Registry | Runs the structure check and the calls check on the whole registry, and, for the master registry, every menu layout against it. Deleting a tool a layout still uses is an error that names the layout. A refused save shows the full report and writes nothing |

**Tool Menu Editor** (`bmaya.maya_ui.menus.show_window`): arrange registry tools into submenus, separators and order.

- A tool row has a check box, and the check box is the item's `enabled`. Its tooltip is the tool id.
- Open Menu Layout uses `read_layout`, so a bad file is refused with its report and the tree is left as it was. Save uses `write_layout`, which checks against the loaded registry.

Saving in an editor and then running **Reload Menu (dev)** shows the change without restarting Maya.

## Menus

### bmaya tool menu

| Submenu | Tool | Does |
|---|---|---|
| (top level) | Tool Registry Editor, Tool Menu Editor | The two editors above |
| Joints | Create Joint at Center | `joint.create_joint_at_selection_center()` |
| Joints | Zero Transforms | `joint.zero_transforms_interactive`: `cmds.makeIdentity` on the selection (translate, rotate, scale) |
| Transforms | Match Transforms | `mathUtils.match_transforms_interactive`: select the objects, then the target, and each object takes the target's world transform. A stand-in for V-snapping to a guide pin or control pivot, which Maya only offers for joints and shapes |
| Joints | Orient to World, Orient to Mesh | `joint.orient_to_world_interactive` on the selected joints, and `joint.orient_to_mesh_interactive` (the last selection is the mesh) |
| dev | Reload RigModules (dev), Unload RigModules (dev), Reload Menu (dev) | See [`setup.md`](setup.md#dev-reload). They are in this menu, which has no plugin, so they stay reachable after an unload |

### RigModules menu

Built only while the plugin is loaded (`MenuSpec.plugin` in `bmaya.maya.constants.MENUS`), and deleted when it unloads. It is a set of submenus, in this order: panels, asset, mesh, joints, markers, weights, shapes, control, pose, pose solvers, clip, debug. A new tool goes in the submenu for its topic, and only a tool animators use constantly goes at the top level. Dialogs are small, and errors report in the Script Editor.

Most tools act on the **active rig**, so nobody selects a rig root ([below](#the-active-rig)). The tools that ask for an asset id fill it in with the active rig's asset id, or, while the [Asset Editor](#the-asset-editor) is open, offer its asset first and ask you to confirm it (a drop-down of its asset and "Another asset..."). A rig can be built anywhere before its asset exists. Once the asset folder exists, the shape, weight and rig tools always use the asset's paths, so a file never lands in two places. Before it exists, they fall back to a file or folder dialog.

#### panels

| Tool | Does |
|---|---|
| Active Rig Panel | Opens the [active rig panel](#the-active-rig-panel), docked beside the Attribute Editor (`bmaya.maya_ui.rigpanel.show_window`) |
| Library Browser | Opens the [library browser](#the-library-browser), docked the same way (`bmaya.maya_ui.librarybrowser.show_window`) |
| Pose Solvers | Opens the [Pose Solvers editor](pose-solvers.md), docked the same way (`bmaya.maya_ui.posesolvers.show_window`): a rig's pose solvers and their poses with live weights, New solver (a name, mode, drivers and targets, made on the rig and kept in the scene only, with **Copy template entry** for the template), Zero, ghosts, Add, Combo, Rename, Remove, Mirror to, Capture, Go to Pose, a **Tools** menu (Select Target Controls, Save Poses to the asset or to a file and Load Poses from either, Mirror All Poses to Twin, Copy Poses to Solver, Solver Settings (kernel and radius), Copy Template Entry, Create Solvers from File, Check Solver, Print Solver, Print Remap, and Edit and Delete Solver) and a **Help** menu |
| Rig Template Editor | Opens the [Rig Template Editor](rig-template-editor.md), a floating window (`rigmodules.panels.rig_template_editor`): a rig template as a node graph with a properties sidebar |
| Asset Editor | Opens the [Asset Editor](#the-asset-editor), docked the same way (`bmaya.maya_ui.asseteditor.show_window`) |

#### asset

| Tool | Select | Does |
|---|---|---|
| New Project... | nothing | Writes a `project.json` into a folder you pick (`Project.create`) |
| New Asset... | nothing | Asks for an asset id and one of the project's asset types, then writes the asset's `asset.json` |
| New Rig... | nothing | Asks for the asset, a template to copy, the rig's name (the template's `rigName` is offered), its skeleton, and whether it attaches to a rig (none, one of the asset's rigs, or a rig of another asset), then copies the template into `rigs/<rig>` with its `rigName` set to the rig's name and writes `rig.json` (`new_rig`) |
| New Look... | nothing | Asks for the asset, the look's name (`default` is offered for the first) and the skeleton its meshes bind to, then writes `looks/<look>/look.json` (`new_look`) |
| Save Skeleton... | nothing | Saves every joint in the scene as a skeleton of the asset: `skeletons/<skeleton>/skeleton.json`, the only form a skeleton is stored in. The scene is not saved or renamed. Every joint must be marked, and none may be driven by a rig. Nothing is written when one fails |
| Load Skeleton... | nothing | Creates a skeleton's joints from its `skeleton.json`, at rest and marked, and selects them |
| Save Model... | nothing | Saves every visible mesh in the scene, whatever is selected, as a look's model file: meshes only, from their undeformed shape, with no skinning, no history and no joints. The scene is left as it was. Warns about meshes without a `meshId` |
| Build Rig from Asset... | nothing | `build_rig`: creates the rig's skeleton, builds its template, then loads the shapes, and puts the look on the rig with `apply_look` (the look is recorded on the rig). A rig that attaches to another follows it: the parent is found in the scene or built first ([`assets.md`](assets.md#building-an-attachment)). The look is asked for only when the rig can wear more than one ([`assets.md`](assets.md#building-a-rig-from-an-asset)) |
| Load Published Rig... | nothing | Opens the [Load Published Rig](#loading-a-published-rig) window |
| Save Rig | active rig | Saves the open scene as the rig's scene file. Before the asset folder exists, uses a file dialog |

#### mesh

| Tool | Select | Does |
|---|---|---|
| Mark Meshes for Skinning | meshes | Gives each selected mesh a `meshId` (`cmds.setRigMeshId`), the id its weight files are matched by. A mesh keeps the id it has, and the log says how many were new and how many kept theirs |
| Mark Meshes with New Ids | meshes | The same, but replaces their ids. Use it on a duplicated mesh, which copied its source's id |

Mark meshes in the model scene, before **Save Model...**, so every build imports meshes that already carry their ids.

#### joints

| Tool | Select | Does |
|---|---|---|
| Print Joint Markup | joints | Prints each joint's markup, `None` for an unmarked one (`rigmodules.markup.get_markup`) |
| Mark Joints from Names | joints | Marks each joint named in the RigModules naming convention (`arm_00_L_JNT`; a namespace is ignored) with usage `arm_00`, side Left, Right or Center from the letter, export on and skin on (`assettools.mark_joints_from_names`, through `rigmodules.naming.parse`). Replaces existing markup. One undo step. Refuses, marking nothing, and names every joint whose name does not fit |
| Add Twist Joints... | a start joint, then an end joint | Asks for a name, a count, skin and whether the ends are included, then creates the joints evenly in a line between the two, parented to the start (`assettools.add_twist_joints`), for twist and ribbon joints and a ribbon's control joints. With the ends included (the default, at least 2) the first joint sits on the start and the last on the end. Without them they are spread strictly between. They have no rotation or joint orient, so they share the start's orientation. Made in the start's namespace and named by `rigmodules.naming.rename_nodes` with the name as the base and the start's side (`{name}_{NN}_{side}_JNT`), so the start must be a joint name in the convention and the name camelCase. They are marked with the start's side, usage `{name}_{NN}`, export on and the chosen skin when the start has markup. Refuses, leaving no joint, when the name is not camelCase or a joint name is taken. One undo step |
| Mirror Joints (L to R) | Left joints (`arm_00_L_JNT`) | Mirrors each selected joint across YZ with mirror behavior onto the same name on the Right (`assettools.mirror_joints`, through `rigmodules.naming.mirror_name`). Works on a flat set that Maya's Mirror Joint can't mirror in place, such as ribbon and twist joints under one parent. A joint whose parent is also selected goes under that parent's mirror. Any other Left joint parent is replaced by its Right counterpart, which must exist. Every other parent (a Center joint) is kept. The new joint keeps the markup and gets the opposite `side` (`rigmodules.markup.edit_markup`). Refuses, changing nothing, when a selected joint isn't a Left joint name, the Right name exists or a parent's counterpart is missing. One undo step |
| Remove Joint Markup | joints | Removes their markup (`rigmodules.markup.remove_markup`) |

#### markers

Markers are points that follow a joint, such as a RigModules ReverseFoot's six pivots (RigModules `docs/markers.md`, D73). They are authored on the skeleton at rest, like joints, and saved in one file per asset, `markers/markers.json`, which **Build Rig** passes to the build. The locators are drawn as red, green and blue axes.

| Tool | Select | Does |
|---|---|---|
| Add Foot Markers | one marked joint (the foot's ball joint is a good start) | Makes the six markers a ReverseFoot needs, `heel`, `ball`, `bankIn`, `bankOut`, `toeTip` and `toe`, at the joint, following it, on the joint's side (`heel_00_L_MRK`, `assettools.add_foot_markers`), and selects them. Move each into place: the heel at the back of the sole, the ball at the toe joint, the toe tip at the front, the banks on the inside and outside edges, the toe at the toe joint. Refuses, making none, when one is already in the scene. One undo step |
| Mirror Markers | marker locators | Writes the other side's marker for each (`cmds.mirrorRigMarkers`), reflected across X = 0 and following the same joint on the other side, and selects them |
| Save Markers... | (none) | Asks for the asset, then saves every marker locator in the current namespace as its markers file (`assettools.save_markers`). The Markers row's Save, which uses the rig's namespace when the rig is in the scene |
| Load Markers... | (none) | Asks for the asset, then makes its marker locators on the skeleton in the current namespace and selects them (`assettools.load_markers`). The skeleton must be loaded first. The Markers row's Load, which uses the rig's namespace when the rig is in the scene |

#### weights

| Tool | Select | Does |
|---|---|---|
| Save Skin Weights... | active rig | Saves every skinned mesh in the rig's namespace to a look's `weights` folder, one file per mesh (the look is asked for when the rig can wear several). Before the asset folder exists, uses a folder dialog |
| Load Skin Weights... | active rig | Loads the folder onto the meshes, matched by `meshId`, as one undo step |
| Load Skin Weights by Name... | active rig | The repair when meshIds changed since the weights were saved (RigModules D68): matches each file to the mesh with the file's `meshName`, gives the mesh the file's `meshId`, and loads, as one undo step. Logs the ids it changed. Save the model afterwards so the next build matches them by `meshId` |
| Smooth Skin Weights | vertices, or meshes | Each selected vertex (every vertex of a selected mesh) becomes the average of itself and its neighbors, three passes (`assettools.smooth_skin_weights`, which runs `cmds.smoothSkinWeights`, RigModules D64). Locked influences and the skinCluster's maximum influences are kept. One undo step |
| Prune to Max Influences (4) | meshes | Each selected skinned mesh keeps its 4 largest weights on every vertex, and the rest is zeroed and the kept weights normalized (`assettools.prune_to_max_influences`, which runs `cmds.pruneToMaxInfluences`). Locked influences are pruned too, and the skinCluster's own maximum is not changed. One undo step |
| Skin Brush | the selected skinned meshes | Makes the RigModules skin brush the active tool (`assettools.activate_skin_brush`, RigModules D65): drag over a mesh to paint the weights under the brush (Smooth by default; Match Rest Deltas and Match Rest Edges paint them in a pose towards the rest shape, like a painted delta mush: RigModules D66), Ctrl + drag to resize. The radius is a length over the mesh surface, and one stroke is one undo step. Holding the button still repeats the dab, 20 times a second. The context is kept, so the radius and strength you set stay (change them in Skin Brush Settings). GUI Maya only: it raises in batch |
| Skin Brush Settings | | Opens the brush settings panel (`bmaya.maya_ui.skinbrushpanel.show_window`), docked beside the Outliner: the operation (Smooth, Match Rest Deltas or Match Rest Edges, each with a tool tip), the falloff (surface or volume), the radius (a slider and a box), the strength (a slider and a box), the smoothness (a slider and a box, for the Match Rest operations only and greyed out for Smooth: RigModules D66), Through mesh and an Activate Brush button. The panel edits and queries the context (`bmaya.maya.skinbrush.SkinBrushSession`), so a Ctrl + drag resize in the viewport shows in it, and a radius or strength you set stays when the panel closes. GUI Maya only |

#### shapes

| Tool | Select | Does |
|---|---|---|
| Mirror Shapes Left to Right / Right to Left | active rig | `cmds.mirrorRigControlShapes` from one side to the other |
| Save Control Shapes... / Load Control Shapes... | active rig | Saves or loads the rig's `shapes.json`. Before the asset folder exists, uses a file dialog |

#### control

| Tool | Select | Does |
|---|---|---|
| Select All Controls | active rig | Selects every control in the rig (`cmds.getRigControls`) |
| Select Mirror Controls | controls | Selects the controls on the other side instead (`cmds.getRigMirrorControl`) |
| Select Module Controls | controls | Selects every control of the modules of the selected controls, from each rig's module control sets. Also a button on the Asset Editor's Shapes tab |

#### pose

The pose tools act on the selected rig controls, or on the whole active rig when no control is selected, so an animator can work on a limb or on everything with the same tool (`bmaya.maya.posetools.get_scope`). The pose commands set values and key nothing, so keying is its own tool. Each tool has a plain function with the scope as an argument (`zero_pose(scope)`, `mirror_pose(scope, left_to_right)`, `flip_pose(scope)`, each returning how many controls changed), and the `*_interactive` menu tool is that function on `get_scope()`.

### The active rig panel

`bmaya.maya_ui.rigpanel.show_window` (RigModules `design/active-rig-panel.md`, D50) opens a panel on the active rig, in labelled sections that fold when you press their title (a down arrow open, a right arrow folded): **Rig**, **Select**, **Pose**, **Space** and **IK/FK**.

- **Rig** shows the active rig, with a drop-down when the scene has more than one, and Refresh. With no rig in the scene it says so, and the other sections are off. A line under it says where the rig came from: `Working rig, look: default (working)` for one built from the asset's working files, or `Published rig 20261108T142012Z_bmorgan, look: default 20261109T090000Z_bmorgan` for one built from publishes (the rig root's `publishVersion` and the look's). Below it, the [published loader](#loading-a-published-rig) is pointed at the active rig's asset, rig and look.
- **Select** has All and Mirror (the controls on the other side of the selected ones), then one button per module and side, each with the module (cube) icon. Mirror, the three mirror and flip buttons, Key (a keyframe diamond) and Key Module (a cube) have icons too; Zero has none. A button selects that module's controls, and Ctrl or Shift adds them to the selection. The panel does not list controls: Maya's Outliner does that, and a copy would need the Outliner's own selection, icons and spacing to feel right.
- **Pose** has Zero, Mirror L>R, Mirror R>L, Flip, Key and Key Module. They act on the selected controls, or on the whole rig when none is selected, as the menu tools do.
- **Space** appears only while exactly one selected control has a space switch (a rig built with a `Parent`, `Orient` or `Point` constraint of two or more drivers). It shows the control's name and a button per space, with the current one pressed. Pressing another switches to it, and the control keeps its place in the world (`setRigControlSpace`). A TwoBoneIk limb's pole has one when its template constraint has two or more drivers (the IK handle and, say, the chest): its drivers are its spaces, like any constraint's, and the weights are set through the control. A control with a single driver is not a switch, so the section does not show for it. A switch keys nothing, unless the **Key** box is ticked: then the control's channels are keyed on the previous frame and on the current one, so the animation holds the old space up to the switch. One undo reverts the switch and its keys. The panel reads the selected control only while it is showing.
- **IK/FK** appears while the selection is one to six controls of one TwoBoneIk limb, so a limb's group button shows it. It shows the limb's name and mode (`IK`, `FK` or `blend 0.50`) and an **IK** and an **FK** button, with the current mode pressed. Pressing the other one runs `setRigIkFkBlend`: the limb's joints stay where they are. A switch keys nothing, unless the **Key** box is ticked: then all six controls, the settings control with its `ikFkBlend` included, are keyed on the previous frame and on the current one. One undo reverts the switch and its keys. `ikFkBlend` is a double, so between the two keys a sub-frame shows a blend. A limb starts in IK, so Zero puts it back in IK.

An error from a button goes to the log and to the panel's status line. The out-of-date line is not built yet.

The window is widgets and connections only. `bmaya.maya.rigpanel.RigPanelSession` is the view-model, and has no Qt: `rigs`, `rig` and `groups` (a `ControlGroup` per module and side, read once per refresh), the `changed` event, and `spaces_changed` and `space` (a `SpaceState`: the selected control, its constraint, the space labels and the current index), `limb_changed` and `limb` (a `LimbState`: the limb's module, controls, settings control and `ikFkBlend`, with `mode` `IK`, `FK` or `Blend`), and the commands the buttons call (`set_active`, `select_group`, `select_all`, `select_mirrors`, `zero`, `mirror`, `flip`, `key_rig`, `key_modules`, `set_space(label, key=False)`, `set_ik_fk(mode, key=False)`, `refresh_space`, `refresh_limb` and `watch_selection(bool)`). It follows `ActiveRigTracker.changed`, so a script that changes the active rig updates an open panel. `close()` stops it following, and the window calls it when it is destroyed, which a docked panel is with its workspace control and often with no close event. The docked panel is checked in a GUI Maya by `tests/gui/rigpanel/run.bat` (manual).

### Loading a published rig

A rig publish and a look publish are chosen separately, because they are published separately (RigModules D81, [`assets.md`](assets.md#building-from-a-publish)). The loader is two drop-downs and a **Load Published** button: **Rig** lists the rig's publishes, newest first, as `v3 label  (user, time)`, and **Look** lists **No look** and then every publish of every look the rig can wear. The newest rig publish is chosen, and the newest publish of the look the target wears. Load builds the pair with `build_rig(asset, rig, look, namespace, publish=..., look_publish=...)` and selects the rig root; the rig becomes the active rig. A publish made with a newer plugin than the open one is listed, but Load is off and says why. A failed load goes to the log and to the line under the button.

The loader is one widget, `bmaya.maya_ui.publishedload.PublishedLoader`, over `bmaya.maya.publishedload.PublishedLoadModel` (no Qt: `set_target(asset_id, rig, look)`, `rig_publishes`, `looks`, `blocked`, `choose_rig_publish`, `choose_look`, `load`). It is in three places: the **Load Published Rig...** window of the asset menu (an asset and rig picker above the loader), the Asset Editor's Publishing tab (pointed at the asset, rig and look it is on), and the Rig section of the active rig panel (pointed at the active rig). A published rig builds into the rig's usual namespace, or into `<namespace>_v<number>` (`hero_game_v3`) when a rig is there already, so it can sit beside the working rig it came from.

### The Asset Editor

`bmaya.maya_ui.asseteditor.show_window` (RigModules `design/asset-editor.md`, D61) opens the context in which you work on one asset: the files of its skeletons, rigs and looks, and what the scene needs to save or load them. It is docked beside the Attribute Editor, like the active rig panel.

**The asset.** The header holds a searchable list of every asset below the projects root (type to narrow it, or type an id and press Return), then the skeleton, rig and look you are working on. **Use Active Rig** works on the active rig's asset and rig. **New** makes a project, an asset, a rig or a look: the rig and look go into the asset you are on, and a new asset becomes the one you work on. **Refresh** reads the list, the files and the scene again.

The asset stays until you change it. A new, opened or saved scene never changes it, and neither does selecting another rig: when the active rig belongs to another asset, a strip says so, with **Switch**. The asset is set when the editor opens (the active rig's asset, else the one it was last on) and cleared when you close it, which also removes every callback it registered. While it is open, the menu tools that ask for an asset id offer its asset, after you confirm it.

**Files tab.** The files are tiles ([Tiles](#the-asset-editor), below). The tile of the skeleton, rig or look you work on is its "row" in what follows: one file of each type for the chosen skeleton, rig and look: Skeleton, Markers, Model, Skin weights, Textures, Rig scene, Control shapes, Template and Poses. The **Markers** row is the asset's one markers file (RigModules D73): Save writes every marker locator in one namespace, and Load makes them again on the skeleton there, which must be loaded first. With the chosen rig in the scene that is the rig's namespace, where its joints are; with no rig (a skeleton loaded to edit) it is the current namespace. **Right-click the Markers row** for its tools: **Add Marker** (`assettools.add_marker_interactive`: with one marked joint selected, asks for a marker name and a side, the joint's own first, makes that one marker following the joint and selects it), **Add Foot Markers** and **Mirror Selected Markers** (the [markers](#markers) menu tools of those names, with the same selection), and **Select Markers**, which selects every marker locator in that same namespace, what Save writes. Add Foot Markers is off until the scene has joints, and the other two until it has marker locators. A tool's selection is checked when it runs, and the rows are read again afterwards, so Save is on once the locators exist. A tile shows the file type, its owner (the skeleton, rig or look it belongs to), when it was saved (or "Not saved") and how many local version copies it has. Select it and the selection bar has **Save** and **Load** when the file type has them. A button that cannot run is off, and its tool tip says why (no joints in the scene, no look in the asset, the rig is not in the scene). Save replaces an existing file only after you confirm, and keeps the old one as a local version. Saving a skeleton always writes every joint in the scene, and saving a model every visible mesh, whatever is selected. **Right-click a tile** for **Restore Version...** when it has local versions, and on the Skin weights row for **Load by Name** (the menu tool of that name). Restore Version... a spin box picks the version (the newest is offered), and that copy replaces the file. The file it replaces is kept as a new version, so restoring that one undoes it. The scene is not touched: Load the file to see it. **Build Rig** is a button of the selection bar when the Rig scene tile is selected, and an item of that tile's right-click menu: it builds the chosen rig, wearing the chosen look. A weight file that no longer fits does not stop it (RigModules D70): after a skeleton change the weights still load, a joint that is gone gives its weight to the next skin joint up, and a mesh whose topology changed is bound to the root. The log says which meshes were folded or bound rigid, and a **Look status** section under the tiles shows the same for the rig in the scene, as a table: one row per mesh with its result (`loaded`, `folded`, `rigid`) and why, and files saved from another skeleton are marked. It appears once a look was applied in this session, and it is memory only: a scene opened without a build has none. **Save Weights As They Are** beside it saves the rig's skin weights (the Skin weights row's Save), so the files get the rig's skeleton hash and structure and the meshes read as loaded. Fix a rigid mesh's skinning first. The **Publishing** tab's **Publish Rig** and **Publish Look** buttons publish the chosen rig and look (RigModules D70, [`assets.md`](assets.md#the-publish-step-and-its-gates)): the look is refused while a mesh is folded, rigid or stale, and a rig whose saved skeleton breaks its last publish asks first. The editor lists what the skeleton breaks under the yellow warning indicator. The same tab, the last one, holds the [published loader](#loading-a-published-rig) for the chosen rig and look; a new publish is its newest choice at once. The **Template** row is edited in the [Rig Template Editor](rig-template-editor.md). **Load** opens the rig's `template.json` there (`bmaya.maya_ui.rigtemplateeditor.show_path`; an open editor that has unsaved edits is raised and the file is not loaded over them), after keeping a local version of it as it is (unless that is already the newest version). **Save**, after you edit and save the file there (the editor writes the file itself, and keeps no local version), checks that it is valid JSON and a JSON object, sets its `rigName` to the rig's name and keeps a local version of the file as it was, with no confirmation. A file that is not valid JSON is refused and no version is made. Together they keep the state before and after every hand edit, so **Restore Version...** can bring any of them back. The **Textures** row is the look's textures folder, which you fill by hand, and its `textures.json` ([`assets.md`](assets.md#textures-which-image-is-on-which-mesh)). **Save** records the rig's shading as the file (which image is on which mesh and what it is for), and an image outside the folder is refused with its name. **Load** builds the shading from the file again, replacing what was there. A look's shading is built the same way when it is put on a rig. The status says how many image files the folder has and how many meshes the file maps. **Right-click the row** for **Import Textures...** and **Open Folder**. Select the meshes that wear a material (the head, or the body and a prop that shares its shader), then Import Textures: a form asks for the material's name (`body`, `head`) and has a Browse button for the albedo, normal, rough, metal, ao, emission, opacity and packed images (a packed image has a layout, `orm`, `gltf` or `metalSmooth`, and each of occlusion, roughness, metalness and opacity can be pointed at a channel and inverted, scaled or offset; see Importing textures in assets.md) images (leave a kind empty to skip it). It copies each into the textures folder renamed `<asset>_<look>_<material>_<kind>` (`hero_default_body_albedo.png`), maps them to the selected meshes and builds the shading. Other materials in the file are left alone, so the head and the body are two imports. It needs the rig in the scene. Open Folder makes the folder if it is missing and shows it in the file browser. The **Poses** row is the rig's pose solver files ([`assets.md`](assets.md#pose-files)), and it is for reading: it has no Save or Load button. Its status says how the solvers stand against their files, and when the scene has no solver, or the rig is not built, how many pose files there are. A tile that has more to say lists it in the Details section (`FileRow.more`; for the Poses tile, the steps to make the solver and load the poses). **Right-click the row** for **Open Pose Solvers** (the Pose Solvers editor on this rig), **Save Poses**, **Load Poses**, **Open Poses Folder** and **Restore Version...**.

**Open in Explorer.** The right-click menu of every tile ends with it: Explorer opens with the file selected, or with the nearest folder that exists when the file is not saved yet (`AssetFilesModel.reveal`, `reveal_in_explorer`).

**Warnings and errors.** A yellow triangle with a count and a red square with a count sit in the header, each only while it has something to say. The warnings are what the saved skeleton breaks of the last publish and the Markup tab's warnings. The errors are the lines of the last command that failed (a build with twenty problems is twenty lines), cleared by the next command. A click opens the lines in a popup that scrolls and never grows past a fixed height, so a long list takes no room from the window. The status line under the tabs says only the first line of an error and how many more there are.

**Tiles.** The Files tab is a grid of tiles (`bmaya.maya_ui.filetiles`), one for each owner of each file type: every skeleton under Skeleton, every rig under Rig scene, Control shapes and Template, every look under Model, Skin weights and Textures, with the types in the order above. The grid wraps to the window's width (two columns in a narrow dock, more in a wide one), the tiles share the width evenly, each is as tall as its font needs, and the grid scrolls when there are more rows than fit. A tile is drawn like a node of the Rig Template Editor: a stripe in the file type's colour (`theme.FILE_TYPE_COLORS`), a blue ring when selected, a red dot for a problem, a dashed outline for a file that is not saved yet, and a bar along the bottom on the owner you work on. Under the grid one line names the selected tile, says how its file stands (Saved, Not saved or Problem) and has its buttons: **Save** and **Load** on the owner you work on when its file type has them, **Build Rig** on the Rig scene tile, and **Make Current** on any other owner, because Save, Load and the scene tools are about the chosen owner. Under that line the **Details** section lists the facts of the file: when it was saved, the file and folder, the local versions, what Save and Load would say, the summary, notes and the long text. **Details** and **Look status** fold, start folded, and stay as you left them between sessions (the editor's `QSettings`, `bmaya` / `AssetEditor`). **Right-click a tile** for what it can do: the owner you work on has its scene tools, Save, Load and Build Rig, then Restore Version..., Load by Name, Open Folder and Import Textures where the file type has them, and Open in Explorer last. Any other owner's tile offers **Make Skeleton, Rig or Look Current** and **Open in Explorer**. A double click loads the chosen owner's file (a type that has Load) or makes another owner current. The table the tab used to show is gone: the tiles carry everything it did.

**Markup tab.** Shows the markup of what is selected, and reads the scene only while the tab is showing. For the selected **joints** it shows `usage`, `side`, `export` and `skin`. A field the joints agree on shows that value, and one they disagree on says **Mixed** (a check box is partly checked). Changing a field sets it on every selected joint that has markup, in one undo step: `rigJointMarkup(edit=True)` under the hood. A click on a mixed check box makes it on for all of them. The usage drop-down suggests the usages already in the scene. A side and usage must be unique on a skeleton (the joints of one namespace), so an edit that would give two joints the same pair is refused with the joints named, and a scene that already has such a pair shows it in a warning line. **Joints without markup** are marked from their own box: a usage, side, export and skin, and **Number them** when more than one joint is selected (ticked by default, and ticked again whenever several joints are selected after one or none), which names the usages `usage_00`, `usage_01` in selection order (the way Add Twist Joints does). Without it, only one joint can be marked at a time. **Remove Markup** clears the selected joints' markup. **Mirror Joints** and **Add Twist Joints...** run the menu tools of those names on the selection. For selected **rig controls** it lists each control's module, side, usage and mirror. Control markup is not editable: the build owns it and it is unique per rig (RigModules D25).

**Shapes tab.** Shows the shape of the selected rig controls and edits it across all of them, reading the scene only while the tab is showing. A rig control is a transform with one native curve shape for each part of its shape (RigModules D104), so the fields are: **Shape** (the plugin's shape list from `getRigControlShapeTypes`; picking one replaces the control's curves with the library's through `setRigControlShape`, placed by the control's current translate, rotate and scale), **Xray** (the curves' `alwaysDrawOnTop`), **Alpha** (`overrideColorA` on the curves, 0 to 1), and **Translate**, **Rotate** (degrees, XYZ) and **Scale** per axis, plus **Scale** for all three at once. A field the controls disagree on says **Mixed**. There is no Filled: the curves have no fill. The translate, rotate and scale fields read the control's `shapeState` attribute, a JSON string holding the matrix that took the library shape to the curves. An edit gives `setRigControlShape` a new matrix, which rebuilds the curves from the library shape about the control's origin, so a later shape change keeps the placement. The plugin locks the curves' control points, so a hand edit in the viewport cannot leave the matrix out of date. A shape is its type and that matrix, which is all the shape file saves, so a hand-moved point would not be saved either. A control from a rig built before the attribute existed reads as the identity until the rig is rebuilt. The **Edit** box picks the meaning of a change: **Set** gives every selected control the value, and **Adjust** adds it to each control's own (scale multiplies; alpha stays between 0 and 1). A scale of 0 is refused, a negative scale flips the shape, and a bad value changes nothing. Each edit is one undo step. **Scrubbing:** a middle-button drag left or right on any number field changes it by 1 for every 8 pixels of drag, or by 0.1 with Ctrl held, and applies live. The **Edit** box decides what a step does: in **Set** the field becomes its value plus the step when the controls agree on it, and each control moves by the step from its own value when the field says Mixed. In **Adjust** each control moves by the step from its own value, except that scale multiplies by 1 plus the step (so a step of 1 doubles it), and a drag that would take scale to 0 or below is refused. The whole drag, from the press to the release, is one undo step. The same drag works on any other form built from the Asset Editor's mixed-field form. **Copy Shape** remembers the shape of the active control, the last one selected: its type, its placement matrix, xray and alpha. **Paste Shape** gives every selected control that shape, as one undo step, replacing its type, placement, xray and alpha. **Mirror L>R** and **Mirror R>L** copy the shapes of one side onto the other (`mirrorRigControlShapes`) for the rig of the selected controls, or the chosen rig when none is selected. **Save Shapes** and **Load Shapes** are the Control shapes row of the Files tab.

**Guides tab** (RigModules D93). A scroll area, read only while the tab shows. A top row holds the **Tools** and **Make** menus, a **Presets** button and the **Display size**, which sets the size of every guide's pin spheres, axes and joint frames (`setRigGuideDisplaySize`). **Guides** is a folding section holding a tree of the scene's guides under their parent guide (kind, side, joint count, and the solver's warnings in a column with the text as its tool tip). The tree takes the spare height while it is open. **Properties** folds too, and both stay as left between sessions. A middle-button drag on the Joints or the Shape pins box changes the count (one undo step for the drag; a Mixed box says so on the status line and changes nothing). The window scrolls when it is shorter than the open sections. Picking rows selects those guides in the scene, and selecting a guide's pins or joints, in the viewport or the outliner, picks its row. The tree has no menu of its own: every tool is in **Tools** and acts on the guides selected in the scene, wherever they were picked (the tree, the outliner or the viewport).

**Properties** (a section that folds, open by default) edits the selected guides, one or several, through `bmaya.maya_ui.assetwidgets.MixedFieldForm`: a setting the guides disagree on says **Mixed**, and an edit changes it on every selected guide it applies to, in one undo step. A field that applies to none of the selected guides is hidden, and a line says when an edit leaves some alone (a limb among chains). **Name** is the full name (`<name>_##_<L|R|M>_GDE`, `renameRigGuide`) and edits only with one guide selected. **Type** and **Side** are shown and not editable: no command changes them (the side is part of the name; make the guide again). **Joints** (`setRigGuideJointCount`), **Start index** (`setRigGuideStartIndex`: the number of the chain's first joint, for a ribbon half that continues another; the command renames the guide and its nodes to match and the selection follows; it is editable for one guide at a time, a drag changes it like Joints, and it is hidden when the plugin does not report it), **Placement** (`pins` or `curve`), **Curve fit** (`cv` or `through`) and **Shape pins** are a chain's, and the last two show for a curve chain. A change of placement, fit or shape pins moves joints by the fit's error, so the tab applies it at once, with no dialog, as one undo step, and the status line gives each guide's average joint error, with `!!` when it is over the tolerance (0.001 of the chain's length). The report with every joint's error is what `setRigGuidePlacement` returns. When an edit makes two guides build the same joint (the `makes the joint X that <guide> makes too` warning of `getRigGuides`), the status line says so right after the edit, the properties panel lists the selected guides' warnings, and the Guides list's Warnings column counts them; nothing is renumbered for you, because renaming joints would move skin weights saved by joint name. What is shown and which command an edit calls is `bmaya.core.asset.guidefields`, so the tab holds no guide rule.

**Tools** has **Add Guide...** (a dialog with combo boxes for the type, side and joint count, a name, and the guide joint it hangs from; the selected guide's end is the default; a chain picks its joint count and its shape: a pin per joint, a curve through shape pins, or a curve with CV pins, which are control vertices the curve does not touch, to shape a long even chain such as a tail; a limb and an aim take joint names), **Duplicate**, **Rename...**, **Delete** (each guide whole, with its Right guide and every guide hanging from it, which are deleted too and not re-parented; Maya's undo brings it back), **Mirror On** and **Mirror Off** (a live Right follower of a Left guide), **Fit Lengths** (a curve chain) and **Create Guides from Skeleton** (guides that rebuild the skeleton in the scene and its markers; the chosen rig's template says which joints are a limb or an aim; the skeleton is not changed). **Make** has **Make Skeleton...**, which shows what the guides would create, move and change and what no guide makes, and asks before it makes it, **Make Markers**, and **Remove joints no guide makes** (off by default, so a joint made by hand is left alone). **Presets** is a button that opens a small popup under it (`bmaya.maya_ui.widgets.ListPopup`): the list of the shipped and user presets with their source, and the buttons **Load** (a double click or Enter does it too), **Add...**, **Rename...** and **Remove**. Load creates the picked preset's guides, hung under a guide pin (such as `arm_00_L_GDE.end`) when you name one. Add asks for a name and saves the selected guides as a user preset in the asset's project, `presets/rigging/guides/<name>.json` (it writes one file and touches no code repository), and is off with no selection or no project. Rename and Remove work on user presets only: a built-in preset can only be loaded. The popup closes on Escape, on a click outside and when a button acts. Not in the tab yet: pin insert and remove, `stretch`, `spacing` and per-joint export and skin flags; use `insertRigGuidePin`, `removeRigGuidePin`, the channel box and `setRigGuideJointFlags` for those.

**Naming tab.** Renames the selected joints, rig controls, modules, constraints and meshes into the naming convention (RigModules `docs/naming.md`), reading the scene only while the tab is showing. **Name** is the root (`upperArm`, a lowercase letter then letters and digits), **Side** is Left, Right or Center, and **Start at** is the number of the first node, 0 by default. **Rename** numbers the nodes from it in selection order, so three joints with `finger`, Left and 2 become `finger_02_L_JNT`, `finger_03_L_JNT` and `finger_04_L_JNT`. Selecting a node already in the convention fills the three fields from it. **Mirror Names** swaps Left and Right in each selected name and keeps its root and number (`arm_01_L_JNT` becomes `arm_01_R_JNT`). It refuses Center nodes and names outside the convention, and when a target name is taken nothing is renamed. The kind (`JNT`, `CTRL`, `MOD`, `CON`, `GEO` for a mesh's transform) comes from the node's type, and a namespace stays. Opening the tab turns on Maya's selection order tracking (`selectPref(trackSelectionOrder=True)`), which the numbering needs. One undo step. The rules are RigModules' `renameRigNodes`, so the tab holds none of them. Renaming joints of a skeleton that a rig was built on changes its hash, so rename before the build.

The window is widgets and connections only. `bmaya.maya.asseteditor.AssetEditorSession` is the view-model, with no Qt: `context` (an `AssetContext`: `asset_id`, `skeleton`, `rig`, `look`, and the `skeletons()`, `rigs()` and `looks()` the asset has), `asset_ids`, `files` (an `AssetFilesModel` of `FileRow`, with `save`, `restore`, `load`, `run_tool` (a row's `RowTool`, such as Add Foot Markers), `pose_solvers_opener` (set by the window to `posesolvers.show_window`: what the Poses row's Open Pose Solvers calls, with the rig's namespace) and `build_rig`), `shapes` (a `bmaya.maya.shapemodel.ShapeModel`: `summary`, `controls`, `fields`, `enum_names`, and `set_field(name, value, mode)` with `mode` `"set"` or `"adjust"`, `mirror` and `set_active`), `markup` (a `bmaya.maya.markupmodel.MarkupModel`: `summary`, `joints`, `marked`, `unmarked`, `fields` (a `FieldState` each: one value or mixed), `usages`, `warnings`, `controls`, and `set_field`, `add_markup`, `remove`, `mirror_joints`, `add_twist_joints` and `set_active`), the `changed` event, `rig_mismatch()`, and the commands `set_asset`, `use_active_rig`, `create_project`, `create_asset`, `create_rig`, `create_look`, `refresh`, `watch_selection(bool)` and `close()`. A file type's needs are a `FileAction` in `bmaya.maya.assetfiles.ACTIONS`, so a new one (textures, shaders, tracked high-res files) is an action and a handler, with no change to the window. The widgets (`AssetPicker`, `OwnerCombo`, `FileStatusTable` and `MixedFieldForm`, a form of fields edited across a selection that is described by `bmaya.core.fieldset.FieldSpec` and `FieldState`) are in `bmaya.maya_ui.assetwidgets` and take plain lists, so another window can use them.

### The library browser

`bmaya.maya_ui.librarybrowser.show_window` (RigModules `design/library-browser.md`, D51) opens one docked window on the active rig's pose and animation library, and follows the active rig. It lists the files of three sources: **Approved** (the rig's own `controlposes` and `controlanims`), **Shared** (those of the rig it was copied from, when `rig.json` names a source) and **User** (your own, [`assets.md`](assets.md#library)). Each has a chip that shows or hides it.

- **Poses and Animations** are two tabs, two libraries.
- **Search** is the box under the tabs: free words match the name, tags and description, and `tag:fist`, `template:Human`, `by:bmorgan`, `region:hands`, `status:final`, `category:` and the other terms ([`assets.md`](assets.md#library)) match a field. **Filter** lists the tags, templates, regions, statuses and categories in use, and picking one writes its term in the box (a second pick takes it out), so nobody needs the syntax.
- **List** shows a name (with a pose or keyframe icon) and the source. **Details** adds tags, template, author, date and frames, and a click on a header sorts. A file that can't be read is red, and one that has controls the rig lacks is amber.
- **Under the list** are what the selected file holds (controls, channels, unmatched controls), its template, skeleton and author, its description, and warnings: controls the rig lacks, a frame rate the scene doesn't have (the load would be refused), and a status or rig region that the project's `project.json` doesn't list.
- **Apply** loads the selected file onto the **scope**: *Whole rig* (where the browser opens), *Selection*, *Auto* (the selected controls, else the whole rig) or a **mask**, the rig's own (one per module type, side and module), the team's and your own, picked by control markup and never by name, and narrowed by the selection. **Mirror** puts the Left side on the Right and the Right on the Left in the file's data before it is written. **Start at** is for animations: empty means the frames it was saved on, and **Now** fills the current frame. Apply is one undo step. Only a double click, Return or the button applies: a click, a hover or an arrow key only selects. **Masks** saves the selected controls as a mask of yours (it becomes the scope), and deletes one of yours.
- **Blend** (poses only, RigModules D72): drag the slider to blend the scope from its pose at the press towards the selected pose. 100% is the pose, and up to 150% adds more of it. A drag moves in 5% steps and writes only when the step changes. It springs back to 0 on release, so you can blend again, and the whole drag is one undo step. Escape during the drag puts the start pose back. A middle-drag on a pose in the list does the same, 200 pixels to the right being 100%. The right-click menu's **Blend** submenu adds 25, 50 or 75% in one step from the current pose, so repeated steps compound. **Mirror** applies to a blend too.
- **Save** writes the scope into your own library: type a name (a free one, `pose_001`, is offered) and press Return, with comma-separated **Tags** if you like (the tags in use are offered as you type). A pose stores the scope's channels, and an animation its keys over the playback range, which the window shows. A name you already have asks before it replaces. The tags clear after a save.
- **Right click** a file for Apply, Copy to My Library (Approved and Shared files), and Rename, Edit Tags and Description and Delete (your own files only: the others are disabled, not hidden). Delete keeps a local version.
- The window reads the library again each time it opens and on Refresh, and nothing watches the disk. An error from any button goes to the log and to the line at the bottom.

The window is widgets and connections only. `bmaya.maya.librarybrowser.LibrarySession` is the view-model, with no Qt ([`architecture.md`](architecture.md)); the window asks the questions a session must not (replace, rename, delete, a mask's name) through the `Prompter` and a small tags dialog. The docked window is checked in a GUI Maya by `tests/gui/librarybrowser/run.bat` (manual).

| Tool | Does |
|---|---|
| Save Pose... | Saves the pose under a name you type (a free `pose_001` is offered), in your own library of the rig: `<projects root>\user\<login>\animlibrary\<asset id>\<rig>\controlposes`, as `<name>.controlpose.json` with the author, template and skeleton in its `meta`. No source control. Asks before replacing a file. Before the asset folder exists, a file dialog |
| Load Pose... | Loads a pose file chosen in a dialog that opens in your own library, else in the asset's `controlposes` (`posetools.load_pose`, one undo step) |
| Save Animation... | Saves the keys over the playback range under a name, in your own library's `controlanims`, as `<name>.controlanim.json`. Before the asset folder exists, a file dialog |
| Load Animation... | Loads an animation file, keyed at the frames it was saved on (`posetools.load_animation`, one undo step) |
| Load Animation Mirrored... | The same, with the Left side's keys on the Right and the Right's on the Left |
| Mirror Pose | `cmds.mirrorRigPose`. The command picks the source side: the side of the selected controls when they share one, else Left |
| Mirror Pose Left to Right / Right to Left | The same, with the direction chosen |
| Flip Pose | `cmds.flipRigPose`: swaps the sides |
| Zero Pose | `cmds.zeroRigControls`: every control to its rest |
| Key All Controls | `rigmodules.pose.key_rig`: keys every channel on every control of the active rig |
| Key Selected Modules | `rigmodules.pose.key_modules`: keys the controls of the modules the selection names (a selected module node, or the module of a selected control). Raises when the selection names none |

#### pose solvers

Authoring and files for the RBF pose solvers (RigModules [`pose-solver.md`](../../RigModules/docs/pose-solver.md), D98), in `bmaya.maya.posesolvertools`. Each tool is one RigModules command. The solver it acts on is the selected `rigPoseSolver` node, else the only solver of the active rig, else a choice between the active rig's solvers. A pose is chosen from the solver's own list, and a name is typed in a small prompt. Results go to the log. Nothing is keyed.

| Tool | Does |
|---|---|
| Add Pose... | `cmds.setRigPose`: an empty pose slot under the name you type, held at weight 0 |
| Capture Pose... | `cmds.setRigPose(capture=True)`: the drivers as posed and the ghosts' offsets, into a pose you choose (or a new one) |
| Remove Pose... | `cmds.removeRigPose` |
| Rename Pose... | `cmds.renameRigPose` |
| Mirror Solver Pose... | `cmds.mirrorRigSolverPose` onto the opposite-side solver (`_L_` and `_R_` swapped in its name), else onto a solver you choose |
| Show Pose Solvers / Hide Pose Solvers | `cmds.showRigPoseSolvers` and `hideRigPoseSolvers` for the namespace of the selected solver, else of the active rig |
| Save Solver Poses... / Load Solver Poses... | `cmds.saveRigSolverPoses` and `loadRigSolverPoses`, with a file dialog for a `*.rigposes.json`. A load whose ids differ from the solver's warns |
| Print Pose Solver | `cmds.getRigPoseSolver`: drivers, targets, status and live weights, to the log |
| Print Remap | `cmds.getRigRemap`: a `rigRemap`'s channels as the template's JSON, with the ramp as sculpted now |
| Edit Solver... | `cmds.editRigPoseSolver` through prompts: pick the solver, then add or remove a target or a driver (only candidates that would not make a dependency cycle are offered). One undo step |
| Delete Solver... | `cmds.deleteRigPoseSolver` after a confirmation: the solver, its fixups, ghosts and draw. One undo step |
| Create Pose Solvers... | `cmds.createRigPoseSolvers` (through `create_pose_solvers`, which the editor's New solver shares) on the active rig from a JSON file: a template (its `poseSolvers` list, and its path for a relative `poseFile`) or a bare list |

The [Pose Solvers editor](pose-solvers.md) is a separate window (RigModules menu, panels). Its Tools menu holds the same files, prints, Create from file, and Edit and Delete Solver as this submenu, acting on the solver selected in the window, and adds what the submenu does not have: Mirror All Poses to Twin, Copy Poses to Solver, Solver Settings, Check Solver and Select Target Controls.

#### clip

Clips are FBX files ([`clips.md`](clips.md)).

| Tool | Does |
|---|---|
| Capture Joint Clip... | Captures the active rig's export joints over the playback range as a clip, under a name typed in a dialog, in the asset's `exports` folder. Asks for a `.fbx` file before the asset folder exists |
| Capture Joint Pose... | The same at the current frame, as a clip with one pose |
| Pose From Joint Pose... | Sets the selected controls, or the whole active rig, from a one-pose clip chosen in a dialog that opens in `exports` (`cmds.poseRigFromJointPose`). Uses the bone map beside the FBX when there is one |
| Animate From Joint Clip... | Keys them from a clip (`cmds.animateRigFromJointClip`), with the ControlAnim beside the FBX as the sidecar when there is one |
| Save Skeleton Export | Writes the active rig's skeleton export into the `exports` folder of its skeleton. Needs the asset folder |
| Check Clip Against Skeleton... | Checks an animation FBX against the skeleton export of the active rig's skeleton, naming every joint whose name or parent differs |
| Edit Clip Properties... | Sets loop, root motion and additive type of a clip's `animproperties` in a small dialog, keeping its events and curves |

#### debug

| Tool | Does |
|---|---|
| Data Metrics Viewer | Opens the [usage viewer](usage.md#the-data-metrics-viewer) (`rigmodules.debug.data_metrics_viewer`), a floating window onto the local usage data: what is used most, what is slow, repeated or retried, and the log warnings and errors people hit |

### Scripts call the same functions

Every tool above is a call into `bmaya.maya.assettools`, `bmaya.maya.posetools` or `bmaya.maya.rigging.joint`, and those functions take arguments, so scripts and batch jobs call them without the dialogs. The functions at the top of `assettools` (`new_rig`, `new_look`, `save_skeleton`, `load_skeleton`, `save_model`, `build_rig`, `save_rig`, `save_control_shapes`, `load_control_shapes`, `save_pose`, `save_animation`, `save_joint_clip`, `save_skeleton_export`, `check_clip_skeleton`, `set_clip_properties`, `save_skin_weights`, `load_skin_weights`, `mark_meshes_for_skinning`) are the scriptable ones. The `*_interactive` functions below them are the menu's entry points: they read the active rig and ask through a `Prompter` (Qt dialogs in a GUI session), then call them. A script can run an entry point too, with its answers in a `bmaya.core.prompts.ScriptedPrompter` ([`architecture.md`](architecture.md#questions-a-tool-asks)). In mayapy with no prompter, a question raises `PromptError` naming it rather than waiting on a dialog.

```python
import bmaya.maya.assettools

bmaya.maya.assettools.new_rig("shooter\\main\\characters\\hero", r"C:\rigs\human.json", "body")   # rigs/body, rigName "body"
bmaya.maya.assettools.new_look("shooter\\main\\characters\\hero")                         # looks/default
bmaya.maya.assettools.save_skeleton("shooter\\main\\characters\\hero")                    # the scene's joints, skeletons/default/skeleton.json
bmaya.maya.assettools.save_model("shooter\\main\\characters\\hero", "default")            # the scene's meshes, meshes only
rig_root = bmaya.maya.assettools.build_rig("shooter\\main\\characters\\hero", "body")      # into hero_body, with the default look
face_root = bmaya.maya.assettools.build_rig("shooter\\main\\characters\\hero", "face")    # a face rig.json names the body as its parent: follows hero_body
bmaya.maya.assettools.save_control_shapes(rig_root)                                  # rigs/body/shapes.json
bmaya.maya.assettools.save_skin_weights(rig_root, "default")                         # looks/default/weights/*.json
bmaya.maya.assettools.apply_look(rig_root, "winter")                                 # swaps the rig's look: no controls or animation change
bmaya.maya.assettools.publish_rig("shooter\\main\\characters\\hero", "body")          # rigs/body/publish/<id>/ with copies of its inputs
bmaya.maya.assettools.build_rig("shooter\\main\\characters\\hero", "body", publish="latest")   # built from that publish, not the working files
bmaya.maya.assettools.save_rig(rig_root)                                             # rigs/body/hero_body_rig.ma
```

## The active rig

`bmaya.maya.activerig` picks the RigModules rig the menu tools act on. Selecting any node of a rig (a control, a joint the rig drives, a module or the rig root) makes that rig active, and it stays active while other things are selected. A new or opened scene makes its first rig active. The Script Editor logs `Active rig: <rig root>` when it changes.

| Function | Does |
|---|---|
| `get_active_rig()` | The tracker's rig while it still exists, else the selection's rig, else the scene's first rig. Returns a `rigmodules.query.RigInfo`. Raises `RuntimeError("There is no RigModules rig in the scene.")` when there is none. Works without a tracker, so batch jobs and tests can call it |
| `rig_from_selection()` | The rig of the most recently selected node that belongs to one, or `None`. Checks at most the last 32 selected nodes, because it runs on every selection change |
| `first_rig_in_scene()` | The first rig `rigmodules.query.get_rigs()` returns, or `None` |
| `ActiveRigTracker()` | Singleton that follows the active rig through `EventsRegistry` selection, new-scene and open-scene callbacks. `current()` returns the running one, `stop()` removes its callbacks, `refresh()` recomputes the active rig |
| `ActiveRigTracker.changed` | An `Event` that emits the rig root (or `None`) when the active rig changes, and once more on `refresh()` when it stays the same, because the scene's rigs may have changed. It belongs to the class, so a listener survives `stop()` and a new tracker. `build_rig` makes the rig it builds the active one |

Nodes are matched to rigs by `rigmodules.query.find_rig_info`, which walks the rig's connections. A broken rig is skipped, because `getRigInfo` has already reported it. Startup starts the tracker once the plugin loads, and not in batch.

## Tests

The registry, its checks and `run_tool` are tested in `tests/core`, with `build_menus` and both editors offscreen in mayapy. The RigModules menu layout, every registry call and each tool run in Maya are tested in `tests/rigging/rigmodules_menu`, the asset tools in `tests/asset/test_maya_asset_tools.py`, the tracker in `tests/asset/test_maya_active_rig.py` and the panel's session, the tracker event and the plain pose functions in `tests/asset/test_maya_rigpanel.py`, and the panel window over a fake session, and on a real rig when `RIGMODULES_PLUGIN` is set, in `tests/core/test_maya_rigpanel_view.py` ([`../tests/README.md`](../tests/README.md)).
