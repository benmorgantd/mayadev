---
paths:
  - "py/scripts/bmaya/maya_ui/**"
---

# UI rules for `bmaya.maya_ui`

- **Tools menu, not a pile of buttons.** A window keeps on its surface only what is used every few minutes (the toolbar and the row buttons of the main job). What is important but not always needed (file Save and Load, prints, create from a file, copy and mirror, settings) goes in a **Tools** menu on the window's menu bar. Every editor with a menu bar also has a **Help** menu. Before adding a third button to a row, ask whether it belongs in Tools.
- **Search `widgets.py` and `qtbase.py` before writing a widget, layout or dialog** (for example `FlowBox`, `NoticeBar`).
- **One helper for menus:** `bmaya.maya_ui.menuactions` (`add_menu`, `add_submenu`, `add_action`), and `bmaya.maya_ui.helpmenu` for the Help menu (`add_help_menu` with `mayadev_doc` and `rigmodules_doc` links that open the `.md` file in the default app). Never `addMenu(text)` or `addAction(text)`: in a GUI Maya they return objects that are found deleted. Build the `QMenu` and `QAction` with a parent, then add them.
- **One searchable combo:** `bmaya.maya_ui.filtercombo.FilterCombo` for any list a person must pick from that can pass about ten items. Do not hand-roll a combo with a completer.
- **A long note is an icon, not a label.** Text that can run to many lines (what a picker left out and why, a list of problems) never goes in a wrapped label that can take over a window. Use `bmaya.maya_ui.widgets.NoticeBar`: a one-line summary and an info or warning icon that opens the full text in a dialog.
- **A docked window deletes itself at Maya exit.** A window docked in Maya calls `host.delete_at_maya_exit(self, before)`, with `before` stopping its timers and hiding what it shows. Without it Maya crashes at exit (`docs/framework.md`, Host).
- **A table cell that has more to say gets the info icon.** Set `FileRow.more` and the Status cell shows the icon, which opens the text in a dialog. Do not widen the row or wrap the cell.
- **Theme only:** colours, fonts and icons come from `bmaya.maya_ui.theme` (dark, flat). No ad-hoc colours or stylesheets in a window.
- **`widget.style()`** fails in a GUI Maya: set a property and call `theme` helpers instead of polishing by hand where you can.
