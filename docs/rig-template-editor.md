# Rig Template Editor

A floating window for reading and editing a RigModules rig template (`template.json`): a node graph of the rig's modules, constraints, pose solvers, push outs and remaps, with a properties sidebar. The template format is RigModules' ([`templates.md`](https://github.com/benmorgantd/cpp-rigmodules/blob/main/docs/templates.md)); this page is about the editor.

Code: `bmaya.maya_ui.rigtemplateeditor` (the window), `templateinspector` (the sidebar), `graphview/` (the graph), and `bmaya.core.rigtemplate` (Maya-free: `graph`, `edit`, `layout`, `schema`, `ramp`, `jsonfmt`, `source`).

## The plugin is the source of truth

The editor keeps no list of module types, `moduleArgs`, child plugs, sockets, control shapes, constraint types, solver settings or the naming rule. `bmaya.core.rigtemplate.schema` reads them once from the RigModules plugin (`cmds.getRigTemplateSchema`) and asks it for a module's ports as the arguments change. A module or argument added to RigModules shows up with no change here.

With no plugin loaded the editor still opens a template: the Add menus for modules and constraints are empty, every `moduleArgs` key is a JSON text field, a module shows only the ports the template names, and nothing is checked. There is no fallback copy of the tables.

## The window

| Part | What it does |
|---|---|
| Header | The asset and rig, Use Active Rig, and the module filter |
| Graph | Modules are nodes, `parentStructure` entries are edges (a dashed edge is a `matrixParentStructure` one), and a constraint or pose solver is a pill on the module its target plug sits on. Plugs are hollow circles on a node's left edge and sockets filled circles on its right, coloured by role (chain, control, bind, ik, aim, matrix) |
| Sidebar | The rig's fields, or the selected module's or entry's: name, side, mirror, shape, arguments, parents. Each edit is one undo step |
| Status line | Modules, constraints and errors. The errors' list opens from the icon |

A node's collapse mode is Minimal (title only), Partial (the plugs and sockets the template connects) or Full (every port the module has, with a word for what each is, and its arguments). Numbered ports (`index_<n>`, `bind_<n>`) fold under one row once a node has three or more. Dropping a wire on a node's body offers every port that fits, so a port that is not drawn can still be connected.

### Keys

| Key | Does |
|---|---|
| 1, 2, 3 | Collapse the selected nodes to Minimal, Partial or Full |
| L | Auto Layout: columns by parent depth, left to right. A loop is cut at the module that has a parent from outside it, and a matrix parent counts as a parent |
| F | Frame the selection, or everything |
| Tab | A search popup at the cursor, the search field focused: type words (any order, ignoring case, over the name and its category: `fk` lists FkChain and FkHierarchy) to filter every Add entry across Modules, Constraints, Solvers, Collisions, Remaps and Comments. Up and Down move the highlight (the top match is highlighted), Enter or a click adds it, Escape closes. The new node lands at the cursor. The Add menu of the menu bar is unchanged |
| Delete | Remove only the selected modules, entries or connections ([Delete](#delete)) |
| Ctrl+Z, Ctrl+Shift+Z | Undo and redo |
| Ctrl+O, Ctrl+S, Ctrl+Shift+S | Open a template, save the template and its layout together, save both as another file |

### Menus

- **File.** Load Template, **Open Recent** (each entry shows the template's `rigTemplateName`; a file without one, or two with the same name, show the end of the path, widened until they differ; the full path is the tooltip), Save Template (the template and its layout, one command), Save Template As.
- **Edit, Add, View.** Undo and redo, select all, group and ungroup, delete; one Add entry per module type and constraint type the plugin lists, plus Pose Solver, Push Out and Remap; collapse and layout commands, and what the graph draws.
- **Validate.** *Check Template* checks what the template alone shows: names, references and parent loops. *Check With RigModules* sends the template's text to `cmds.validateRigTemplate` and lists its errors and warnings, each with its path. It does not resolve joints or run the constraint, collision or loop checks, so a clean result is not a build. `createRigFromTemplate` is the final word.

## Delete

Delete is light, so a module can be swapped out: it removes the selected thing and nothing else.

- **No cascade.** Deleting a module removes its entry only. The parent entries, constraint targets and drivers, pose solver targets, push outs, remaps and arguments such as a foot's `ikFkDriver` that named it stay in the template as written, and no confirmation is asked. Deleting a constraint, solver, push out or remap, or a connection, never touched anything else.
- **Dangling references are errors.** Each shows as a problem on the node that holds it (`there is no module '...'`, `The target '...' names no module`, `The driver '...' names no module`), in the status line count and its list, and in Check Template. A constraint or solver whose target is gone sits on the layout node until it is given a new target. An edge to a missing module is not drawn. The status line says how many references the delete left pointing at nothing. A module name written in an argument (`ikFkDriver`) is plain text to the editor, so only *Check With RigModules* can report that one.
- **No node moves.** The remaining nodes keep their positions, modes, sizes and groups; only the deleted node's entries are dropped from the layout (a group left with one member goes). Auto layout still places a node that has no saved position when a template loads, and runs on L and on a collapse-all, but never on delete. (The cause was `edit.name_changes`, which paired old and new entries by position: after a delete it read every later node as renamed and moved its saved position onto its neighbour.)
- **Undo restores exactly** the template and the layout as they were, and redo repeats the delete.

## What is saved where

The template is the model: a loaded dict, changed only by `core.rigtemplate.edit` functions applied to a copy, which the window pushes as one command on a `QUndoStack`. What the editor keeps for itself (node positions, collapse modes, named groups, comments, which numbered-port rows are open) is written to `template.layout.json` beside the template, in the same undo stack, and never to the template: RigModules rejects a template key it does not know, so none of it can live there.

The sidecar (`core/rigtemplate/layout.py`) is one file per template, with a `formatVersion` (now 2). A file with none is version 1, and `MIGRATIONS` takes an older file forward one version at a time on load. A file newer than the editor reads is shown as far as it is understood, with a warning in the status line, and a save leaves it alone. A file that cannot be read is said so, and the next save replaces it. Keys are sorted and a position is one line, so a moved node is a one-line diff. A node the template no longer has loses its entries on the next save.

**Comments** are notes on the graph: Add > Comment (a sticky note) or Comment Frame (a tinted rectangle behind the nodes it covers, which only its top strip and corner take the mouse in). Double-click edits the text, Edit > Comment sets the tint or switches note and frame, and the corner resizes. A comment is `{"id": "#1", "text", "pos", "size", "color", "framed"}` in the sidecar's `comments` list, by id, and a frame holds nothing: Group Selected with a frame and nodes puts them in one group (`members` may hold a comment id), which then moves and collapses them together. Delete removes the selected comments with no template edit, and with nodes it is one undo step. Auto layout leaves comments where they are. There is no copy and paste yet. The recent list is in `QSettings` (`bmaya`, `RigTemplateEditor`).

## Tests

`tests/core/test_maya_rigtemplate_*.py` run in mayapy offscreen and need the RigModules plugin: `tests/core/rigmodules_plugin.py` loads it from `RIGMODULES_PLUGIN` (a path to `RigModules.mll`, [`setup.md`](setup.md)) or by name from `MAYA_PLUG_IN_PATH`, and skips the file when it cannot. Set `RIG_TEMPLATE_REFERENCE` to a large template (a `template.json`) to also check it for unknown arguments and for `validateRigTemplate` errors. The look is checked by hand in a GUI Maya at 100% and 200%.
