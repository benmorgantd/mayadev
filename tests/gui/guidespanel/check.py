"""The Guides tab docked in a GUI Maya: what mayapy can't check. Run by run.py through mayalaunch.run_gui, which sets GP_LOG,
GP_WORK, GP_SHOTS and GP_PLUGIN. Writes ok / FAIL lines to the log and screenshots of the window to GP_SHOTS.

Checks: the tab's menus and their actions are alive (a menu made with addMenu(text) or addAction(text) is found deleted in a
GUI Maya), no Presets section, the properties follow a selection made in the viewport and by the tree rows, Mixed over chains that
differ, a Start index drag over two ribbon halves (rename, selection, clash warning), a multi-selection switched to curve through the real setRigGuidePlacement with no dialog and the error on the status line, one Maya undo putting them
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
             (tab.tools_menu, tab.make_menu)]
    check([title for title, _ in menus] == ["Tools", "Make"] and tab.presets_button.text() == "Presets",
          "the menu bar holds Tools and Make, and a Presets button: %s" % menus)
    alive = True
    try:
        for action in (tab.add_action, tab.duplicate_action, tab.make_skeleton_action, tab.load_preset_button, tab.remove_unguided_action):
            action.text()
    except RuntimeError:
        alive = False
    check(alive, "the menu actions are alive (not deleted by the GUI Maya)")
    check(not hasattr(tab, "presets_section"), "there is no Presets section: the presets are in the popup")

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
    ticker(window, tab, joint_count)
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

    # Two pins chains to curve through the real command: no dialog, the status line gives the error.
    cmds.select(["tail_00_M_GDE", "hair_00_M_GDE"], replace=True)
    pump(500)
    combo = tab.properties_form.editors["placement"]
    combo.setCurrentIndex(combo.findText("curve"))
    combo.activated.emit(combo.currentIndex())
    pump(500)
    status = window.status_label.text()
    check("Changed 2 guide(s). Average joint error:" in status, "the status line gives the average error: %s" % status)
    now = placements()
    check(now["tail_00_M_GDE"] == "curve" and now["hair_00_M_GDE"] == "curve", "both chains are curves: %s" % now)
    check(tab.properties_form.values()["placement"] == "curve" and tab.properties_form.editors["fit"].isVisibleTo(tab.properties_form),
          "the panel then shows the curve fit")
    shot(window, "3_curve")
    cmds.undo()
    pump(300)
    now = placements()
    check(now["tail_00_M_GDE"] == "pins" and now["hair_00_M_GDE"] == "pins", "one Maya undo puts both chains back: %s" % now)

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

    # A drag on the Shape pins of a curve chain applies each step directly, and one undo takes the drag back.
    cmds.select("arm_00_M_GDE", replace=True)
    pump(500)

    def shape_pins():
        return next(guide["shapeCount"] for guide in window.session.guides.guides if guide["name"] == "arm_00_M_GDE")

    before = shape_pins()
    pinsbox = tab.properties_form.editors["shapeCount"]
    pinsbox.scrub_started.emit()
    pinsbox.nudged.emit(1.0)
    pinsbox.nudged.emit(1.0)    # the chain has 5 joints, so 5 shape pins is refused by the command and the status line says so
    pinsbox.scrub_finished.emit()
    pump(400)
    check(shape_pins() == before + 1, "a drag on Shape pins applied a step and the next one, over the limit, was refused: %d to %d" % (before, shape_pins()))
    check(window.status_label.text() != "", "the refusal is on the status line: %s" % window.status_label.text())
    cmds.undo()
    window.session.guides.refresh()
    check(shape_pins() == before, "one Maya undo takes the whole Shape pins drag back: %d" % shape_pins())
    ribbon_halves(window, tab)
    popups(window, tab)


def ribbon_halves(window, tab):
    """Two halves of one ribbon: a Start index edit renames the guide, keeps the pin selected, warns of a joint clash on the status
    line, in the panel and in the tree, and never renumbers anything itself."""
    if not hasattr(cmds, "setRigGuideStartIndex"):
        log("skipped the Start index steps: this RigModules.mll has no setRigGuideStartIndex")
        return
    cmds.file(new=True, force=True)
    cmds.createRigGuide(kind="chain", name="armRibbon", side="Center", jointCount=3)
    cmds.createRigGuide(kind="chain", name="armRibbon", side="Center", jointCount=3, startIndex=3)
    window.session.guides.refresh()
    cmds.select("armRibbon_03_M_GDE_pin1", replace=True)
    pump(500)
    box = tab.properties_form.editors["startIndex"]
    check(box.isEnabled() and tab.properties_form.values()["startIndex"] == 3, "the Start index shows 3 for one guide")
    check(tab.properties_warnings.isHidden(), "no clash, no warning in the panel")
    box.scrub_started.emit()
    box.nudged.emit(-1.0)
    box.nudged.emit(-1.0)     # 3 -> 2 -> 1: the second step clashes with joints 1 and 2 of the other half
    box.scrub_finished.emit()
    pump(500)
    names = sorted(guide["name"] for guide in window.session.guides.guides)
    check(names == ["armRibbon_00_M_GDE", "armRibbon_01_M_GDE"], "the drag renamed the guide to match: %s" % names)
    check(cmds.ls(selection=True) == ["armRibbon_01_M_GDE_pin1"], "the selected pin follows the rename: %s" % cmds.ls(selection=True))
    status = window.status_label.text()
    check("Warning:" in status and "makes the joint" in status, "the status line warns of the clash: %s" % status)
    check(tab.properties_warnings.isVisibleTo(tab) and "makes the joint" in tab.properties_warnings.text(), "the panel shows the clash")
    shot(window, "8_clash")
    cmds.undo()
    window.session.guides.refresh()
    names = sorted(guide["name"] for guide in window.session.guides.guides)
    check(names == ["armRibbon_00_M_GDE", "armRibbon_03_M_GDE"], "one Maya undo takes the whole drag back: %s" % names)
    cmds.select("armRibbon_00_M_GDE", "armRibbon_03_M_GDE", replace=True)
    pump(500)
    check(not tab.properties_form.editors["startIndex"].isEnabled(), "the Start index is off for several guides")


def ticker(window, tab, joint_count):
    """The up and down arrows of Joints: a click is one step and one undo, and a refused one puts the number back."""
    from PySide6 import QtTest
    box = tab.properties_form.editors["jointCount"]

    def click(up):
        point = QtCore.QPoint(box.width() - 8, 6 if up else box.height() - 6)
        QtTest.QTest.mouseClick(box, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, point)
        pump(300)

    click(True)
    click(True)
    check(joint_count() == 10 and box.value() == 10, "two clicks on the up arrow of Joints add two: %d" % joint_count())
    grab(window, "5_ticker", tab)
    cmds.undo()
    window.session.guides.refresh()
    check(joint_count() == 9, "one Maya undo takes one click back: %d" % joint_count())
    cmds.undo()
    window.session.guides.refresh()
    check(joint_count() == 8, "a second undo takes the other: %d" % joint_count())
    box.lineEdit().selectAll()
    QtTest.QTest.keyClicks(box, "0")   # one joint is a chain the plugin makes; none is refused
    QtTest.QTest.keyClick(box, QtCore.Qt.Key.Key_Return)
    pump(300)
    check(joint_count() == 8 and box.text() == "8", "a refused count puts the old one back: %d, %s" % (joint_count(), box.text()))


def grab(window, name, *widgets):
    """Only the screen area the given widgets cover, so nothing else on the desktop is captured."""
    area = widgets[0].frameGeometry() if widgets[0].isWindow() else widgets[0].rect().translated(widgets[0].mapToGlobal(widgets[0].rect().topLeft()))
    for widget in widgets[1:]:
        rect = widget.frameGeometry() if widget.isWindow() else widget.rect().translated(widget.mapToGlobal(widget.rect().topLeft()))
        area = area.united(rect)
    window.screen().grabWindow(0, area.x(), area.y(), area.width(), area.height()).save(os.path.join(SHOTS, name + ".png"))
    log("saved " + name)


def popups(window, tab):
    """The Tools menu and the Presets popup on screen in the dark theme, the popup under its button and on the screen."""
    import bmaya.core.asset.guidepresets as presets
    popup = tab.presets_popup
    window.session.guides.presets = []
    tab.reload()
    check(popup.list.count() == 0 and not tab.load_preset_button.isEnabled(), "with no presets the popup list is empty and Load is off")
    window.session.guides.presets = [presets.Preset("finger", presets.SHIPPED, "C:/shipped/finger.json"),
                                     presets.Preset("wing", presets.USER, "C:/project/wing.json")]
    tab.reload()
    anchor = tab.menu_bar.mapToGlobal(tab.menu_bar.actionGeometry(tab.tools_menu.menuAction()).bottomLeft())
    tab.tools_menu.popup(anchor)
    pump(400)
    grab(window, "6_tools_menu", tab.tools_menu, tab.menu_bar)
    tab.tools_menu.close()
    pump(200)

    tab.presets_button.click()
    pump(500)
    popup.list.item(1).setSelected(True)
    pump(200)
    button_bottom = tab.presets_button.mapToGlobal(tab.presets_button.rect().bottomLeft()).y()
    screen = tab.presets_button.screen().availableGeometry()
    check(popup.isVisible(), "the Presets button opens the popup")
    check(button_bottom < popup.y() <= button_bottom + 40 and abs(popup.x() - tab.presets_button.mapToGlobal(tab.presets_button.rect().topLeft()).x()) <= 40,
          "the popup sits under its button: popup %s, button bottom %d" % (popup.geometry(), button_bottom))
    check(screen.contains(popup.geometry()), "the popup is on the screen: %s in %s" % (popup.geometry(), screen))
    check([popup.list.item(i).text() for i in range(popup.list.count())] == ["finger  (shipped)", "wing  (user)"], "the popup lists the presets")
    check(tab.rename_preset_button.isEnabled() and tab.remove_preset_button.isEnabled(), "a user preset can be renamed and removed")
    popup.list.clearSelection()
    popup.list.item(0).setSelected(True)
    pump(200)
    check(tab.load_preset_button.isEnabled() and not tab.rename_preset_button.isEnabled() and not tab.remove_preset_button.isEnabled(),
          "a built-in preset can only be loaded")
    popup.list.clearSelection()
    popup.list.item(1).setSelected(True)
    pump(200)
    grab(window, "7_presets_popup", popup, tab.presets_button)
    from PySide6 import QtCore, QtTest
    QtTest.QTest.keyClick(popup, QtCore.Qt.Key.Key_Escape)
    pump(300)
    check(not popup.isVisible(), "Escape closes the popup")


def run():
    try:
        steps()
    except Exception:
        log("EXCEPTION " + traceback.format_exc())
        log("finished")
        cmds.quit(force=True)


maya.utils.executeDeferred(run)
