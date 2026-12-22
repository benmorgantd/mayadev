"""The active rig panel docked in a GUI Maya (RigModules D50): the checks mayapy can't make. Run by run.py through
mayalaunch.run_gui, which sets the GUICHECK_ variables (support.guicheck). Writes ok / FAIL
lines to the log."""
import os

from support import rigs
from support.guicheck import check, log, pump, start, template_path

B = chr(92)

log("start")

import maya.cmds as cmds


def build(name):
    rigs.build_spine_arm_rig(cmds, "shooter" + B + name, template_path("template"))


def build_limb(name):
    cmds.namespace(add="skel_" + name)
    for usage, position, export in (("upperArm", (0, 0, 0), True), ("lowerArm", (1.8, 2.4, 0), True),
                                    ("hand", (5, 0, 0), True)):
        cmds.select(clear=True)
        joint = cmds.joint(name=":skel_%s:%s_00_M_JNT" % (name, usage), position=position)
        cmds.rigJointMarkup(joint, usage=usage, side="Left", export=export, skin=export)
    joints = cmds.ls("skel_%s:*" % name, type="joint")
    cmds.createRigFromTemplate(*joints, template=template_path("limb_template"), asset="shooter" + B + name, namespace=name)
    cmds.select(clear=True)


STATE = {}


def steps():
    cmds.loadPlugin(os.environ["GUICHECK_PLUGIN"])
    build("hero")
    build("villain")
    import bmaya.maya.activerig
    import bmaya.maya_ui.rigpanel
    tracker = bmaya.maya.activerig.ActiveRigTracker()
    import bmaya.maya_ui.host
    name = bmaya.maya_ui.host.dock_control_name(bmaya.maya_ui.rigpanel.OBJECT_NAME)

    def listeners():
        return len(bmaya.maya.activerig.ActiveRigTracker.changed.listeners())

    base = listeners()
    log("tracker listeners before: %d" % base)

    pump(6000)   # a user opens the panel long after startup has finished laying out the windows
    panel = bmaya.maya_ui.rigpanel.show_window()
    STATE.update(name=name, base=base, listeners=listeners, panel=panel)


def steps_rest():
    import bmaya.maya.activerig
    import bmaya.maya_ui.host
    import bmaya.maya_ui.rigpanel
    name, base, listeners, panel = (STATE[key] for key in ("name", "base", "listeners", "panel"))
    pump(1500)   # the recheck in host._restore fires inside this
    check(cmds.workspaceControl(name, query=True, exists=True), "workspaceControl exists after show_window")
    check(panel.isVisible(), "panel is visible in its workspace control")
    panel.pose_section.header.click()
    check(not panel.buttons["zero"].isVisible(), "pressing the Pose title folds it")
    panel.pose_section.header.click()
    check(panel.buttons["zero"].isVisible(), "pressing it again opens it")
    check(listeners() == base + 1, "one session listens (%d)" % listeners())
    check(len(panel.group_buttons) > 0, "Select section has %d group buttons" % len(panel.group_buttons))

    panel.group_buttons[0].click()
    check(len(cmds.ls(selection=True)) > 0, "click selected %d nodes" % len(cmds.ls(selection=True)))
    panel.buttons["zero"].click()
    panel.buttons["key_rig"].click()
    check(cmds.keyframe(cmds.ls(selection=True)[0], query=True, keyframeCount=True) > 0, "Key keyed the rig")

    villain_ctrl = "villain:spine1_00_M_CTRL"
    cmds.select(villain_ctrl, replace=True)
    pump(200)
    check(panel.session.rig.namespace == "villain", "selecting another rig switched the panel to %s" % panel.session.rig.namespace)

    # The space section follows the selection and switches the space.
    root = cmds.ls("villain:*", type="rigRootModule")[0]
    arm = cmds.getRigControls(root, side="Left")[0]
    cmds.createRigConstraint(arm, driver=["layout_00_M_MOD.end", "spine_00_M_MOD.end"], label=["World", "Chest"])
    check(not panel.space_section.isVisible(), "no Space section while no control is selected")
    cmds.select(arm, replace=True)
    pump(300)
    check(panel.space_section.isVisible() and [b.text() for b in panel.space_buttons] == ["World", "Chest"],
          "selecting a control with a space switch shows its spaces")
    panel.space_buttons[1].click()
    pump(300)
    # A constraint space is a weight per driver (RigModules D90): space_<label> channels, no enum.
    check(cmds.getAttr(arm + ".space_Chest") == 1 and cmds.getAttr(arm + ".space_World") == 0 and panel.space_buttons[1].isChecked(),
          "pressing Chest switches the space")
    cmds.currentTime(20)
    panel.space_key.setChecked(True)
    panel.space_buttons[0].click()
    pump(300)
    check(cmds.keyframe(arm + ".space_World", query=True, timeChange=True) == [19.0, 20.0], "Key checked: keys frames 19 and 20")
    cmds.select(villain_ctrl, replace=True)
    pump(300)
    check(not panel.space_section.isVisible(), "selecting a control with no space switch hides the section")

    # The IK/FK section follows a limb's selection and switches it, with Key.
    build_limb("pilot")
    pilot = cmds.ls("pilot:*", type="rigRootModule")[0]
    handle = cmds.getRigControls(pilot, usage="armIK")[0]
    settings = cmds.getRigControls(pilot, usage="armSettings")[0]
    cmds.select(handle, replace=True)
    pump(400)
    check(panel.session.rig.namespace == "pilot", "selecting the limb switched the panel to its rig")
    check(panel.limb_section.isVisible() and panel.limb_buttons["IK"].isChecked(), "selecting a limb control shows IK/FK in IK")
    panel.limb_buttons["FK"].click()
    pump(300)
    check(cmds.getAttr(settings + ".ikFkBlend") == 0 and panel.limb_buttons["FK"].isChecked(), "pressing FK switches the limb")
    cmds.currentTime(30)
    panel.limb_key.setChecked(True)
    panel.limb_buttons["IK"].click()
    pump(300)
    check(cmds.keyframe(settings + ".ikFkBlend", query=True, timeChange=True) == [29.0, 30.0], "Key checked: keys frames 29 and 30")
    cmds.select(cmds.getRigControls(pilot, moduleType="TwoBoneIk"), replace=True)
    pump(300)
    check(panel.limb_section.isVisible(), "the limb's group selected shows IK/FK")
    cmds.select(villain_ctrl, replace=True)
    pump(300)
    check(not panel.limb_section.isVisible(), "selecting a control of another rig hides IK/FK")

    # Reopen several times: the path that crashes with dockable widgets.
    for index in range(3):
        panel = bmaya.maya_ui.rigpanel.show_window()
        pump(1200)
        check(cmds.workspaceControl(name, query=True, exists=True) and panel.isVisible(), "reopen %d shows the panel" % (index + 1))
    check(listeners() == base + 1, "after reopening, one session listens (%d)" % listeners())

    # Close the dock, then change the active rig: a destroyed panel must not be called.
    cmds.workspaceControl(name, edit=True, close=True)
    pump(800)
    cmds.deleteUI(name, control=True)
    pump(800)
    check(not cmds.workspaceControl(name, query=True, exists=True), "workspaceControl is gone after deleteUI")
    check(listeners() == base, "closed panel's session stopped listening (%d)" % listeners())
    cmds.select("hero:spine1_00_M_CTRL", replace=True)
    pump(200)
    cmds.select(villain_ctrl, replace=True)
    pump(200)
    log("changing the active rig after close raised nothing")

    panel = bmaya.maya_ui.rigpanel.show_window()
    pump(1200)
    check(cmds.workspaceControl(name, query=True, exists=True) and panel.isVisible(), "panel shows again after a close")
    log("tracker listeners after: %d" % listeners())


start(steps, steps_rest)
