# Usage tracking

mayadev records which editor actions and menu items people use, how long each took and what failed, in a local SQLite file. It is for deciding what to build next. Why it is built this way: RigModules D101.

## What is recorded

One row per action a person starts: a button, a menu item, a shortcut. Never a helper inside one, and never a slider tick or a keystroke in a search box.

| Column | Meaning |
|---|---|
| `ts` | When the action started (seconds since the epoch) |
| `session`, `seq` | One id per Maya session, and the action's order in it (1 is the first) |
| `editor`, `action` | `asset_editor` and `asset_editor.save.rig`. The id is a string written in the code, never a function name |
| `kind` | `click`, `menu` (a menu item or shortcut, and every Tool Registry item) or `hotkey` (a key in the template graph) |
| `duration_ms` | How long the handler ran. A handler that asks a question includes the answer time |
| `ok`, `error_type`, `error_message` | A failure's exception type and first line, with paths replaced by `<path>` |

Asset names, paths and arguments are never stored. The file stays on the machine: `%LOCALAPPDATA%\bmaya\usage\usage.sqlite`, or `BMAYA_USAGE_DIR`. Recording is on by default in a GUI Maya. `BMAYA_USAGE_TRACKING=0` (also `false`, `no`, `off`) turns it off, and unset or any other value leaves it on. The test runners set it to 0, and a `cmd` window that ran one keeps that value for any Maya started from it: set `BMAYA_USAGE_TRACKING=1` in `Maya.env` to record there anyway.

Nothing is recorded until the GUI startup (`bmaya.maya_ui.startup.register()`) calls `bmaya.core.usage.enable()`. mayapy, batch jobs and the tests never write the file.

## Where it is hooked

| Surface | Hook | Ids |
|---|---|---|
| Every Tool Registry menu item and shortcut | `tool_registry.run_tool` | `tool.<tool id>` |
| Asset Editor | `AssetEditor.run(command, action)` | `asset_editor.*` |
| Library Browser | `LibraryBrowser.run(command, action)` | `library.*` |
| Active Rig panel | `RigPanel.run(command, action)` | `rig_panel.*` |
| Skin Brush Settings | `run("skin_brush.…")` for discrete choices | `skin_brush.*` |
| Rig Template Editor | `menuactions.add_action(usage_id=)` and the graph signals | `rig_template_editor.*` |

A run with no id is not recorded. Skin brush strokes are not hooked yet.

### Log warnings and errors

While recording, every WARNING and ERROR written through the bmaya logger (`bmaya.core.log`) is also kept, as a row of the kind `log` with the id `log.<file that logged it>` (`log.asseteditor`), the level in `error_type` and the first line of the message in `error_message`, with paths replaced by `<path>`. It has `seq` 0, so it takes no place in a session's order, and the action queries skip it. A message already kept 5 times in a session is not kept again, so a count is a floor. Warnings that Maya or another plug-in prints to the Script Editor without going through the bmaya logger are not seen.

## Adding or changing an action

- A new button or menu item passes its id: `self.run(command, "asset_editor.build_rig")`. Use a fixed vocabulary in the last part (`f"asset_editor.save.{key}"`), never user text.
- **Renaming or merging an id:** add `"old.id": "new.id"` to `py/scripts/bmaya/core/usage_aliases.json`. Queries follow it; the stored rows are not touched. `tests/core/test_core_usage.py` fails if an alias key is still in the code or its target is not.
- A new top-level editor starts with a `run()` wrapper that calls `bmaya.core.usage.call(action, command)`.

## Reading the data

```powershell
python -m bmaya.core.usage_report 30 asset_editor
```

The arguments are the number of days and an optional editor. It prints the most used actions with their error counts and median and 90th percentile times, the first action of each session, the time from session start to the first action, the failing actions, and ids that are in the data but in no code and no alias (a rename that needs an alias line).

From Python, `bmaya.core.usage_report` has `top_actions`, `first_actions(position)`, `error_rates`, `session_delays`, `orphans`, and what the viewer shows: `overview`, `editor_shares`, `daily_counts`, `action_detail`, `sessions`, `log_issues` and `pain_points`, each over `bmaya.core.usage.connect()`. The file opens in any SQLite tool.

## The Data Metrics Viewer

RigModules menu, debug, Data Metrics Viewer (`rigmodules.debug.data_metrics_viewer`), or outside Maya `python -m bmaya.maya_ui.usageviewer [usage.sqlite]` (needs PySide6). Code: `bmaya.maya_ui.usageviewer` (the window) and `usagecharts` (the painted charts); neither imports Maya. The file is opened read-only and is never created by the viewer.

The search bar filters the sidebar, which lists every tool in the range with its count, a bar, and a tag for an id with no code (`no code`) or one that aliases fold into (`merged 2`). The editor chips narrow it, and the range buttons (7d, 30d, All) and Refresh re-read the file. Picking a tool opens its tab.

| Tab | Shows |
|---|---|
| Overview | Sessions, actions, error rate and median session length; uses per day; each editor's share of the actions; what sessions start with |
| Pain points | Ranked by minutes a week. **Slow**: median at least 3 s. **Repeated**: the same action 5 or more times in a session, in 2 or more sessions. **Retried**: run again right after failing, at least 3 times. **Sequences**: 2 to 4 actions in a row that recur at least 6 times in 3 sessions (a loop is one sequence, not each of its rotations). The log warnings and errors people hit are listed under the cards |
| Tool detail | One tool: uses, errors, median and total time, how often it is a session's first action, uses per day, what runs just before and after it, and its errors |
| Sessions | A lane for each of the latest sessions, a dot for each action by editor, the first action large, a failure as a hollow red dot |

The time of a single action is how long its handler ran, so a prompt inside it counts. The time of a sequence also counts the pauses between its steps, each cut at 2 minutes. With less than a day of data the rate counts as one day. The ids do not carry arguments, so "the same action" can be different files. The thresholds are constants at the top of `usage_report.py`.

## Known gaps

- Crashes are not tracked: a crash skips the exit flush, so the last few buffered events are lost, and a session has no end marker.
- A shortcut and a mouse click on the same menu action are both `menu`.
- Two signals for one pick (the Rig Template Editor's asset combo) may count it twice.
- Editors not listed above (Pose Solvers, Tool Registry Editor, Menu Layout Editor, Load Published Rig) are not hooked. Opening any of them from a menu is counted through `run_tool`.
