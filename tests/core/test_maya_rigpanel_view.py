"""The active rig panel's view, offscreen in mayapy, over a fake session (RigModules D50). The session is tested
against real rigs in tests/asset/test_maya_rigpanel.py, so no plugin is needed here: this checks the wiring.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    import maya.standalone
except ImportError:
    maya = None


def setUpModule():
    if maya is None:
        raise unittest.SkipTest("needs mayapy")
    from PySide6 import QtWidgets
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    import maya.cmds as cmds
    if not hasattr(cmds, "about"):
        maya.standalone.initialize(name="python")
    try:
        import rigmodules.query  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")


def make_rig(rig_root, namespace, rig_name="main"):
    import rigmodules.query
    return rigmodules.query.RigInfo(rig_root=rig_root, asset_id=f"shooter\\{namespace}", rig_name=rig_name,
                                    skeleton_hash="0123456789abcdef", namespace=namespace, rig_version=1,
                                    plugin_version="0.1", publish_version="")


def picker_controls():
    import rigmodules.query
    return [
        rigmodules.query.RigControl("hero:spine_00_M_CTRL", "hero:spine_00_M_MOD", "Ribbon", "Center", "spine", "hero:spine_00_M_CTRL"),
        rigmodules.query.RigControl("hero:head_00_M_CTRL", "hero:spine_00_M_MOD", "Ribbon", "Center", "head", "hero:head_00_M_CTRL"),
        rigmodules.query.RigControl("hero:wrist_00_L_CTRL", "hero:arm_00_L_MOD", "TwoBoneIk", "Left", "wrist", "hero:wrist_00_R_CTRL"),
        rigmodules.query.RigControl("hero:wrist_00_R_CTRL", "hero:arm_00_R_MOD", "TwoBoneIk", "Right", "wrist", "hero:wrist_00_L_CTRL"),
    ]


PICKER_IDS = ["spine_00_M_MOD.spine_00_M", "spine_00_M_MOD.head_00_M", "spine_00_M_MOD.end", "spine_00_M_MOD.index_0",
              "arm_00_L_MOD.wrist_00_L", "arm_00_L_MOD.end", "arm_00_R_MOD.wrist_00_R"]



class FakeSession:
    """The RigPanelSession surface the view reads and calls. Every command is recorded."""

    def __init__(self, rigs, active=0):
        import bmaya.core.observable
        import bmaya.maya.rigpanel
        self.changed = bmaya.core.observable.Event()
        self.spaces_changed = bmaya.core.observable.Event()
        self.space = None
        self.limb_changed = bmaya.core.observable.Event()
        self.limb = None
        self.watching = []
        self.rigs = rigs
        self.rig = rigs[active] if rigs else None
        import bmaya.maya.publishedload
        self.published = bmaya.maya.publishedload.PublishedLoadModel()   # the real model, with no target
        self.groups = [
            bmaya.maya.rigpanel.ControlGroup("hero:spine", "FkChain", "Center", ("hero:spine1_ctrl_c", "hero:spine2_ctrl_c")),
            bmaya.maya.rigpanel.ControlGroup("hero:arm_l", "FkChain", "Left", ("hero:arm_ctrl_l",)),
        ] if self.rig else []
        self.calls = []
        self.error = None
        self.skipped = []                          # what add_drivers says the mirror step skipped
        self.selected = []                         # the rig controls selected in the viewport
        self.mirror_control = "hero:wrist_00_R_CTRL"

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)

    def watch_selection(self, watch): self.watching.append(watch)
    def set_space(self, label, key=False): self._record("set_space", label, key)
    def set_weights(self, weights, key=False): self._record("set_weights", tuple(weights), key)
    def add_driver(self, driver, label=None): self._record("add_driver", driver)
    def remove_driver(self): self._record("remove_driver")
    def candidates(self):
        import rigmodules.query
        return [rigmodules.query.ConstraintCandidate("spine_00_M_MOD.end"), rigmodules.query.ConstraintCandidate("spine_00_M_MOD.head_00_M")]
    def driver_catalog(self, control):
        import bmaya.core.driver_catalog
        import bmaya.maya.rigpanel
        entries = (bmaya.core.driver_catalog.build_entries("hero", PICKER_IDS, picker_controls(), {"hero:wrist_00_L_CTRL": (0.1, 0.2, 1.0)})
                   + bmaya.core.driver_catalog.build_entries("sword", ["blade_00_M_MOD.end"], []))
        return bmaya.maya.rigpanel.DriverCatalog(control, tuple(entries), ("arm_00_R_MOD.wrist_00_R",), self.mirror_control)
    def add_drivers(self, control, driver_ids, mirror=False):
        self._record("add_drivers", control, tuple(driver_ids), mirror)
        return self.skipped
    def selected_controls(self): return self.selected
    def set_ik_fk(self, mode, key=False): self._record("set_ik_fk", mode, key)
    def close(self): self.calls.append(("close",))   # a destroyed panel calls it, even when commands are set to fail
    def refresh(self): self._record("refresh")
    def set_active(self, rig_root): self._record("set_active", rig_root)
    def select_group(self, group, add=False): self._record("select_group", group.module, add)
    def select_all(self): self._record("select_all")
    def select_mirrors(self): self._record("select_mirrors")
    def zero(self): self._record("zero")
    def mirror(self, left_to_right=None): self._record("mirror", left_to_right)
    def flip(self): self._record("flip")
    def key_rig(self): self._record("key_rig")
    def key_modules(self): self._record("key_modules")


class RigPanelView(unittest.TestCase):

    def panel(self, session):
        import bmaya.maya_ui.rigpanel
        panel = bmaya.maya_ui.rigpanel.RigPanel(session)
        self.addCleanup(panel.deleteLater)
        panel.resize(400, 600)
        panel.show()
        return panel

    def labels(self, panel):
        return [button.text() for button in panel.group_buttons]

    def click(self, button, modifiers=None):
        from PySide6 import QtCore, QtTest
        QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton,
                                modifiers or QtCore.Qt.KeyboardModifier.NoModifier)

    def test_the_rig_section_says_working_or_published_and_holds_the_loader(self):
        import bmaya.maya.publishedload as publishedload
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.assertEqual(panel.provenance_label.text(), "Working rig, no look")
        self.assertFalse(panel.loader.load_button.isEnabled(), "no target: the model says why")
        session.published.rig_publishes = [publishedload.PublishChoice("20261108T142012Z_bmorgan", "v1  (bmorgan)", True)]
        session.published.rig_publish = "20261108T142012Z_bmorgan"
        session.published.looks = [publishedload.LookChoice("", "", "No look", True),
                                   publishedload.LookChoice("default", "20261109T090000Z_bmorgan", "default  v1", True)]
        session.published.look_choice = session.published.looks[1]
        session.published.message = ""
        session.published.changed.emit()
        combo = panel.loader.rig_combo
        self.assertEqual([combo.itemData(i) for i in range(combo.count())], ["20261108T142012Z_bmorgan"])
        self.assertEqual(panel.loader.look_combo.currentText(), "default  v1")
        panel.loader.look_combo.setCurrentIndex(0)
        panel.loader._on_look_picked(0)   # what picking from the list does
        self.assertEqual(session.published.look_choice.look, "")
        self.assertTrue(panel.loader.load_button.isEnabled())
        with mock.patch.object(session.published, "load", return_value="hero:rigRoot") as load:
            self.click(panel.loader.load_button)
        load.assert_called_once_with()

    def test_a_failed_load_goes_to_the_status_line_and_never_reaches_qt(self):
        import bmaya.maya.publishedload as publishedload
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        session.published.rig_publishes = [publishedload.PublishChoice("p", "v1", True)]
        session.published.rig_publish = "p"
        session.published.changed.emit()
        with mock.patch.object(session.published, "load", side_effect=RuntimeError("Namespace taken")):
            with self.assertLogs("bmaya", level="ERROR"):
                self.click(panel.loader.load_button)
        self.assertEqual(panel.loader.message_label.text(), "Namespace taken")

    def test_there_are_three_labelled_folding_sections_and_no_control_tree(self):
        from PySide6 import QtWidgets
        panel = self.panel(FakeSession([make_rig("hero:rigRoot", "hero")]))
        self.assertEqual([section.header.text() for section in (panel.rig_section, panel.select_section, panel.pose_section)],
                         ["Rig", "Select", "Pose"])
        self.assertEqual(panel.findChildren(QtWidgets.QTreeView), [])   # Maya's Outliner lists controls
        panel.pose_section.header.click()
        self.assertFalse(panel.buttons["zero"].isVisible())
        self.assertTrue(panel.buttons["select_all"].isVisible())   # the other sections stay open
        panel.pose_section.header.click()
        self.assertTrue(panel.buttons["zero"].isVisible())

    def test_there_is_one_button_per_group_labelled_by_module(self):
        panel = self.panel(FakeSession([make_rig("hero:rigRoot", "hero")]))
        self.assertEqual(self.labels(panel), ["spine", "arm_l"])

    def test_the_buttons_have_icons_where_one_fits(self):
        panel = self.panel(FakeSession([make_rig("hero:rigRoot", "hero")]))
        with_icon = {"select_mirrors", "mirror_left_to_right", "mirror_right_to_left", "flip", "key_rig", "key_modules"}
        for name, button in panel.buttons.items():
            self.assertEqual(not button.icon().isNull(), name in with_icon, name)
        self.assertTrue(all(not button.icon().isNull() for button in panel.group_buttons))

    def test_a_module_name_shared_by_two_groups_gets_its_side(self):
        import bmaya.maya.rigpanel
        import bmaya.maya_ui.rigpanel
        group = bmaya.maya.rigpanel.ControlGroup
        labels = bmaya.maya_ui.rigpanel.group_labels([
            group("hero:face", "FkChain", "Left", ("a",)), group("hero:face", "FkChain", "Right", ("b",)),
            group("hero:spine", "FkChain", "Center", ("c",))])
        self.assertEqual(labels, ["face Left", "face Right", "spine"])

    def test_a_group_button_selects_and_ctrl_or_shift_adds(self):
        from PySide6 import QtCore
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.click(panel.group_buttons[0])
        self.click(panel.group_buttons[1], QtCore.Qt.KeyboardModifier.ControlModifier)
        self.click(panel.group_buttons[1], QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(session.calls, [("select_group", "hero:spine", False), ("select_group", "hero:arm_l", True),
                                         ("select_group", "hero:arm_l", True)])

    def test_each_button_calls_its_session_command(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        for name in ("select_all", "select_mirrors", "zero", "mirror_left_to_right", "mirror_right_to_left", "flip",
                     "key_rig", "key_modules", "refresh"):
            panel.buttons[name].click()
        self.assertEqual(session.calls, [("select_all",), ("select_mirrors",), ("zero",), ("mirror", True),
                                         ("mirror", False), ("flip",), ("key_rig",), ("key_modules",), ("refresh",)])

    def test_a_command_error_is_logged_and_does_not_reach_qt(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        session.error = "Select modules or controls of the active rig."
        panel = self.panel(session)
        with mock.patch("bmaya.core.log.error") as error:
            panel.buttons["key_modules"].click()
        error.assert_called_once_with("Select modules or controls of the active rig.")

    def test_no_rig_shows_the_empty_state_and_only_refresh_works(self):
        panel = self.panel(FakeSession([]))
        self.assertTrue(panel.empty_label.isVisible())
        self.assertEqual([name for name, button in panel.buttons.items() if button.isEnabled()], ["refresh"])
        self.assertEqual(panel.group_buttons, [])

    def test_the_picker_shows_only_with_several_rigs_and_picking_sets_the_active_rig(self):
        one = self.panel(FakeSession([make_rig("hero:rigRoot", "hero")]))
        self.assertFalse(one.rig_combo.isVisible())
        self.assertEqual(one.rig_label.text(), "hero  (main)")

        session = FakeSession([make_rig("hero:rigRoot", "hero"), make_rig("villain:rigRoot", "villain")])
        two = self.panel(session)
        self.assertTrue(two.rig_combo.isVisible())
        self.assertEqual(session.calls, [])   # filling the picker is not the user picking
        two.rig_combo.setCurrentIndex(1)
        self.assertEqual(session.calls, [("set_active", "villain:rigRoot")])

    def space(self, session, current=0, weights=None):
        import bmaya.maya.rigpanel
        if weights is None:
            weights = tuple(1.0 if index == current else 0.0 for index in range(3))
        session.space = bmaya.maya.rigpanel.SpaceState("hero:arm_ctrl_l", "hero:arm_ctrl_l_space", ("World", "Chest", "Head"), current, weights)
        session.spaces_changed.emit()
        self.settle()

    def settle(self):
        """The Space section rebuilds after the signal that asked for it returns (a rebuild inside a slider's own signal crashed Qt)."""
        from PySide6 import QtWidgets
        QtWidgets.QApplication.processEvents()

    def test_the_drivers_show_by_weight_and_a_slider_release_sets_the_weights(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.space(session, current=1)
        self.assertEqual(panel.driver_label.text(), "Current Driver: Chest")
        self.space(session, current=-1, weights=(0.4, 0.6, 0.0))
        self.assertEqual(panel.driver_label.text(), "Current Drivers: World 0.40, Chest 0.60")
        self.assertEqual([slider.value() for slider in panel.weight_sliders], [40, 60, 0])
        self.assertEqual(session.calls, [])   # showing the weights sets nothing
        panel.weight_sliders[2].setValue(50)
        self.assertEqual(session.calls, [("set_weights", (0.4, 0.6, 0.5), False)])

    def owned_space(self, session, current=1, weights=(0.0, 0.0)):
        """A TwoBoneIk pole: its module's own `space` (Parent, Ik) with the user's drivers (Chest, Prop) layered on top."""
        import bmaya.maya.rigpanel
        import rigmodules.query
        layers = (rigmodules.query.SpaceLayer("owned", ("Parent", "Ik"), current=current),
                  rigmodules.query.SpaceLayer("drivers", ("Chest", "Prop"), weights=weights))
        session.space = bmaya.maya.rigpanel.SpaceState("hero:armPole_ctrl_l", "", ("Parent", "Ik"), current, (), "hero:arm_00_L_MOD", layers)
        session.spaces_changed.emit()
        self.settle()

    def test_an_owned_control_shows_its_own_space_as_buttons_and_its_drivers_as_sliders(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.owned_space(session, current=1, weights=(0.0, 0.0))
        self.assertEqual([button.text() for button in panel.space_buttons], ["Parent", "Ik"])
        self.assertEqual([button.isChecked() for button in panel.space_buttons], [False, True])
        self.assertEqual([slider.value() for slider in panel.weight_sliders], [0, 0])
        self.assertEqual(panel.driver_label.text(), "Space: Ik. Your drivers are at 0, so it follows the module's space.")
        self.assertFalse(panel.add_driver_button.isVisible())   # adding a driver to an owned control is a template edit
        self.owned_space(session, current=1, weights=(1.0, 0.0))
        self.assertEqual(panel.driver_label.text(), "Space: Ik. Chest 1.00 overrides it.")
        self.assertEqual([slider.value() for slider in panel.weight_sliders], [100, 0])
        self.owned_space(session, current=0, weights=(0.0, 0.5))
        self.assertEqual(panel.driver_label.text(), "Space: Parent. Prop 0.50 blends with it.")

    def test_an_owned_controls_slider_sets_the_drivers_weights_and_a_button_the_owned_space(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.owned_space(session)
        panel.weight_sliders[1].setValue(25)
        self.assertEqual(session.calls, [("set_weights", (0.0, 0.25), False)])
        self.click(panel.space_buttons[0])
        self.assertEqual(session.calls[-1], ("set_space", "Parent", False))

    def test_an_owned_control_with_no_drivers_shows_only_its_own_space(self):
        import bmaya.maya.rigpanel
        import rigmodules.query
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        session.space = bmaya.maya.rigpanel.SpaceState("hero:armPole_ctrl_l", "", ("Parent", "Ik"), 0, (), "hero:arm_00_L_MOD",
                                                       (rigmodules.query.SpaceLayer("owned", ("Parent", "Ik"), current=0),))
        session.spaces_changed.emit()
        self.settle()
        self.assertEqual([button.text() for button in panel.space_buttons], ["Parent", "Ik"])
        self.assertEqual(panel.weight_sliders, [])
        self.assertFalse(panel.driver_label.isVisible())

    def test_remove_last_needs_two_drivers(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.space(session)
        self.assertTrue(panel.remove_driver_button.isEnabled())
        self.click(panel.remove_driver_button)
        self.assertEqual(session.calls, [("remove_driver",)])

    def test_the_space_section_shows_only_for_a_control_with_a_space_switch(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.assertFalse(panel.space_section.isVisible())
        self.space(session, current=1)
        self.assertTrue(panel.space_section.isVisible())
        self.assertEqual(panel.space_section.header.text(), "Space")
        self.assertEqual([button.text() for button in panel.space_buttons], ["World", "Chest", "Head"])
        self.assertEqual([button.isChecked() for button in panel.space_buttons], [False, True, False])
        self.assertEqual(panel.space_label.text(), "arm_ctrl_l")
        session.space = None
        session.spaces_changed.emit()
        self.settle()
        self.assertFalse(panel.space_section.isVisible())

    def test_a_space_button_switches_and_the_key_box_keys(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.space(session)
        self.click(panel.space_buttons[1])
        panel.space_key.setChecked(True)
        self.click(panel.space_buttons[2])
        self.assertEqual(session.calls, [("set_space", "Chest", False), ("set_space", "Head", True)])

    def test_a_refused_switch_is_logged_and_the_buttons_show_the_current_space(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.space(session, current=0)
        session.error = "refused"
        with mock.patch("bmaya.core.log.error") as error:
            self.click(panel.space_buttons[2])
        error.assert_called_once_with("refused")
        self.settle()
        self.assertEqual([button.isChecked() for button in panel.space_buttons], [True, False, False])

    def test_releasing_a_slider_does_not_delete_it_inside_its_own_signal(self):
        """The release writes the weights and the session emits spaces_changed: the rebuild waits until the release has returned."""
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.space(session, current=-1, weights=(0.4, 0.6, 0.0))
        slider = panel.weight_sliders[0]
        released_in_signal = []
        slider.sliderReleased.connect(lambda: released_in_signal.append(panel.weight_sliders[0] is slider))
        slider.sliderReleased.emit()
        self.assertEqual(released_in_signal, [True])   # still the same slider while the signal was delivered
        self.settle()
        self.assertIsNot(panel.weight_sliders[0], slider)   # rebuilt afterwards

    def test_the_sections_are_in_a_scroll_area(self):
        from PySide6 import QtWidgets
        panel = self.panel(FakeSession([make_rig("hero:rigRoot", "hero")]))
        scroll = panel.findChild(QtWidgets.QScrollArea)
        self.assertIsNotNone(scroll)
        self.assertTrue(scroll.widgetResizable())
        self.assertIs(panel.rig_section.parentWidget(), scroll.widget())

    def limb(self, session, blend=1.0):
        import bmaya.maya.rigpanel
        session.limb = bmaya.maya.rigpanel.LimbState("hero:arm_l", ("hero:upper_ctrl_l", "hero:settings_ctrl_l"),
                                                     "hero:settings_ctrl_l", blend)
        session.limb_changed.emit()

    def test_the_limb_section_shows_only_for_a_selected_limb_and_its_mode(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.assertFalse(panel.limb_section.isVisible())
        self.limb(session, blend=1.0)
        self.assertTrue(panel.limb_section.isVisible())
        self.assertEqual(panel.limb_section.header.text(), "IK/FK")
        self.assertEqual(panel.limb_label.text(), "arm_l: IK")
        self.assertEqual({mode: button.isChecked() for mode, button in panel.limb_buttons.items()}, {"IK": True, "FK": False})
        self.limb(session, blend=0.0)
        self.assertEqual({mode: button.isChecked() for mode, button in panel.limb_buttons.items()}, {"IK": False, "FK": True})
        self.limb(session, blend=0.25)
        self.assertEqual(panel.limb_label.text(), "arm_l: blend 0.25")
        self.assertEqual([button.isChecked() for button in panel.limb_buttons.values()], [False, False])
        session.limb = None
        session.limb_changed.emit()
        self.assertFalse(panel.limb_section.isVisible())

    def test_a_limb_button_switches_and_the_key_box_keys(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.limb(session)
        self.click(panel.limb_buttons["FK"])
        panel.limb_key.setChecked(True)
        self.click(panel.limb_buttons["IK"])
        self.assertEqual(session.calls, [("set_ik_fk", "FK", False), ("set_ik_fk", "IK", True)])

    def test_a_refused_limb_switch_is_logged_and_the_buttons_show_the_current_mode(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        self.limb(session, blend=1.0)
        session.error = "refused"
        with mock.patch("bmaya.core.log.error") as error:
            self.click(panel.limb_buttons["FK"])
        error.assert_called_once_with("refused")
        self.assertEqual([button.isChecked() for button in panel.limb_buttons.values()], [True, False])

    def test_the_panel_watches_the_selection_only_while_it_shows(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        panel.hide()
        panel.show()
        self.assertEqual(session.watching, [True, False, True])

    def test_a_destroyed_panel_closes_its_session(self):
        """A docked panel is destroyed with its workspace control, often with no closeEvent."""
        from PySide6 import QtCore, QtWidgets
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        import bmaya.maya_ui.rigpanel
        panel = bmaya.maya_ui.rigpanel.RigPanel(session)
        panel.show()
        panel.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.assertEqual(session.calls, [("close",)])

    def test_the_panel_reloads_when_the_session_changes(self):
        session = FakeSession([make_rig("hero:rigRoot", "hero")])
        panel = self.panel(session)
        session.rig, session.groups = None, []
        session.changed.emit()
        self.assertEqual(self.labels(panel), [])
        self.assertTrue(panel.empty_label.isVisible())
        self.assertEqual(session.calls, [])


class OwnedSpaceSession(unittest.TestCase):
    """RigPanelSession over a module-owned control, with RigModules' answers faked: refresh_space keeps the `layers` key, and set_weights
    writes the user drivers' weights through the control (a slot override), not through a constraint node."""

    POLE = "hero:armPole_00_L_CTRL"

    def session(self, layers):
        import bmaya.core.observable
        import bmaya.maya.rigpanel
        import rigmodules.query
        session = bmaya.maya.rigpanel.RigPanelSession.__new__(bmaya.maya.rigpanel.RigPanelSession)
        session.spaces_changed = bmaya.core.observable.Event()
        session.space = None
        found = rigmodules.query.ControlSpace("", ("Parent", "Ik"), 1, "hero:arm_00_L_MOD", (), layers)
        patches = [mock.patch("maya.cmds.ls", return_value=[self.POLE]),
                   mock.patch("rigmodules.query.find_control_space", return_value=found),
                   mock.patch("maya.cmds.undoInfo"),
                   mock.patch("rigmodules.pose.key_controls")]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return session

    def layers(self, weights):
        import rigmodules.query
        return (rigmodules.query.SpaceLayer("owned", ("Parent", "Ik"), current=1),
                rigmodules.query.SpaceLayer("drivers", ("Chest", "Prop"), weights=weights))

    def test_refresh_space_keeps_both_layers(self):
        session = self.session(self.layers((0.0, 1.0)))
        session.refresh_space()
        self.assertEqual(session.space.module, "hero:arm_00_L_MOD")
        self.assertEqual([layer.kind for layer in session.space.layers], ["owned", "drivers"])
        self.assertEqual(session.space.user_drivers.labels, ("Chest", "Prop"))
        self.assertEqual(session.space.user_drivers.weights, (0.0, 1.0))
        self.assertFalse(session.space.blendable)

    def test_a_constraint_space_has_no_user_drivers_of_its_own(self):
        import bmaya.maya.rigpanel
        import rigmodules.query
        space = bmaya.maya.rigpanel.SpaceState("c", "c_space", ("World", "Chest"), 0, (1.0, 0.0), "",
                                               (rigmodules.query.SpaceLayer("drivers", ("World", "Chest"), weights=(1.0, 0.0)),))
        self.assertIsNone(space.user_drivers)
        self.assertEqual(space.driver_note, "")

    def test_set_weights_goes_through_the_control_and_leaves_the_owned_space_alone(self):
        session = self.session(self.layers((0.0, 0.0)))
        session.refresh_space()
        with mock.patch("rigmodules.constraint.set_weights") as set_weights:
            session.set_weights([1.0, 0.0])
            set_weights.assert_called_once_with(self.POLE, [1.0, 0.0])
        with mock.patch("rigmodules.constraint.set_weights") as set_weights:
            session.set_weights([0.0, 0.0])   # what the control already has changes nothing
            set_weights.assert_not_called()
        with self.assertRaises(RuntimeError):
            session.set_weights([1.0])

    def test_set_space_on_an_owned_control_switches_its_own_space(self):
        session = self.session(self.layers((0.0, 0.0)))
        session.refresh_space()
        with mock.patch("maya.cmds.setRigControlSpace", create=True) as switch:
            session.set_space("Parent")
            switch.assert_called_once_with(self.POLE, label="Parent")


class PanelOverARealRig(unittest.TestCase):
    """The window on a real session and rig, which the fake-session tests can't show. Needs RIGMODULES_PLUGIN, so
    it skips in the usual core run. The rig builder is the one in tests/asset/test_maya_rigpanel.py."""

    @classmethod
    def setUpClass(cls):
        plugin = os.environ.get("RIGMODULES_PLUGIN", "")
        if not os.path.isfile(plugin):
            raise unittest.SkipTest("set RIGMODULES_PLUGIN to a RigModules.mll")
        import maya.cmds as cmds
        if not cmds.pluginInfo(plugin, query=True, loaded=True):
            cmds.loadPlugin(plugin)
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "asset"))
        import test_maya_rigpanel
        cls.base = test_maya_rigpanel.RigPanelBase

    def setUp(self):
        self.rigs = self.base("setUp")
        self.rigs.setUp()
        self.addCleanup(self.rigs.tearDown)

    def test_the_panel_shows_the_rigs_controls_and_follows_the_active_rig(self):
        import maya.cmds as cmds
        import bmaya.maya.rigpanel
        import bmaya.maya_ui.rigpanel
        self.rigs.build("shooter\\hero")
        villain = self.rigs.build("shooter\\villain")
        session = bmaya.maya.rigpanel.RigPanelSession()
        panel = bmaya.maya_ui.rigpanel.RigPanel(session)
        self.addCleanup(panel.deleteLater)
        panel.show()
        self.assertEqual(len(panel.group_buttons), len(session.groups))
        self.assertTrue(panel.rig_combo.isVisible())

        panel.rig_combo.setCurrentIndex(panel.rig_combo.findData(villain))   # the user picks the second rig
        self.assertEqual(session.rig.rig_root, villain)
        self.assertTrue(all(control.startswith("villain:") for control in session.groups[0].controls))

        panel.group_buttons[0].click()                                         # a click selects in Maya
        self.assertEqual(cmds.ls(selection=True), list(session.groups[0].controls))


class DriverPickerView(unittest.TestCase):
    """The Add Driver picker over a fake session: the trees, the search, and what an add calls."""

    def setUp(self):
        import tempfile
        from PySide6 import QtCore
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.settings = QtCore.QSettings(os.path.join(self.folder.name, "picker.ini"), QtCore.QSettings.Format.IniFormat)
        self.session = FakeSession([make_rig("hero:rigRoot", "hero")])

    def picker(self, **session_attributes):
        import bmaya.maya_ui.driver_picker
        for name, value in session_attributes.items():
            setattr(self.session, name, value)
        picker = bmaya.maya_ui.driver_picker.DriverPicker(self.session, "hero:wrist_00_L_CTRL", settings=self.settings)
        self.addCleanup(picker.deleteLater)
        picker.show()
        return picker

    def settle(self):
        from PySide6 import QtWidgets
        QtWidgets.QApplication.processEvents()

    def search(self, picker, text):
        picker.search.setText(text)
        picker.rebuild()   # the search waits SEARCH_DELAY_MS: a test does not

    def names(self, picker, rig, side):
        tree = picker.trees[(rig, side)]
        return [[top.text(0)] + [top.child(i).text(0) for i in range(top.childCount())] for top in
                (tree.topLevelItem(i) for i in range(tree.topLevelItemCount()))]

    def leaf(self, picker, rig, side, name):
        tree = picker.trees[(rig, side)]
        for index in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(index)
            for child_index in range(top.childCount()):
                if top.child(child_index).text(0).startswith(name):
                    return top.child(child_index)
        raise AssertionError(f"no {name} in {rig} {side}")

    def test_one_section_per_rig_and_a_tree_per_side_with_the_counts(self):
        picker = self.picker()
        self.assertEqual(list(picker.sections), ["hero", "sword"])
        self.assertEqual(picker.sections["hero"].header.text().split(), ["hero", "6", "of", "7"])   # index_0 is hidden
        self.assertEqual(self.names(picker, "hero", "Left"), [["arm_00_L   TwoBoneIk", "wrist_00_L", "end"]])
        self.assertEqual(self.names(picker, "hero", "Center"), [["spine_00_M   Ribbon", "spine_00_M", "head_00_M", "end"]])
        self.assertEqual(self.names(picker, "hero", "Right"), [["arm_00_R   TwoBoneIk", "wrist_00_R"]])
        self.assertTrue(picker.columns[("hero", "Left")].isVisibleTo(picker))
        self.assertFalse(picker.columns[("sword", "Left")].isVisibleTo(picker), "a side with no entries has no column")

    def test_controls_show_their_colour_and_sockets_are_dimmed(self):
        picker = self.picker()
        wrist = self.leaf(picker, "hero", "Left", "wrist_00_L")
        for found, expected in zip(wrist.icon(0).pixmap(12, 12).toImage().pixelColor(6, 6).getRgbF()[:3], (0.1, 0.2, 1.0)):
            self.assertAlmostEqual(found, expected, delta=0.01)   # an 8-bit pixel
        end = self.leaf(picker, "hero", "Left", "end")
        self.assertNotEqual(end.foreground(0).color().name(), wrist.foreground(0).color().name())
        self.assertIn("arm_00_L_MOD.end", end.toolTip(0))

    def test_the_search_filters_every_rig_and_a_rig_with_no_match_folds_then_reopens(self):
        picker = self.picker()
        self.search(picker, "end")
        self.assertEqual([self.names(picker, "sword", "Center")], [[["blade_00_M", "end"]]])
        self.assertTrue(picker.sections["sword"].is_expanded)
        self.search(picker, "wrist")
        self.assertFalse(picker.sections["sword"].is_expanded, "no match in the rig: it folds")
        self.assertEqual(picker.sections["sword"].header.text().split(), ["sword", "0", "of", "1"])
        self.assertEqual(picker.visible_ids, ["arm_00_R_MOD.wrist_00_R", "arm_00_L_MOD.wrist_00_L"], "the columns' order: Right, Center, Left")
        self.search(picker, "")
        self.assertTrue(picker.sections["sword"].is_expanded)

    def test_a_side_button_hides_its_column_and_a_type_filters(self):
        picker = self.picker()
        picker.side_buttons["Left"].setChecked(False)
        picker.rebuild()
        self.assertFalse(picker.columns[("hero", "Left")].isVisibleTo(picker))
        self.assertTrue(picker.columns[("hero", "Right")].isVisibleTo(picker))
        picker.side_buttons["Left"].setChecked(True)
        picker.type_actions["Ribbon"].setChecked(True)
        picker.rebuild()
        self.assertEqual(picker.visible_ids, ["spine_00_M_MOD.spine_00_M", "spine_00_M_MOD.head_00_M", "spine_00_M_MOD.end"])
        self.assertEqual(picker.type_button.text(), "Type (1)")

    def test_the_noise_and_socket_boxes(self):
        picker = self.picker()
        self.assertNotIn("spine_00_M_MOD.index_0", picker.visible_ids)
        picker.noise_box.setChecked(False)
        picker.rebuild()
        self.assertIn("spine_00_M_MOD.index_0", picker.visible_ids)
        picker.sockets_box.setChecked(False)
        picker.rebuild()
        self.assertNotIn("spine_00_M_MOD.end", picker.visible_ids)
        self.assertIn("spine_00_M_MOD.head_00_M", picker.visible_ids, "controls stay")

    def test_modules_start_folded_a_search_opens_them_and_a_fold_is_remembered(self):
        picker = self.picker()
        self.assertFalse(picker.trees[("hero", "Left")].topLevelItem(0).isExpanded())
        picker.trees[("hero", "Left")].topLevelItem(0).setExpanded(True)
        self.search(picker, "")
        self.assertTrue(picker.trees[("hero", "Left")].topLevelItem(0).isExpanded(), "the open module stays open")
        self.assertFalse(picker.trees[("hero", "Right")].topLevelItem(0).isExpanded())
        self.search(picker, "wrist")
        self.assertTrue(picker.trees[("hero", "Right")].topLevelItem(0).isExpanded(), "searching opens the matches")
        self.search(picker, "")
        self.assertFalse(picker.trees[("hero", "Right")].topLevelItem(0).isExpanded(), "and clearing puts them back")

    def test_a_tree_is_as_tall_as_its_visible_rows(self):
        picker = self.picker()
        tree = picker.trees[("hero", "Center")]
        folded = tree.height()
        tree.topLevelItem(0).setExpanded(True)
        self.assertGreater(tree.height(), folded)

    def test_the_add_button_adds_the_selected_entries_from_every_tree_and_marks_them(self):
        picker = self.picker()
        self.assertFalse(picker.add_button.isEnabled())
        picker.search.setText("")
        self.search(picker, "wrist")
        self.leaf(picker, "hero", "Left", "wrist_00_L").setSelected(True)
        self.leaf(picker, "hero", "Right", "wrist_00_R").setSelected(True)
        self.assertEqual(picker.add_button.text(), "Add 2")
        picker.add_button.click()
        self.settle()
        self.assertEqual(self.session.calls, [("add_drivers", "hero:wrist_00_L_CTRL", ("arm_00_R_MOD.wrist_00_R", "arm_00_L_MOD.wrist_00_L"), False)])
        self.assertTrue(self.leaf(picker, "hero", "Left", "wrist_00_L").text(0).endswith("✓"), "a driver shows a tick")
        from PySide6 import QtCore
        self.assertFalse(self.leaf(picker, "hero", "Left", "wrist_00_L").flags() & QtCore.Qt.ItemFlag.ItemIsSelectable)
        self.assertEqual(picker.visible_ids, [], "and cannot be picked again")
        self.assertIn("Added 2 drivers", picker.status_label.text())

    def test_activating_a_row_adds_it_and_activating_a_module_row_toggles_it(self):
        picker = self.picker()
        module = picker.trees[("hero", "Center")].topLevelItem(0)
        picker._on_item_activated(module)
        self.assertTrue(module.isExpanded())
        self.assertEqual(self.session.calls, [])
        picker._on_item_activated(self.leaf(picker, "hero", "Center", "head_00_M"))
        self.assertEqual(self.session.calls, [("add_drivers", "hero:wrist_00_L_CTRL", ("spine_00_M_MOD.head_00_M",), False)])

    def test_enter_in_the_search_adds_the_one_entry_left_and_nothing_when_there_are_several(self):
        picker = self.picker()
        self.search(picker, "head")
        picker.search.returnPressed.emit()
        self.assertEqual(self.session.calls, [("add_drivers", "hero:wrist_00_L_CTRL", ("spine_00_M_MOD.head_00_M",), False)])
        self.session.calls.clear()
        self.search(picker, "wrist")
        picker.search.returnPressed.emit()
        self.assertEqual(self.session.calls, [])

    def test_suggestions_lead_with_the_mirrors_drivers_and_a_click_adds_one(self):
        picker = self.picker()
        self.assertEqual([button.text() for button in picker.suggested_buttons], ["wrist_00_R", "head_00_M"])
        picker.suggested_buttons[0].click()
        self.assertEqual(self.session.calls, [("add_drivers", "hero:wrist_00_L_CTRL", ("arm_00_R_MOD.wrist_00_R",), False)])
        self.settle()
        self.assertEqual([button.text() for button in picker.suggested_buttons], ["head_00_M"], "a driver is no longer suggested")

    def test_add_from_selection_takes_the_selected_candidates(self):
        picker = self.picker(selected=["hero:head_00_M_CTRL", "hero:not_a_candidate_CTRL"])
        picker.selection_button.click()
        self.assertEqual(self.session.calls, [("add_drivers", "hero:wrist_00_L_CTRL", ("spine_00_M_MOD.head_00_M",), False)])
        self.session.calls.clear()
        self.session.selected = ["hero:not_a_candidate_CTRL"]
        picker.selection_button.click()
        self.assertEqual(self.session.calls, [])
        self.assertIn("None of the selected", picker.status_label.text())

    def test_the_mirror_box_passes_mirror_and_reports_what_was_skipped(self):
        picker = self.picker(skipped=["arm_00_L_MOD.end has no mirror."])
        self.assertTrue(picker.mirror_box.isEnabled())
        picker.mirror_box.setChecked(True)
        picker.add_ids(["arm_00_L_MOD.end"])
        self.assertEqual(self.session.calls[0][3], True)
        self.assertIn("has no mirror", picker.status_label.text())

    def test_the_mirror_box_is_disabled_for_a_control_with_no_mirror(self):
        picker = self.picker(mirror_control="")
        self.assertFalse(picker.mirror_box.isEnabled())
        picker.mirror_box.setChecked(True)
        picker.add_ids(["spine_00_M_MOD.end"])
        self.assertEqual(self.session.calls[0][3], False)

    def test_a_refused_add_shows_the_error_and_marks_nothing(self):
        picker = self.picker(error="the driver would make a loop")
        picker.add_ids(["spine_00_M_MOD.end"])
        self.settle()
        self.assertIn("would make a loop", picker.status_label.text())
        self.assertEqual(picker.visible_ids.count("spine_00_M_MOD.end"), 1)
        self.assertFalse(self.leaf(picker, "hero", "Center", "end").text(0).endswith("✓"))

    def test_escape_clears_the_search_and_then_closes_and_the_state_is_kept(self):
        from PySide6 import QtCore, QtTest
        picker = self.picker()
        picker.side_buttons["Right"].setChecked(False)
        picker.add_ids(["spine_00_M_MOD.end"])
        self.search(picker, "arm")
        QtTest.QTest.keyClick(picker.search, QtCore.Qt.Key.Key_Escape)
        self.assertEqual(picker.search.text(), "")
        self.assertTrue(picker.isVisible())
        picker.close()
        self.assertEqual(self.settings.value("recents"), ["spine_00_M_MOD.end"])
        reopened = self.picker()
        self.assertFalse(reopened.side_buttons["Right"].isChecked(), "a hidden side stays hidden")
        self.assertEqual(reopened.recents, ["spine_00_M_MOD.end"])

    def test_a_control_with_no_candidates_says_so(self):
        import bmaya.core.driver_catalog
        import bmaya.maya.rigpanel
        self.session.driver_catalog = lambda control: bmaya.maya.rigpanel.DriverCatalog(control, (), (), "")
        picker = self.picker()
        self.assertTrue(picker.empty_label.isVisibleTo(picker))

    def test_the_panels_add_driver_button_opens_one_picker_for_the_selected_control(self):
        import bmaya.maya_ui.rigpanel
        panel = bmaya.maya_ui.rigpanel.RigPanel(self.session)
        self.addCleanup(panel.deleteLater)
        panel.show()
        self.assertIsNone(panel.open_driver_picker(self.settings), "no control is selected")
        import bmaya.maya.rigpanel
        self.session.space = bmaya.maya.rigpanel.SpaceState("hero:arm_ctrl_l", "hero:arm_ctrl_l_space", ("World", "Chest"), 0, (1.0, 0.0))
        self.session.spaces_changed.emit()
        self.settle()
        picker = panel.open_driver_picker(self.settings)
        self.assertEqual(picker.control, "hero:arm_ctrl_l")
        self.assertIs(panel.open_driver_picker(self.settings), picker, "a second click raises the same dialog")
        picker.close()


if __name__ == "__main__":
    unittest.main()
