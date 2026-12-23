"""The Asset Editor docked in a GUI Maya: what mayapy can't check. Run by run.py through mayalaunch.run_gui, which sets
the GUICHECK_ variables (support.guicheck). Writes
ok / FAIL lines to the log and screenshots of the window.

Checks: the docked window, the Files tab's tiles (a tile per owner, wrapped to columns, the selection bar and Details), the
Publishing tab and menu, twenty errors taking no room, Open in Explorer through the tile menu, and Load on the Template tile
opening the Rig Template Editor on the file."""
import os

from support.guicheck import check, log, pump, shot, start, template_path

HERO = "shooter" + chr(92) + "main" + chr(92) + "characters" + chr(92) + "hero"

log("start")

import maya.cmds as cmds

STATE = {}


def steps():
    cmds.loadPlugin(os.environ["GUICHECK_PLUGIN"])
    import bmaya.core.asset
    import bmaya.maya.assettools
    import bmaya.maya_ui.asseteditor

    bmaya.core.asset.Project.create(os.path.join(os.environ["RIGGING_PROJECT_DIR"], "shooter", "main"))
    bmaya.core.asset.Asset.create(HERO, "Character")
    bmaya.maya.assettools.new_rig(HERO, template_path("template"))
    bmaya.maya.assettools.new_rig(HERO, template_path("template"), rig="face")
    pump(6000)   # a user opens the window long after startup has finished laying out the windows
    window = bmaya.maya_ui.asseteditor.show_window()
    STATE["window"] = window


def steps_rest():
    import bmaya.maya_ui.host
    import bmaya.maya_ui.rigtemplateeditor
    window = STATE["window"]
    pump(1500)
    check(window.isVisible(), "the Asset Editor is visible in its workspace control")
    window.session.set_asset(HERO)
    pump(500)
    shot(window, "1_tiles")

    view = window.tiles_view
    rigs = sorted(owner for key, owner in view.tiles if key == "template")
    check(rigs == ["face", "game"], "the Template file type has a tile for each rig: %s" % rigs)
    first = view.tiles[("skeleton", window.session.context.skeleton or "default")]
    check(all(widget.height() >= widget.cell.height() for widget in view.tiles.values()) and not first.visibleRegion().isEmpty(),
          "the tiles have their size and the first one shows (%dx%d)" % (first.width(), first.height()))
    columns, flow = view.flow.columns(), view.flow
    check(columns >= 2, "the tiles wrap to %d columns at the dock's width of %d" % (columns, flow.width()))
    check(view.height() >= first.height() * 2, "the tiles get room: the grid's area is %d px tall" % view.height())
    template_tile = view.tiles[("template", window.session.context.rig)]
    view.select(template_tile.tile)
    pump(300)
    check(window.selection_bar.title.text().startswith("Template:"), "the selection bar names the tile: %s" % window.selection_bar.title.text())
    rig_tile = view.tiles[("rig", window.session.context.rig)]
    view.select(rig_tile.tile)
    pump(300)
    build = window.selection_bar.buttons["build"]
    check(build.isVisible(), "Build Rig shows when the rig scene tile is selected")
    window.details_section.set_expanded(True)
    pump(300)
    check(window.details.isVisible() and window.details.height() > 40, "the Details section opens (%d px)" % window.details.height())
    shot(window, "2_details")
    window.details_section.set_expanded(False)
    check(window.tabs.count() == 6 and window.tabs.tabText(5) == "Publishing", "the other tabs are there, and Publishing is last")
    window.tabs.setCurrentIndex(5)
    pump(300)
    check(window.publish_rig_button.isVisible() and window.publish_look_button.isVisible(), "the Publishing tab has the publish buttons")
    shot(window, "2b_publishing")
    window.tabs.setCurrentIndex(0)
    pump(200)

    # Twenty errors take no layout: the window and the status line keep their size.
    height, status_height = window.height(), window.status_label.height()

    def fail():
        raise RuntimeError("\n".join("module%d: bad socket" % number for number in range(20)))
    window.run(fail, "")
    pump(500)
    check(window.height() == height, "twenty errors leave the window height at %d (%d)" % (height, window.height()))
    check(window.status_label.height() <= status_height + 30, "the status line stays small (%d)" % window.status_label.height())
    check(window.issues.buttons["error"].isVisible() and window.issues.buttons["error"].text() == "20", "the red indicator says 20")
    window.issues.buttons["error"].click()
    pump(400)
    popup = window.issues.popup
    check(popup is not None and popup.isVisible() and popup.height() <= 240, "the popup opens and does not grow")
    popup.grab().save(os.path.join(os.environ["GUICHECK_SHOTS"], "3_error_popup.png"))
    popup.close()
    shot(window, "4_errors")

    # Open in Explorer from a tile menu (the revealer is replaced: no Explorer window is opened).
    shown = []
    window.session.files.revealer = shown.append
    menu = window.tile_menu_for(template_tile.tile)
    next(action for action in menu.actions() if action.text() == "Open in Explorer").trigger()
    check(len(shown) == 1 and shown[0].endswith(".json"), "Open in Explorer hands over the template file: %s" % shown)

    # Load on the Template row opens the Rig Template Editor on the file, not the OS application.
    window.session.files.load("template")
    pump(1000)
    editor = bmaya.maya_ui.host.find(bmaya.maya_ui.rigtemplateeditor.OBJECT_NAME)
    path = window.session.files.row("template").path
    check(editor is not None and os.path.normpath(editor.path) == os.path.normpath(path),
          "Load on the Template row opened the Rig Template Editor on %s" % path)
    if editor is not None:
        shot(editor, "5_template_editor")
        editor.close()


start(steps, steps_rest)
