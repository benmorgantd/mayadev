# Rig Template Editor

A floating window for reading and editing a RigModules rig template (`template.json`): a node graph of the rig's modules, constraints, pose solvers and remaps, with a properties sidebar. The template format is RigModules' ([`templates.md`](https://github.com/benmorgantd/cpp-rigmodules/blob/main/docs/templates.md)); this page is about the editor.

Code: `bmaya.maya_ui.rigtemplateeditor` (the window), `templateinspector` (the sidebar), `graphview/` (the graph), and `bmaya.core.rigtemplate` (Maya-free: `graph`, `edit`, `layout`, `schema`, `ramp`, `jsonfmt`, `source`).

## The plugin is the source of truth

The editor keeps no list of module types, `moduleArgs`, child plugs, sockets, control shapes, constraint types, solver settings or the naming rule. `bmaya.core.rigtemplate.schema` reads them once from the RigModules plugin (`cmds.getRigTemplateSchema`) and asks it for a module's ports as the arguments change. A module or argument added to RigModules shows up with no change here.

With no plugin loaded the editor still opens a template: the Add menus for modules and constraints are empty, every `moduleArgs` key is a JSON text field, a module shows only the ports the template names, and nothing is checked. There is no fallback copy of the tables.

## The window

| Part | What it does |
|---|---|
| Header | The asset and rig, Use Active Rig, Build Rig with its Force New Scene checkbox, and the module filter. Build Rig builds the saved template in the open scene (unsaved edits are saved first, asked). With Force New Scene on, the build is preceded by `cmds.file(new=True, force=True)`: the open scene is discarded without asking. The checkbox is remembered between sessions (editor settings, default off) |
| Graph | Modules are nodes, `parentStructure` entries are edges (a dashed edge is a `matrixParentStructure` one), and a constraint or pose solver is a pill on the module its target plug sits on. Plugs are hollow circles on a node's left edge and sockets filled circles on its right, coloured by role (chain, control, bind, ik, aim, matrix) |
| Sidebar | The rig's fields, or the selected module's or entry's: name, side, mirror, shape, arguments, parents. Each edit is one undo step. A number box selects its number when clicked, so typing replaces it (`.5` is 0.5), and Enter or leaving the box commits. The drivers of a constraint or solver are divided by a line with room above and below it |
| Status line | Modules, constraints and errors. The errors' list opens from the icon |

A node's collapse mode is Minimal (title only), Partial (the plugs and sockets the template connects) or Full (every port the module has, with a word for what each is, and its arguments). Numbered ports (`index_<n>`, `bind_<n>`) fold under one row once a node has three or more. Dropping a wire on a node's body offers every port that fits, so a port that is not drawn can still be connected.

**Header and files.** Opening a template (the Asset Editor's Template row, Load Template, Open Recent) sets the asset and rig combos to the asset and rig whose `template.json` it is; a file no asset owns leaves them as they were. Opening does not load twice, and an editor with unsaved edits is still raised and left alone.

**Where a constraint's weights live.** Under the Control chooser, the Drivers section says it in one line, from the control's `kind` in the schema and the rows in the list, and updates as either changes. A control with one driver: the weight is rig data, not keyable. With several drivers: each weight is a keyable `space_<label>` channel on the control (the label defaults to the driver id). A TwoBoneIk's pole follows its IK handle through a one-driver constraint (`arm_00_L_MOD.armIK_00_L`), and a plug target on the pole or settings is refused: pick the control instead. The line is empty with no drivers.

**New constraint.** Add > Constraints with a module selected (or one of its constraints) targets that module's first child plug that has a control and that no constraint targets yet, so the pill lands on the module at once; change the plug or add drivers in the sidebar. With nothing selected it has no target and sits on the layout, as before. **Default name.** A constraint is named `space_##_<side>_CON` from the side of its target's module: `space_00_L_CON` on a Left module, `_R_` on Right, `_M_` on Center or with no target; the index is the first free one. When the target is set later in the sidebar the name follows the new side, but only while it is still the untouched default (`space_##_[LRM]_CON`): a name you typed stays. Nothing is renamed on load, so templates written before keep their names. The Control chooser fills the width of the form row and shows the label from its start; a row narrower than the label has it as the tip.

### What a port is for

Beside each port's name are up to two marks, drawn in the colour of the edge that use makes:

| Mark | Means | Template key |
|---|---|---|
| Grey square | A DAG parent: a plug's control is reparented under the socket's control | `parentStructure` |
| Blue outlined square | A matrix parent and nothing else: the port has no control (an `endFollow` or `ikTarget` plug, a ReverseFoot pivot) | `matrixParentStructure` |
| Amber diamond | A constraint driver (a socket) or target (a plug with a control) | a constraint's `drivers` and `target` |

A port with both marks does both: a plug with a control can be a DAG parent's child, take a matrix parent (hold Shift when connecting) and be a constraint's target, and a socket with a control can parent, drive and be a matrix source. A mark is bright when the template uses the port that way and quiet when it only could. The hover tip lists the same in words, and *View > Show Port Legend* keeps a key in the view's bottom left corner (the choice is remembered). The marks come from the schema's `matrixOnly` flag and the rules in RigModules `docs/templates.md`; the editor keeps no table of them.

A port the module has only when a bool argument is on (an fkStyle ribbon's `endFollow`, `ikStart` and `fk_<n>`) is listed in Full mode with a quiet circle and the word `needs fkStyle`. Connecting to it, by a drop on the port or by the list a drop on the node offers, turns the argument on and makes the connection as one undo step. Which ports a bool unlocks is found by asking the plugin for the ports with each unset bool turned on; there is no table.

### Keys

| Key | Does |
|---|---|
| 1, 2, 3 | Collapse the selected nodes to Minimal, Partial or Full |
| L | Auto Layout: columns by parent depth, left to right. A loop is cut at the module that has a parent from outside it, and a matrix parent counts as a parent |
| F | Frame the selection, or everything |
| Tab | A search popup at the cursor, the search field focused: type words (any order, ignoring case, over the name and its category: `fk` lists FkChain and FkHierarchy) to filter every Add entry across Modules, Constraints, Solvers, Remaps and Comments. Up and Down move the highlight (the top match is highlighted), Enter or a click adds it, Escape closes. Tab does what Enter does when the filter leaves exactly one entry shown (with several shown it does nothing). The new node lands at the cursor. The Add menu of the menu bar is unchanged |
| Delete | Remove only the selected modules, entries or connections ([Delete](#delete)) |
| Ctrl+Z, Ctrl+Shift+Z | Undo and redo |
| Ctrl+O, Ctrl+S, Ctrl+Shift+S | Open a template, save the template and its layout together, save both as another file |

### Menus

- **File.** Load Template, **Open Recent** (each entry shows the template's `rigTemplateName`; a file without one, or two with the same name, show the end of the path, widened until they differ; the full path is the tooltip), Save Template (the template and its layout, one command), Save Template As.
- **Edit, Add, View.** Undo and redo, select all, group and ungroup, delete; one Add entry per module type and constraint type the plugin lists, plus Pose Solver and Remap; collapse and layout commands, and what the graph draws.
- **Validate.** *Check Template* checks what the template alone shows: names, references and parent loops. *Check With RigModules* sends the template's text to `cmds.validateRigTemplate` and lists its errors and warnings, each with its path. It does not resolve joints or run the constraint or loop checks, so a clean result is not a build. `createRigFromTemplate` is the final word.

## Delete

Delete is light, so a module can be swapped out: it removes the selected thing and nothing else.

- **No cascade.** Deleting a module removes its entry only. The parent entries, constraint targets and drivers, pose solver targets, remaps and arguments such as a foot's `ikFkDriver` that named it stay in the template as written, and no confirmation is asked. Deleting a constraint, solver or remap, or a connection, never touched anything else.
- **Dangling references are errors.** Each shows as a problem on the node that holds it (`there is no module '...'`, `The target '...' names no module`, `The driver '...' names no module`), in the status line count and its list, and in Check Template. A constraint or solver whose target is gone sits on the layout node until it is given a new target. An edge to a missing module is not drawn. The status line says how many references the delete left pointing at nothing. A module name written in an argument (`ikFkDriver`) is plain text to the editor, so only *Check With RigModules* can report that one.
- **No node moves.** The remaining nodes keep their positions, modes, sizes and groups; only the deleted node's entries are dropped from the layout (a group left with one member goes). Auto layout still places a node that has no saved position when a template loads, and runs on L and on a collapse-all, but never on delete. (The cause was `edit.name_changes`, which paired old and new entries by position: after a delete it read every later node as renamed and moved its saved position onto its neighbour.)
- **Undo restores exactly** the template and the layout as they were, and redo repeats the delete.

## What is saved where

The template is the model: a loaded dict, changed only by `core.rigtemplate.edit` functions applied to a copy, which the window pushes as one command on a `QUndoStack`. What the editor keeps for itself (node positions, collapse modes, named groups, comments, which numbered-port rows are open) is written to `template.layout.json` beside the template, in the same undo stack, and never to the template: RigModules rejects a template key it does not know, so none of it can live there.

The sidecar (`core/rigtemplate/layout.py`) is one file per template, with a `formatVersion` (now 2). A file with none is version 1, and `MIGRATIONS` takes an older file forward one version at a time on load. A file newer than the editor reads is shown as far as it is understood, with a warning in the status line, and a save leaves it alone. A file that cannot be read is said so, and the next save replaces it. Keys are sorted and a position is one line, so a moved node is a one-line diff. A node the template no longer has loses its entries on the next save.

**Comments** are notes on the graph: Add > Comment (a sticky note) or Comment Frame (a tinted rectangle behind the nodes it covers, which only its top strip and corner take the mouse in). Double-click edits the text, Edit > Comment sets the tint or switches note and frame, and the corner resizes. A comment is `{"id": "#1", "text", "pos", "size", "color", "framed"}` in the sidecar's `comments` list, by id, and a frame holds nothing: Group Selected with a frame and nodes puts them in one group (`members` may hold a comment id), which then moves and collapses them together. Delete removes the selected comments with no template edit, and with nodes it is one undo step. Auto layout leaves comments where they are. There is no copy and paste yet. The recent list is in `QSettings` (`bmaya`, `RigTemplateEditor`).

## Tests

`tests/core/test_maya_rigtemplate_*.py` run in mayapy offscreen and need the RigModules plugin: `tests/core/rigmodules_plugin.py` loads it from `RIGMODULES_PLUGIN` (a path to `RigModules.mll`, [`setup.md`](setup.md)) or by name from `MAYA_PLUG_IN_PATH`, and skips the file when it cannot. Set `RIG_TEMPLATE_REFERENCE` to a large template (a `template.json`) to also check it for unknown arguments and for `validateRigTemplate` errors. The look is checked by hand in a GUI Maya at 100% and 200%.
