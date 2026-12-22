"""The Guides tab docked in a GUI Maya: what mayapy can't check. Run by run.py through mayalaunch.run_gui, which sets GP_LOG,
GP_WORK, GP_SHOTS and GP_PLUGIN. Writes ok / FAIL lines to the log and screenshots of the window to GP_SHOTS.

Checks: the tab's menus and their actions are alive (a menu made with addMenu(text) or addAction(text) is found deleted in a
GUI Maya), Presets folded, the properties follow a selection made in the viewport and by the tree rows, Mixed over chains that
differ, a multi-selection switched to curve through the real setRigGuidePlacement after its report, one Maya undo putting them
back, and the tools menu running a command."""
import os
import traceback

LOG = os.environ["GP_LOG"]
SHOTS = os.environ["GP_SHOTS"]
HERO = "shooter" + chr(92) + "main" + chr(92) + "characters" + chr(92) + "hero"


def log(message):
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(str(message) + "\n")


log("start")

import maya.cmds as cmds
import maya.utils
from PySide6 import QtCore, QtWidgets

STATE = {}


def pump(milliseconds=400):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def check(condition, message):
    log(("ok   " if condition else "FAIL ") + message)
    return condition


def shot(window, name):
    window.grab().save(os.path.join(SHOTS, name + ".png"))


def steps():
    cmds.loadPlugin(os.environ["GP_PLUGIN"])
    import bmaya.core.asset
    import bmaya.maya_ui.asseteditor

    bmaya.core.asset.Project.create(os.path.join(os.environ["RIGGING_PROJECT_DIR"], "shooter", "main"))
    bmaya.core.asset.Asset.create(HERO, "Character")
    pump(6000)   # a user opens the window long after startup has finished laying out the windows
    STATE["window"] = bmaya.maya_ui.asseteditor.show_window()
    maya.utils.executeDeferred(rest)


def rest():
    if not STATE.get("idle_passes"):
        STATE["idle_passes"] = 1
        maya.utils.executeDeferred(rest)
        return
    try:
        steps_rest()
    except Exception:
        log("EXCEPTION " + traceback.format_exc())
    finally:
        log("finished")
        cmds.quit(force=True)


def make_chain(name, count, **flags):
    pin = cmds.createRigGuide(kind="chain", name=name, side="Center", jointCount=count, **flags)
    for index in range(1, count):
        if cmds.objExists("%s_pin%d" % (pin, index)):
            cmds.move(0, 0.4 * index * (index % 3), 0, "%s_pin%d" % (pin, index), relative=True)
    return pin


def placements():
    import json
    return {json.loads(g)["name"]: json.loads(g).get("placement") for g in cmds.getRigGuides()}


def steps_rest():
    import bmaya.maya_ui.guidespanel
    window = STATE["window"]
    window.session.set_asset(HERO)
    pump(500)
    window.tabs.setCurrentWidget(window.guides_tab)
    pump(500)
    tab = window.guides_tab
    check(window.isVisible() and tab.isVisible(), "the Guides tab shows in the docked Asset Editor")

    menus = [(menu.title(), [action.text() for action in menu.actions() if action.text()]) for menu in
             (tab.tools_menu, tab.make_menu, tab.presets_menu)]
    check([title for title, _ in menus] == ["Tools", "Make", "Presets"], "the menu bar holds Tools, Make and Presets: %s" % menus)
    alive = True
    try:
        for action in (tab.add_action, tab.duplicate_action, tab.make_skeleton_action, tab.load_preset_action, tab.remove_unguided_action):
            action.text()
    except RuntimeError:
        alive = False
    check(alive, "the menu actions are alive (not deleted by the GUI Maya)")
    check(not tab.presets_section.is_expanded, "Presets is folded")

    make_chain("tail", 8)
    make_chain("hair", 6)
    make_chain("arm", 5, placement="curve", curveFit="cv")
    window.session.guides.refresh()
    pump(300)
    shot(window, "1_guides")

    # A selection made in the viewport fills the properties.
    cmds.select("tail_00_M_GDE_pin3", replace=True)
    pump(500)
    values = tab.properties_form.values()
    check(window.session.guides.selected == ["tail_00_M_GDE"] and values["name"] == "tail_00_M_GDE" and values["jointCount"] == 8
          and values["placement"] == "pins", "a pin picked in the viewport shows its guide's properties: %s" % values)
    check(not tab.properties_form.editors["fit"].isVisibleTo(tab.properties_form), "a pins chain shows no curve fit")
    check(tab.presets_section.height() <= tab.presets_section.header.height() + 6,
          "the folded Presets section is its title bar tall: %d vs %d" % (tab.presets_section.height(), tab.presets_section.header.height()))
    name_box = tab.properties_form.editors["name"]
    check(name_box.width() >= name_box.fontMetrics().horizontalAdvance("tail_00_M_GDE"), "the name box fits the longest guide name")

    def joint_count():
        return next(guide["jointCount"] for guide in window.session.guides.guides if guide["name"] == "tail_00_M_GDE")

    jointbox = tab.properties_form.editors["jointCount"]
    jointbox.scrub_started.emit()
    jointbox.nudged.emit(1.0)
    jointbox.nudged.emit(1.0)
    jointbox.scrub_finished.emit()
    pump(400)
    check(joint_count() == 10, "a drag on Joints nudged the count twice: %d" % joint_count())
    cmds.undo()
    window.session.guides.refresh()
    check(joint_count() == 8, "one Maya undo takes the whole drag back: %d" % joint_count())
    tab.guides_section.set_expanded(False)
    pump(300)
    check(not tab.tree.isVisibleTo(tab), "the Guides list folds")
    shot(window, "1b_list_folded")
    tab.guides_section.set_expanded(True)
    pump(300)

    # Several chains: Mixed where they differ.
    cmds.select(["tail_00_M_GDE", "hair_00_M_GDE", "arm_00_M_GDE"], replace=True)
    pump(500)
    values = tab.properties_form.values()
    states = tab.properties_form.editors
    check(values["placement"] is None and states["placement"].currentText() == "Mixed" and values["jointCount"] is None,
          "chains that differ say Mixed")
    shot(window, "2_mixed")

    # Two pins chains to curve through the real command, after the report.
    cmds.select(["tail_00_M_GDE", "hair_00_M_GDE"], replace=True)
    pump(500)
    shown = []
    original = bmaya.maya_ui.guidespanel.confirm_report
    bmaya.maya_ui.guidespanel.confirm_report = lambda parent, title, text, accept: shown.append(text) or True
    try:
        combo = tab.properties_form.editors["placement"]
        combo.setCurrentIndex(combo.findText("curve"))
        combo.activated.emit(combo.currentIndex())
        pump(500)
    finally:
        bmaya.maya_ui.guidespanel.confirm_report = original
    check(len(shown) == 1 and "Change 2 chain(s)" in shown[0] and "joint errors" in shown[0],
          "the report is shown before the change: %s" % (shown[0].splitlines()[:3] if shown else shown))
    now = placements()
    check(now["tail_00_M_GDE"] == "curve" and now["hair_00_M_GDE"] == "curve", "both chains are curves after Apply: %s" % now)
    check(tab.properties_form.values()["placement"] == "curve" and tab.properties_form.editors["fit"].isVisibleTo(tab.properties_form),
          "the panel then shows the curve fit")
    shot(window, "3_curve")
    cmds.undo()
    pump(300)
    now = placements()
    check(now["tail_00_M_GDE"] == "pins" and now["hair_00_M_GDE"] == "pins", "one Maya undo puts both chains back: %s" % now)

    # Cancel changes nothing. (Undo brought the earlier selection back, so pick the two chains again.)
    cmds.select(["tail_00_M_GDE", "hair_00_M_GDE"], replace=True)
    pump(500)
    bmaya.maya_ui.guidespanel.confirm_report = lambda *args: False
    try:
        combo = tab.properties_form.editors["placement"]
        combo.setCurrentIndex(combo.findText("curve"))
        combo.activated.emit(combo.currentIndex())
        pump(300)
    finally:
        bmaya.maya_ui.guidespanel.confirm_report = original
    check(placements()["tail_00_M_GDE"] == "pins" and tab.properties_form.values()["placement"] == "pins",
          "Cancel changes nothing and the form shows the scene again")

    # Tree rows pick guides, and the tools menu runs a command.
    tab.tree.clearSelection()
    for index in range(tab.tree.topLevelItemCount()):
        if tab.tree.topLevelItem(index).text(0) == "arm_00_M_GDE":
            tab.tree.topLevelItem(index).setSelected(True)
    pump(500)
    check(tab.properties_form.values()["name"] == "arm_00_M_GDE" and tab.properties_form.values()["fit"] == "cv",
          "a tree row shows the curve chain with its fit")
    tab.duplicate_action.trigger()
    pump(500)
    check(len(window.session.guides.guides) == 4, "Tools > Duplicate made a fourth guide")
    shot(window, "4_tools")
    tab.presets_section.set_expanded(True)
    pump(300)
    shot(window, "5_presets_open")


def run():
    try:
        steps()
    except Exception:
        log("EXCEPTION " + traceback.format_exc())
        log("finished")
        cmds.quit(force=True)


maya.utils.executeDeferred(run)
