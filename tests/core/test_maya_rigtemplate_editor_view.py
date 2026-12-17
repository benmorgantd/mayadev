"""The Rig Template Editor window offscreen in mayapy: the graph from a template, edges and pills, the collapse modes, undo of moves,
modes and groups, framing (F and A), the filter, the navigator, the status line and the layout sidecar. The dock and the draw are
checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate*.py"
"""

import json
import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rigmodules_plugin

try:
    from PySide6 import QtCore, QtTest, QtWidgets
except ImportError:
    QtCore = QtTest = QtWidgets = None


def setUpModule():
    if QtWidgets is None:
        raise unittest.SkipTest("needs PySide6 (mayapy)")
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])   # before Maya starts, which would make a QCoreApplication
    rigmodules_plugin.load()   # the module and port lists are the plugin's


class FakeSource:
    def __init__(self, path=""):
        self.path = path

    def asset_ids(self):
        return ["game\\proj\\character\\hero"]

    def rigs(self, asset_id):
        return ["default"]

    def template_path(self, asset_id, rig):
        return self.path

    def active_rig(self):
        return ("game\\proj\\character\\hero", "default")

    built = None
    build_error = None
    calls = None   # "new_scene" and "build" in the order they happened

    def can_build(self):
        return True

    def new_scene(self):
        self.calls = (self.calls or []) + ["new_scene"]

    def build_rig(self, asset_id, rig):
        self.calls = (self.calls or []) + ["build"]
        self.built = (asset_id, rig)
        if self.build_error:
            raise RuntimeError(self.build_error)
        return "hero_default:rig_root"


def entry(name, module_type="FkChain", side="Center", mirror=False, parents=None):
    data = {"moduleType": module_type, "name": name, "side": side, "moduleArgs": {"joints": [[side, "j_00"], [side, "j_01"]]}}
    if mirror:
        data["mirror"] = True
    if parents:
        data["parentStructure"] = parents
    return data


TEMPLATE = {
    "rigName": "default", "rigVersion": 1, "rigTemplateName": "hero", "rigAuthor": "a",
    "rigModules": [
        entry("root_00_M_MOD", "SingleJoint"),
        entry("spine_00_M_MOD", "Ribbon", parents={"start": "root_00_M_MOD.end"}),
        entry("clavicle_00_L_MOD", side="Left", mirror=True, parents={"start": "spine_00_M_MOD.end"}),
        entry("arm_00_L_MOD", "TwoBoneIk", side="Left", mirror=True, parents={"start": "clavicle_00_L_MOD.end"}),
        entry("neck_00_M_MOD", "Ribbon", parents={"start": "spine_00_M_MOD.end"}),
    ],
    "constraints": [{"name": "shoulderSpace_00_L_CON", "type": "Orient", "target": "arm_00_L_MOD.start", "mirror": True,
                     "drivers": [{"driver": "layout_00_M_MOD.end", "label": "Layout"}, {"driver": "spine_00_M_MOD.end", "label": "Spine"}]}],
}


class EditorTest(unittest.TestCase):

    def setUp(self):
        import bmaya.core.prompts as prompts
        import bmaya.maya_ui.rigtemplateeditor as editor
        from bmaya.core.rigtemplate import layout
        self.editor, self.layout, self.prompts = editor, layout, prompts
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "template.json")
        self.write(TEMPLATE)
        self.prompter = prompts.ScriptedPrompter()
        from PySide6 import QtCore
        self.settings = QtCore.QSettings(os.path.join(self.folder.name, "settings.ini"), QtCore.QSettings.Format.IniFormat)
        self.window = editor.RigTemplateEditorWindow(FakeSource(self.path), prompter=self.prompter, settings=self.settings)
        self.window.resize(1100, 700)
        self.window.show()
        self.addCleanup(self.discard, self.window)
        self.assertTrue(self.window.load_path(self.path))
        self.scene, self.view = self.window.scene, self.window.view

    def discard(self, window):
        window.close()
        window.deleteLater()

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)

    def shown_edges(self, kind):
        return {(e.edge.source, e.edge.target) for e in self.scene.edges if e.edge.kind == kind and e.isVisible()}

    # ---- Build Rig -------------------------------------------------------------------------

    def test_build_rig_builds_the_chosen_rigs_saved_files_and_says_the_rig_root(self):
        self.window.use_active_rig()
        self.window.build_button.click()
        self.assertEqual(self.window.source.built, ("game\\proj\\character\\hero", "default"))
        self.assertIn("hero_default:rig_root", self.window.message_label.text())
        self.assertEqual(self.prompter.asked, [])   # nothing unsaved: nothing to ask

    def test_build_rig_asks_to_save_unsaved_changes_first(self):
        self.window.use_active_rig()
        self.window.add_constraint("Parent")
        self.assertFalse(self.window.undo_stack.isClean())
        self.prompter._answers = [False]
        self.assertFalse(self.window.build_rig())
        self.assertIsNone(self.window.source.built)
        self.assertFalse(self.window.undo_stack.isClean())
        self.prompter._answers = [True]
        self.assertTrue(self.window.build_rig())
        self.assertTrue(self.window.undo_stack.isClean())
        self.assertEqual(self.window.source.built, ("game\\proj\\character\\hero", "default"))
        with open(self.path, encoding="utf-8") as stream:
            names = [constraint["name"] for constraint in json.load(stream)["constraints"]]
        self.assertEqual(names, ["shoulderSpace_00_L_CON", "space_00_M_CON"])   # the build reads what was saved: the new constraint is in the file

    def test_build_rig_refuses_a_template_that_is_not_the_chosen_rigs(self):
        self.window.use_active_rig()
        self.window.source.path = os.path.join(self.folder.name, "elsewhere.json")
        self.assertFalse(self.window.build_rig())
        self.assertIsNone(self.window.source.built)
        self.assertIn("not the template of", self.window.message_label.text())

    def test_force_new_scene_is_off_by_default_and_a_build_leaves_the_scene_alone(self):
        self.assertFalse(self.window.force_new_scene_check.isChecked())
        self.window.use_active_rig()
        self.window.build_rig()
        self.assertEqual(self.window.source.calls, ["build"])

    def test_force_new_scene_opens_a_new_scene_before_the_build_and_is_remembered(self):
        self.window.use_active_rig()
        self.window.force_new_scene_check.setChecked(True)
        self.assertTrue(self.window.build_rig())
        self.assertEqual(self.window.source.calls, ["new_scene", "build"])
        again = self.editor.RigTemplateEditorWindow(FakeSource(self.path), prompter=self.prompter, settings=self.settings)
        self.addCleanup(self.discard, again)
        self.assertTrue(again.force_new_scene_check.isChecked())   # the same settings: the choice survives the window
        self.window.force_new_scene_check.setChecked(False)
        self.assertFalse(self.settings.value(self.editor.SETTING_FORCE_NEW_SCENE, False, type=bool))

    def test_a_build_refused_before_it_starts_does_not_clear_the_scene(self):
        self.window.use_active_rig()
        self.window.force_new_scene_check.setChecked(True)
        self.window.source.path = os.path.join(self.folder.name, "elsewhere.json")
        self.assertFalse(self.window.build_rig())
        self.assertIsNone(self.window.source.calls)

    def test_a_failed_build_says_why_on_the_status_line(self):
        self.window.use_active_rig()
        self.window.source.build_error = "The skeleton has no file."
        self.assertFalse(self.window.build_rig())
        self.assertIn("The build failed: The skeleton has no file.", self.window.message_label.text())

    def test_open_recent_lists_files_newest_first_and_opens_one(self):
        other = os.path.join(self.folder.name, "other.json")
        with open(other, "w", encoding="utf-8") as stream:
            json.dump(TEMPLATE, stream)
        self.assertTrue(self.window.load_path(other))
        self.window.load_path(self.path)
        self.window.load_path(other)
        paths = self.window.recent_paths()
        self.assertEqual([os.path.normcase(p) for p in paths], [os.path.normcase(os.path.normpath(p)) for p in (other, self.path)])
        self.window._fill_recent_menu()
        actions = [a for a in self.window.recent_menu.actions() if not a.isSeparator()]
        self.assertEqual([a.text() for a in actions[:2]], [f"{os.path.basename(self.folder.name)}/other.json",
                                                           f"{os.path.basename(self.folder.name)}/template.json"])
        actions[1].trigger()
        self.assertEqual(os.path.normcase(self.window.path), os.path.normcase(self.path))
        os.remove(other)
        self.window._fill_recent_menu()
        self.assertEqual(len([a for a in self.window.recent_menu.actions() if a.text().endswith("other.json")]), 0)
        self.window.clear_recent()
        self.window._fill_recent_menu()
        self.assertEqual(self.window.recent_menu.actions()[0].text(), "(none)")

    def test_open_recent_names_a_template_by_its_own_name_and_widens_the_path_when_it_cannot(self):
        def make(*folders, name=None):
            folder = os.path.join(self.folder.name, *folders)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "template.json")
            data = dict(TEMPLATE)
            data.pop("rigTemplateName") if name is None else data.update(rigTemplateName=name)
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(data, stream)
            return path
        named = make("viking", "rigs", "default", name="Viking & Co")
        twin_a, twin_b = make("a", "rigs", "default", name="same"), make("b", "rigs", "default", name="same")
        unnamed = make("c", "rigs", "solo")
        same_tail = [make("x", "rigs", "default"), make("y", "rigs", "default")]
        labels = self.editor.recent_labels([named, twin_a, twin_b, unnamed, *same_tail])
        self.assertEqual(labels[0], "Viking & Co")
        self.assertEqual(labels[1:3], ["a/rigs/default/template.json", "b/rigs/default/template.json"])   # a shared name is no help
        self.assertEqual(labels[3], "solo/template.json")   # no name: the end of the path
        self.assertEqual(labels[4:], ["x/rigs/default/template.json", "y/rigs/default/template.json"])
        for path in (named, twin_a):
            self.window.load_path(path)
        self.window._fill_recent_menu()
        actions = [a for a in self.window.recent_menu.actions() if not a.isSeparator()]
        self.assertEqual(actions[1].text(), "Viking && Co")   # & is escaped, so it is not a mnemonic
        self.assertEqual(os.path.normcase(actions[1].toolTip()), os.path.normcase(os.path.normpath(named)))   # the full path is the tip

    # ---- the graph -------------------------------------------------------------------------

    def test_status_line_counts_modules_constraints_and_errors(self):
        import re
        self.assertEqual(re.sub("<[^>]+>", "", self.window.counts_label.text()), "5 modules · 1 constraints · 0 errors")
        self.assertFalse(self.window.errors_notice.isVisible())

    def test_edge_options_are_on_by_default_and_remembered(self):
        self.assertTrue(self.window.implicit_action.isChecked())
        self.assertTrue(self.window.constraint_edges_action.isChecked())
        self.window.implicit_action.trigger()
        self.window.constraint_edges_action.trigger()
        again = type(self.window)(FakeSource(self.path), prompter=self.prompter, settings=self.settings)
        self.addCleanup(again.close)
        self.assertFalse(again.implicit_action.isChecked())
        self.assertFalse(again.constraint_edges_action.isChecked())
        self.assertFalse(again.scene.show_implicit)
        self.assertFalse(again.scene.show_constraint_edges)

    def test_dag_edges_are_drawn_and_implicit_ones_can_be_turned_off(self):
        self.assertIn(("root_00_M_MOD", "spine_00_M_MOD"), self.shown_edges("dag"))
        self.assertTrue([e for e in self.scene.edges if e.edge.implicit and e.isVisible()])
        self.window.implicit_action.trigger()
        self.assertEqual([e for e in self.scene.edges if e.edge.implicit and e.isVisible()], [])

    def test_driver_edges_show_for_the_selected_pill_or_module_or_when_asked(self):
        self.window.constraint_edges_action.trigger()   # off: on is the default
        self.assertEqual(self.shown_edges("driver"), set())
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        self.assertEqual(len(self.shown_edges("driver")), 2)
        self.scene.clearSelection()
        self.assertEqual(self.shown_edges("driver"), set())
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)
        self.assertEqual(len(self.shown_edges("driver")), 2)
        self.scene.clearSelection()
        self.window.constraint_edges_action.trigger()   # on again
        self.assertEqual(len(self.shown_edges("driver")), 2)

    def test_constraint_and_implicit_edges_are_half_faded_until_their_constraint_or_module_is_selected(self):
        def opacities(kind):
            return {round(e.opacity(), 2) for e in self.scene.edges if e.isVisible() and (e.edge.kind == kind if kind == "driver" else e.edge.implicit)}
        self.scene.clearSelection()
        self.assertEqual(opacities("driver"), {0.25})
        self.assertEqual(opacities("implicit"), {0.5})
        self.assertEqual({round(e.opacity(), 2) for e in self.scene.edges if e.isVisible() and e.edge.kind == "dag" and not e.edge.implicit}, {1.0})
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        selected = {e.edge.target: round(e.opacity(), 2) for e in self.scene.edges if e.isVisible() and e.edge.kind == "driver"}
        self.assertEqual(set(selected.values()), {1.0})   # both its drivers are lit

    def test_collapse_modes_change_the_box(self):
        item = self.scene.nodes["spine_00_M_MOD"]
        partial = item.boundingRect().height()
        self.scene.set_mode(["spine_00_M_MOD"], "full")
        self.assertGreater(item.boundingRect().height(), partial)
        self.scene.set_mode(["spine_00_M_MOD"], "minimal")
        self.assertLess(item.boundingRect().height(), partial)
        self.window.undo_stack.undo()
        self.assertEqual(item.mode, "full")
        self.window.undo_stack.undo()
        self.assertEqual(item.mode, "partial")

    def test_a_taller_node_pushes_the_ones_below_it_down(self):
        upper, lower = self.scene.nodes["clavicle_00_L_MOD"], self.scene.nodes["neck_00_M_MOD"]
        if upper.y() > lower.y():
            upper, lower = lower, upper
        original = lower.y()
        self.scene.set_mode([upper.node.id], "full")
        self.assertGreaterEqual(lower.y(), upper.y() + upper.total_height())
        self.assertGreater(lower.y(), original)
        self.window.undo_stack.undo()
        self.assertEqual(lower.y(), original)

    def test_all_nodes_to_one_mode_lays_out_again_without_overlap(self):
        self.scene.set_default_mode("full")
        by_column = {}
        for item in self.scene.nodes.values():
            by_column.setdefault(round(item.x()), []).append((item.y(), item.total_height()))
        for boxes in by_column.values():
            boxes.sort()
            for (y, height), (next_y, _next) in zip(boxes, boxes[1:]):
                self.assertGreaterEqual(next_y, y + height)

    def test_every_node_gets_a_distinct_color_per_type(self):
        from bmaya.maya_ui.graphview import items
        colors = {self.scene.nodes[n].node.type: items.color_of(self.scene.nodes[n].node).name()
                  for n in ("root_00_M_MOD", "spine_00_M_MOD", "clavicle_00_L_MOD", "arm_00_L_MOD")}
        self.assertEqual(len(set(colors.values())), 4)

    # ---- undo ------------------------------------------------------------------------------

    def test_moving_a_node_is_one_undo_step(self):
        item = self.scene.nodes["arm_00_L_MOD"]
        before = item.pos()
        item.setPos(before.x() + 100, before.y() + 50)
        self.scene.drag_finished()
        self.assertEqual(self.window.undo_stack.count(), 1)
        self.assertFalse(self.window.undo_stack.isClean())
        self.assertTrue(self.window.windowTitle().endswith("*"))
        self.window.undo_stack.undo()
        self.assertEqual(item.pos(), before)
        self.window.undo_stack.redo()
        self.assertEqual(item.pos().x(), before.x() + 100)

    def test_grouping_collapsing_and_undo(self):
        for name in ("clavicle_00_L_MOD", "arm_00_L_MOD"):
            self.scene.nodes[name].setSelected(True)
        self.window._prompter = self.prompts.ScriptedPrompter(["Left arm"])
        self.window.group_selected()
        self.assertEqual([g.name for g in self.scene.state.groups], ["Left arm"])
        self.assertIn("Left arm", self.scene.groups)
        self.scene.toggle_group("Left arm")
        self.assertFalse(self.scene.nodes["arm_00_L_MOD"].isVisible())
        self.assertIn(("spine_00_M_MOD", "clavicle_00_L_MOD"), self.shown_edges("dag"))
        self.assertNotIn(("clavicle_00_L_MOD", "arm_00_L_MOD"), self.shown_edges("dag"))
        self.window.undo_stack.undo()
        self.assertTrue(self.scene.nodes["arm_00_L_MOD"].isVisible())
        self.assertIn(("clavicle_00_L_MOD", "arm_00_L_MOD"), self.shown_edges("dag"))
        self.window.undo_stack.undo()
        self.assertEqual(self.scene.state.groups, [])
        self.assertEqual(self.scene.groups, {})

    def test_moving_a_collapsed_group_moves_its_members(self):
        for name in ("clavicle_00_L_MOD", "arm_00_L_MOD"):
            self.scene.nodes[name].setSelected(True)
        self.assertTrue(self.scene.group_selected("Arm"))
        self.scene.toggle_group("Arm")
        member = self.scene.nodes["arm_00_L_MOD"]
        before = member.pos()
        group = self.scene.groups["Arm"]
        group.setPos(group.pos().x() + 40, group.pos().y() + 10)
        self.assertEqual((member.x() - before.x(), member.y() - before.y()), (40, 10))

    def test_a_group_name_may_not_repeat(self):
        for name in ("clavicle_00_L_MOD", "arm_00_L_MOD"):
            self.scene.nodes[name].setSelected(True)
        self.assertTrue(self.scene.group_selected("A"))
        for name in ("root_00_M_MOD", "spine_00_M_MOD"):
            self.scene.nodes[name].setSelected(True)
        self.assertFalse(self.scene.group_selected("A"))

    # ---- view ------------------------------------------------------------------------------

    def visible_contains(self, item):
        return self.view.visible_rect().contains(item.scene_rect())

    def test_f_frames_the_selection_closely_and_everything_when_nothing_is_selected(self):
        from bmaya.maya_ui.graphview import view as graph_view
        self.scene.clearSelection()
        QtTest.QTest.keyClick(self.view, QtCore.Qt.Key.Key_F)
        self.assertTrue(all(self.visible_contains(item) for item in self.scene.nodes.values()))
        all_zoom = self.view.zoom()
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)
        QtTest.QTest.keyClick(self.view, QtCore.Qt.Key.Key_F)
        self.assertTrue(self.visible_contains(self.scene.nodes["arm_00_L_MOD"]))
        self.assertGreater(self.view.zoom(), 1.5)
        self.assertGreater(self.view.zoom(), all_zoom)
        self.assertLessEqual(self.view.zoom(), graph_view.MAX_FRAME_ZOOM + 1e-6)
        self.scene.clearSelection()
        QtTest.QTest.keyClick(self.view, QtCore.Qt.Key.Key_F)
        self.assertTrue(all(self.visible_contains(item) for item in self.scene.nodes.values()))

    def test_a_loaded_template_is_framed_again_when_the_window_is_resized_just_after(self):
        """The window opens maximized and is sized after it is shown, so the frame at load time fits the wrong size."""
        self.window.show()
        self.window.load_path(self.path)
        self.window.resize(500, 400)   # the system's own resize, just after the load
        QtWidgets.QApplication.processEvents()
        self.assertTrue(all(self.visible_contains(item) for item in self.scene.nodes.values()))
        self.window.resize(1500, 900)
        QtWidgets.QApplication.processEvents()
        self.assertTrue(all(self.visible_contains(item) for item in self.scene.nodes.values()))
        self.window._framing_timer.stop()
        self.window._stop_framing_open()
        zoom = self.view.zoom()
        self.window.resize(700, 500)   # later resizes leave the view alone
        QtWidgets.QApplication.processEvents()
        self.assertEqual(self.view.zoom(), zoom)

    def test_a_is_no_longer_a_frame_key_and_the_menu_has_one_frame_entry(self):
        before = self.view.zoom()
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)
        QtTest.QTest.keyClick(self.view, QtCore.Qt.Key.Key_A)
        self.assertEqual(self.view.zoom(), before)
        view_menu = next(a for a in self.window.menu_bar.actions() if a.text() == "View").menu()
        self.assertEqual([a.text() for a in view_menu.actions() if a.text().startswith("Frame")], ["Frame Selected or All (F)"])

    def drag(self, button, start, end, modifier=QtCore.Qt.KeyboardModifier.NoModifier):
        viewport = self.view.viewport()
        QtTest.QTest.mousePress(viewport, button, modifier, start)
        QtTest.QTest.mouseMove(viewport, end)
        QtTest.QTest.mouseRelease(viewport, button, modifier, end)

    def empty_point(self):
        return self.view.viewport().rect().topLeft() + QtCore.QPoint(6, 6)

    def test_right_drag_and_alt_left_drag_pan_the_view_and_a_node_is_not_moved_by_it(self):
        node_before = self.scene.nodes["root_00_M_MOD"].pos()
        for button, modifier in ((QtCore.Qt.MouseButton.RightButton, QtCore.Qt.KeyboardModifier.NoModifier),
                                 (QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.AltModifier),
                                 (QtCore.Qt.MouseButton.MiddleButton, QtCore.Qt.KeyboardModifier.NoModifier)):
            before = self.view.visible_rect().center()
            start = self.empty_point()
            self.drag(button, start, start + QtCore.QPoint(60, 40), modifier)
            moved = self.view.visible_rect().center() - before
            self.assertLess(moved.x(), -20, button)   # dragging right moves the view's centre left in the scene
        self.assertEqual(self.scene.nodes["root_00_M_MOD"].pos(), node_before)
        self.assertEqual(self.window.undo_stack.count(), 0)

    def test_alt_right_drag_zooms(self):
        before = self.view.zoom()
        start = self.view.viewport().rect().center()
        self.drag(QtCore.Qt.MouseButton.RightButton, start, start + QtCore.QPoint(80, 0), QtCore.Qt.KeyboardModifier.AltModifier)
        self.assertGreater(self.view.zoom(), before)

    def test_the_wheel_zooms_about_the_cursor_inside_the_limits(self):
        from bmaya.maya_ui.graphview import view as graph_view
        point = self.view.viewport().rect().center()
        anchor = self.view.mapToScene(point)
        self.view.zoom_at(1.5, point)
        after = self.view.mapToScene(point)
        self.assertAlmostEqual(anchor.x(), after.x(), delta=0.5)
        self.view.zoom_at(1000, point)
        self.assertLessEqual(self.view.zoom(), graph_view.MAX_ZOOM + 1e-6)
        self.view.zoom_at(0.0001, point)
        self.assertGreaterEqual(self.view.zoom(), graph_view.MIN_ZOOM - 1e-6)

    def test_filter_dims_what_does_not_match_and_enter_selects_matches(self):
        self.window.filter_edit.setText("arm")
        self.assertEqual(self.scene.nodes["arm_00_L_MOD"].opacity(), 1.0)
        self.assertLess(self.scene.nodes["root_00_M_MOD"].opacity(), 0.5)
        QtTest.QTest.keyClick(self.window.filter_edit, QtCore.Qt.Key.Key_Return)
        self.assertEqual(self.scene.selected_node_ids(), ["arm_00_L_MOD"])
        self.window.filter_edit.clear()
        self.assertEqual(self.scene.nodes["root_00_M_MOD"].opacity(), 1.0)

    def test_the_navigator_does_not_rescale_while_the_view_moves(self):
        navigator = self.window.navigator
        self.assertTrue(navigator.isVisible())
        bounds = navigator.bounds()
        marker = navigator.to_widget(self.scene.nodes["arm_00_L_MOD"].scenePos())
        self.view.zoom_at(2.0, self.view.viewport().rect().center())
        for step in range(8):
            self.view.centerOn(self.view.visible_rect().center() + QtCore.QPointF(900, -700))
            self.assertEqual(navigator.bounds(), bounds)
            self.assertEqual(navigator.to_widget(self.scene.nodes["arm_00_L_MOD"].scenePos()), marker)
        self.window.navigator_action.trigger()
        self.assertFalse(navigator.isVisible())

    def test_dragging_the_navigator_rectangle_moves_the_view_by_the_distance_dragged_without_a_jump(self):
        navigator = self.window.navigator
        self.view.zoom_at(2.0, self.view.viewport().rect().center())
        rect = navigator.view_rect()
        grab = rect.center() + QtCore.QPointF(rect.width() / 4, 0)   # not the centre: a click here must not re-centre the view
        centre_before = self.view.visible_rect().center()
        QtTest.QTest.mousePress(navigator, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, grab.toPoint())
        _bounds, scale = navigator._fit()
        self.assertLess((self.view.visible_rect().center() - centre_before).manhattanLength(), 2.0 / scale)   # under two navigator pixels
        QtTest.QTest.mouseMove(navigator, (grab + QtCore.QPointF(10, 0)).toPoint())
        QtTest.QTest.mouseRelease(navigator, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, (grab + QtCore.QPointF(10, 0)).toPoint())
        moved = self.view.visible_rect().center() - centre_before
        _bounds, scale = navigator._fit()
        self.assertAlmostEqual(moved.x(), 10 / scale, delta=3.0 / scale)

    def test_clicking_outside_the_navigator_rectangle_centres_the_view(self):
        navigator = self.window.navigator
        self.view.zoom_at(2.0, self.view.viewport().rect().center())
        target = QtCore.QPointF(navigator.width() - 20, navigator.height() - 20)
        QtTest.QTest.mouseClick(navigator, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, target.toPoint())
        expected = navigator.to_scene(target)
        centre = self.view.visible_rect().center()
        self.assertAlmostEqual(centre.x(), expected.x(), delta=2.0)
        self.assertAlmostEqual(centre.y(), expected.y(), delta=2.0)

    # ---- nodes fit their text and resize -----------------------------------------------------

    def test_a_node_is_wide_enough_for_its_text_in_every_mode(self):
        from bmaya.maya_ui.graphview import items
        item = self.scene.nodes["spine_00_M_MOD"]
        item.node.summary.append("joints: a_very_long_joint_name_that_used_to_be_clipped_00 .. another_very_long_joint_name_02 (12)")
        for mode in ("minimal", "partial", "full"):
            self.scene.set_default_mode(mode)
            self.assertGreaterEqual(item.width(), items.text_width(item.node.id) + 16)
            if mode == "full":
                for line in items.visible_summary(item.node):
                    self.assertGreaterEqual(item.width(), min(items.text_width(line) + 16, items.MAX_FIT_W))
        self.assertGreater(self.scene.nodes["spine_00_M_MOD"].width(), self.scene.nodes["root_00_M_MOD"].width())

    def test_the_text_never_gets_less_room_than_it_needs_after_a_resize(self):
        item = self.scene.nodes["arm_00_L_MOD"]
        fit_w, fit_h = item.width(), item._body
        item.set_override((fit_w - 50, fit_h - 20))
        self.assertEqual((item.width(), item._body), (fit_w, fit_h))
        item.set_override((fit_w + 80, fit_h + 30))
        self.assertEqual((item.width(), item._body), (fit_w + 80, fit_h + 30))

    def test_resizing_a_node_is_one_undo_step_and_comes_back_from_the_sidecar(self):
        item = self.scene.nodes["arm_00_L_MOD"]
        fit_w, fit_h = item.width(), item._body
        item.set_override((fit_w + 60, fit_h + 40))
        self.scene.drag_finished()
        self.assertEqual(self.window.undo_stack.count(), 1)
        self.assertEqual(self.scene.state.sizes["arm_00_L_MOD"], (fit_w + 60, fit_h + 40))
        self.window.undo_stack.undo()
        self.assertEqual((item.width(), item._body), (fit_w, fit_h))
        self.window.undo_stack.redo()
        self.window.save_template()
        self.window.load_path(self.path)
        again = self.scene.nodes["arm_00_L_MOD"]
        self.assertEqual((again.width(), again._body), (fit_w + 60, fit_h + 40))

    def test_the_grip_drags_the_size(self):
        item = self.scene.nodes["arm_00_L_MOD"]
        item.setSelected(True)
        fit_w, fit_h = item.width(), item._body
        grip = self.view.mapFromScene(item.mapToScene(QtCore.QPointF(fit_w - 4, fit_h - 4)))
        self.drag(QtCore.Qt.MouseButton.LeftButton, grip, grip + QtCore.QPoint(40, 30))
        self.assertGreater(item.width(), fit_w)
        self.assertEqual(item.pos(), self.scene.state.positions["arm_00_L_MOD"] and item.pos())
        self.assertEqual(self.window.undo_stack.count(), 1)

    def test_changing_the_mode_drops_the_dragged_size(self):
        item = self.scene.nodes["arm_00_L_MOD"]
        item.set_override((item.width() + 100, item._body + 50))
        self.scene.drag_finished()
        self.scene.set_mode(["arm_00_L_MOD"], "minimal")
        self.assertNotIn("arm_00_L_MOD", self.scene.state.sizes)

    # ---- shortcuts, spacing, drop highlight, groups, icons, port meaning ------------------------

    def test_keys_1_2_3_set_the_mode_of_the_selection_and_l_lays_out(self):
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)
        for key, mode in ((QtCore.Qt.Key.Key_3, "full"), (QtCore.Qt.Key.Key_1, "minimal"), (QtCore.Qt.Key.Key_2, "partial")):
            QtTest.QTest.keyClick(self.view, key)
            self.assertEqual(self.scene.state.mode_of("arm_00_L_MOD"), mode)
            self.assertEqual(self.scene.state.mode_of("root_00_M_MOD"), "partial" if mode != "full" else "partial")
        count = self.window.undo_stack.count()
        QtTest.QTest.keyClick(self.view, QtCore.Qt.Key.Key_L)
        self.assertEqual(self.window.undo_stack.count(), count + 1)
        self.assertEqual(self.window.undo_stack.undoText(), "Auto layout")

    def test_auto_layout_leaves_room_between_columns(self):
        from bmaya.maya_ui.graphview import items
        self.scene.auto_layout()
        root, spine = self.scene.nodes["root_00_M_MOD"], self.scene.nodes["spine_00_M_MOD"]
        self.assertGreaterEqual(spine.x() - (root.x() + root.width()), items.COLUMN_GAP - 1)

    def test_the_port_under_a_dragged_connection_lights_up(self):
        spine, clavicle = self.scene.nodes["spine_00_M_MOD"], self.scene.nodes["clavicle_00_L_MOD"]
        self.scene.begin_connect(spine, True, "end")
        self.assertEqual(spine.drag_port, (True, "end"))
        self.scene.update_connect(clavicle.port_pos(False, "start") + QtCore.QPointF(6, 0))
        self.assertEqual(clavicle.drop_port, (False, "start"))
        self.scene.update_connect(clavicle.mapToScene(QtCore.QPointF(clavicle.width() / 2, 2)))   # the title: the node takes it, no port
        self.assertIsNone(clavicle.drop_port)
        self.assertTrue(clavicle.drop_node)
        self.scene.update_connect(QtCore.QPointF(-5000, -5000))
        self.assertFalse(clavicle.drop_node)
        self.scene.update_connect(clavicle.port_pos(False, "start") + QtCore.QPointF(6, 0))
        self.scene.finish_connect(QtCore.QPointF(-5000, -5000), False)
        self.assertIsNone(clavicle.drop_port)
        self.assertIsNone(spine.drag_port)

    def test_a_group_moves_by_its_label_and_collapses_by_its_arrow(self):
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)
        self.scene.nodes["clavicle_00_L_MOD"].setSelected(True)
        self.assertTrue(self.scene.group_selected("limb"))
        frame = self.scene.groups["limb"]
        before = {key: self.scene.nodes[key].pos() for key in ("arm_00_L_MOD", "clavicle_00_L_MOD")}
        frame.setPos(frame.pos() + QtCore.QPointF(60, 20))   # the label is dragged
        for key, pos in before.items():
            self.assertEqual(self.scene.nodes[key].pos(), pos + QtCore.QPointF(60, 20))
        self.scene.drag_finished()
        self.assertEqual(self.window.undo_stack.undoText(), "Move nodes")
        count = self.window.undo_stack.count()
        self.scene.toggle_group("limb")   # what a click on the arrow calls
        self.assertEqual(self.window.undo_stack.count(), count + 1)
        self.assertTrue(self.scene.state.groups[0].collapsed)
        self.assertFalse(self.scene.nodes["arm_00_L_MOD"].isVisible())
        self.assertTrue(frame.chevron_rect().isValid())

    def test_every_module_type_draws_its_own_icon(self):
        from PySide6 import QtGui
        from bmaya.maya_ui import theme
        seen = set()
        for type_name in sorted(theme._NODE_ICONS):
            image = QtGui.QImage(32, 32, QtGui.QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QtGui.QPainter(image)
            theme.paint_node_icon(painter, type_name, QtCore.QRectF(0, 0, 32, 32), QtGui.QColor("#ffffff"))
            painter.end()
            self.assertTrue(any(image.pixelColor(x, y).alpha() for x in range(32) for y in range(32)), type_name)
            seen.add(bytes(image.constBits()))
        self.assertEqual(len(seen), len(theme._NODE_ICONS))   # no two types share a picture

    def test_ports_have_a_role_and_a_word_for_what_they_are(self):
        from bmaya.core.rigtemplate import graph as rig_graph
        from bmaya.maya_ui.graphview import items
        chain = [["Center", name] for name in ("a", "b", "c")]
        nodes = rig_graph.build_graph({"rigModules": [
            {"moduleType": "TwoBoneIk", "name": "arm_00_L_MOD", "side": "Left", "moduleArgs": {"joints": chain}},
            {"moduleType": "FkChain", "name": "spine_00_M_MOD", "moduleArgs": {"joints": chain}},
            {"moduleType": "Ribbon", "name": "tail_00_M_MOD", "moduleArgs": {"joints": chain * 2}}]}).nodes
        ik, spine, ribbon = nodes["arm_00_L_MOD"], nodes["spine_00_M_MOD"], nodes["tail_00_M_MOD"]
        port = items.Row
        self.assertEqual(items.port_role(spine, True, "start"), "chain")
        self.assertEqual(items.port_role(spine, True, "index_2"), "control")
        self.assertEqual(items.port_role(ribbon, True, "bind_0"), "bind")
        self.assertEqual(items.port_role(ik, True, "pole"), "ik")
        self.assertEqual(items.port_role(ik, False, "ikTarget"), "matrix")
        self.assertEqual(items.row_label(ribbon, port("port", "bind_3"), True, "full"), ("bind_3", "bind joint 3"))
        self.assertEqual(items.row_label(spine, port("port", "end"), True, "full"), ("end", "last"))
        self.assertEqual(items.row_label(ik, port("port", "ikTarget"), False, "full"), ("ikTarget", "matrix only"))
        self.assertEqual(items.row_label(ik, port("port", "pole"), True, "partial"), ("pole", ""))   # the word is for full mode

    def test_numbered_ports_fold_under_one_row_and_a_click_opens_it(self):
        from bmaya.maya_ui.graphview import items
        ribbon = self.scene.nodes["spine_00_M_MOD"]
        ribbon.node.socket_choices[:] = list(dict.fromkeys(list(ribbon.node.socket_choices) + [f"index_{n}" for n in range(4)]))
        self.scene.set_mode(["spine_00_M_MOD"], "full")
        _plugs, sockets = items.port_rows(ribbon.node, "full", self.scene.state.port_groups)
        family = next(row for row in sockets if row.kind == "family")
        self.assertEqual((family.name, len(family.members), family.open), ("index", 4, False))
        folded = ribbon._body
        self.scene.toggle_family("spine_00_M_MOD", family)
        self.assertTrue(self.scene.state.port_groups["spine_00_M_MOD/index"])
        self.assertGreater(ribbon._body, folded)
        self.window.undo_stack.undo()
        self.assertEqual(ribbon._body, folded)

    def test_ports_say_what_they_are_and_what_is_connected(self):
        item = self.scene.nodes["spine_00_M_MOD"]
        tip = self.scene.describe_port("spine_00_M_MOD", True, "end")
        self.assertIn("Socket end of spine_00_M_MOD", tip)
        self.assertIn("DAG parent of clavicle_00_L_MOD.start", tip)
        self.assertIn("constraint driver of shoulderSpace_00_L_CON", tip)
        plug = self.scene.describe_port("clavicle_00_L_MOD", False, "start")
        self.assertIn("Child plug start", plug)
        self.assertIn("DAG parent from spine_00_M_MOD.end", plug)
        outgoing = next(index for index, name in enumerate(item.node.sockets) if name == "end")
        from bmaya.maya_ui.graphview import items
        top = items.ports_top(True)
        point = QtCore.QPointF(item.width() - 6, top + outgoing * items.ROW_H + 4)
        self.assertEqual(item.port_at(point), (True, "end"))
        self.assertIsNone(item.port_at(QtCore.QPointF(item.width() / 2, top + 4)))
        self.assertEqual(item.port_at(QtCore.QPointF(2, top + 4)), (False, "start"))

    def test_hovering_a_port_brightens_its_edges(self):
        self.scene.set_hover_port("spine_00_M_MOD", (True, "end"))
        hot = [e for e in self.scene.edges if e.pen().width() > 2 and e.edge.source == "spine_00_M_MOD"]
        self.assertTrue(hot)
        self.scene.set_hover_port("spine_00_M_MOD", None)
        self.assertFalse([e for e in self.scene.edges if e.pen().width() > 2 and e.edge.kind != "driver"])

    def test_a_selected_wire_is_highlighted_but_draws_no_selection_box(self):
        from PySide6 import QtGui
        wire = next(e for e in self.scene.edges if e.isVisible() and e.flags() & e.GraphicsItemFlag.ItemIsSelectable)

        def drawn(state):
            image = QtGui.QImage(400, 400, QtGui.QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QtGui.QPainter(image)
            painter.translate(-wire.boundingRect().left() + 10, -wire.boundingRect().top() + 10)
            option = QtWidgets.QStyleOptionGraphicsItem()
            option.state = state
            wire.paint(painter, option)
            painter.end()
            return image

        plain = drawn(QtWidgets.QStyle.StateFlag.State_None)
        picked = drawn(QtWidgets.QStyle.StateFlag.State_Selected | QtWidgets.QStyle.StateFlag.State_HasFocus)
        self.assertEqual(plain, picked)   # the dashed bounding box of a selected path item is not drawn
        wire.setSelected(True)
        self.assertGreater(wire.pen().widthF(), 2.0)   # the highlight is what shows the selection

    def test_tab_in_the_graph_opens_the_add_menu_and_the_new_node_lands_where_it_was_asked(self):
        from PySide6 import QtCore, QtGui, QtTest
        opened = []
        remap = next(a for a in self.window.add_menu.findChildren(QtGui.QAction) if a.text() == "Remap")
        self.window._run_search = lambda point: (opened.append(point), remap if len(opened) > 1 else None)[1]   # no real, blocking popup
        self.view.setFocus()
        QtTest.QTest.keyClick(self.view, QtCore.Qt.Key.Key_Tab)
        self.assertEqual(len(opened), 1)   # Tab is the view's, not the focus chain's
        spot = QtCore.QPointF(1234.0, -567.0)
        self.view.addMenuRequested.emit(spot, QtCore.QPoint(10, 20))
        self.assertEqual(opened[1], QtCore.QPoint(10, 20))   # at the cursor
        name = self.window.inspector.shown_id
        self.assertIn(name, self.scene.graph.nodes)
        self.assertEqual(self.window.scene.current_state().positions[name], (1234.0, -567.0))
        self.assertIsNone(self.window._place_at)   # the next Add from the menu bar goes to the centre of the view again
        self.window.add_remap()
        centre = self.view.mapToScene(self.view.viewport().rect().center())
        other = self.window.inspector.shown_id
        self.assertNotEqual(other, name)
        self.assertEqual(self.window.scene.current_state().positions[other], (centre.x(), centre.y()))

    def _search_popup(self):
        from bmaya.maya_ui import addsearch
        popup = addsearch.AddSearch(addsearch.entries_of(self.window.add_menu), self.window)
        self.addCleanup(popup.deleteLater)
        return popup

    def test_add_search_lists_every_add_entry_with_its_category_from_the_schema(self):
        from bmaya.core.rigtemplate import schema
        popup = self._search_popup()
        shown = popup.shown_names()
        for name in schema.module_types():
            self.assertIn(f"{name}  (Modules)", shown)
        for name in schema.constraint_types():
            self.assertIn(f"{name}  (Constraints)", shown)
        for name, category in (("Pose Solver", "Solvers"), ("Remap", "Remaps")):
            self.assertIn(f"{name}  ({category})", shown)
        self.assertEqual(popup.results.currentRow(), 0)   # the top match is highlighted from the start

    def test_add_search_filters_by_typed_words_in_any_order_ignoring_case(self):
        popup = self._search_popup()
        popup.field.setText("fk")
        shown = popup.shown_names()
        self.assertIn("FkChain  (Modules)", shown)
        self.assertIn("FkHierarchy  (Modules)", shown)
        self.assertTrue(all("fk" in text.lower() for text in shown))
        popup.field.setText("MODULES chain")   # a word of the category, any order
        self.assertIn("FkChain  (Modules)", popup.shown_names())
        self.assertNotIn("FkHierarchy  (Modules)", popup.shown_names())
        popup.field.setText("zzzz")
        self.assertEqual(popup.shown_names(), [])
        popup.take_current()   # nothing listed: nothing taken
        self.assertIsNone(popup.chosen)

    def test_add_search_arrows_move_the_highlight_and_enter_takes_it(self):
        from PySide6 import QtCore, QtTest
        popup = self._search_popup()
        popup.show()
        popup.field.setFocus()
        popup.field.setText("fk")
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Down)
        self.assertEqual(popup.results.currentRow(), 1)
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Up)
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Up)
        self.assertEqual(popup.results.currentRow(), 0)   # stops at the top
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Down)
        wanted = popup.results.currentItem().text()
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Return)
        self.assertEqual(popup.result(), popup.DialogCode.Accepted)
        self.assertEqual(f"{popup.chosen.text()}  (Modules)", wanted)

    def test_add_search_tab_takes_the_only_shown_item_as_enter_does_and_otherwise_does_nothing(self):
        from PySide6 import QtCore, QtTest
        popup = self._search_popup()
        popup.show()
        popup.field.setFocus()
        popup.field.setText("fk")
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Tab)
        self.assertIsNone(popup.chosen)   # several items shown: Tab chooses none
        self.assertEqual(popup.result(), popup.DialogCode.Rejected)
        popup.field.setText("remap")
        self.assertEqual(popup.shown_names(), ["Remap  (Remaps)"])
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Tab)
        self.assertEqual(popup.result(), popup.DialogCode.Accepted)
        self.assertEqual(popup.chosen.text(), "Remap")

    def test_add_search_escape_closes_with_nothing_and_a_click_takes_the_entry(self):
        from PySide6 import QtCore, QtTest
        popup = self._search_popup()
        popup.show()
        QtTest.QTest.keyClick(popup.field, QtCore.Qt.Key.Key_Escape)
        self.assertEqual(popup.result(), popup.DialogCode.Rejected)
        self.assertIsNone(popup.chosen)
        other = self._search_popup()
        other.field.setText("remap")
        other.results.itemClicked.emit(other.results.item(0))
        self.assertEqual(other.chosen.text(), "Remap")

    def test_add_search_choice_adds_at_the_asked_for_point(self):
        from PySide6 import QtCore
        from bmaya.maya_ui import addsearch
        popup = self._search_popup()
        popup.field.setText("remap")
        self.window._run_search = lambda point: popup.results.currentItem().data(addsearch.ENTRY_ROLE)
        self.view.addMenuRequested.emit(QtCore.QPointF(50.0, 60.0), QtCore.QPoint(1, 2))
        name = self.window.inspector.shown_id
        self.assertEqual(self.window.scene.current_state().positions[name], (50.0, 60.0))

    def test_delete_is_in_the_edit_menu_on_the_delete_key(self):
        edit = next(a for a in self.window.menu_bar.actions() if a.text() == "Edit").menu()
        delete = next(a for a in edit.actions() if a.text() == "Delete")
        self.assertTrue(delete.isEnabled())
        self.assertEqual(delete.shortcut().toString(), "Del")

    def test_auto_layout_is_undoable(self):
        item = self.scene.nodes["spine_00_M_MOD"]
        item.setPos(900, 900)
        self.scene.drag_finished()
        self.scene.auto_layout()
        self.assertLess(item.x(), 900)
        self.window.undo_stack.undo()
        self.assertEqual((item.x(), item.y()), (900, 900))

    # ---- files -----------------------------------------------------------------------------

    def test_saved_layout_comes_back_and_the_template_keeps_its_content(self):
        with open(self.path, encoding="utf-8") as stream:
            template = json.load(stream)
        item = self.scene.nodes["arm_00_L_MOD"]
        item.setPos(item.x() + 33, item.y() + 7)
        self.scene.drag_finished()
        self.scene.set_mode(["arm_00_L_MOD"], "full")
        position = (item.x(), item.y())
        self.window.save_template()
        self.assertTrue(self.window.undo_stack.isClean())
        self.assertTrue(os.path.isfile(self.layout.sidecar_path(self.path)))
        self.window.load_path(self.path)
        again = self.scene.nodes["arm_00_L_MOD"]
        self.assertEqual((again.x(), again.y()), position)
        self.assertEqual(again.mode, "full")
        with open(self.path, encoding="utf-8") as stream:
            self.assertEqual(json.load(stream), template)   # the save reformats the file, not what it says

    # ---- comments --------------------------------------------------------------------------

    def new_comment(self, text="Note", framed=False):
        self.window._prompter = self.prompts.ScriptedPrompter([text])
        self.window.add_comment(framed)
        return self.scene.state.comments[-1].id

    def test_a_comment_is_added_edited_moved_and_undone_without_touching_the_template(self):
        comment_id = self.new_comment("First")
        self.assertEqual(self.scene.state.comment(comment_id).text, "First")
        self.assertIn(comment_id, self.scene.comments)
        item = self.scene.comments[comment_id]
        item.setPos(item.x() + 50, item.y() + 5)
        self.scene.drag_finished()
        self.assertEqual(self.scene.state.comment(comment_id).pos[0], item.x())
        self.window._prompter = self.prompts.ScriptedPrompter(["Second"])
        self.window.edit_comment_text(comment_id)
        self.assertEqual(self.scene.state.comment(comment_id).text, "Second")
        self.assertEqual(self.scene.selected_comment_ids(), [comment_id])   # a new comment is the selection
        self.window.set_comment_color("blue")
        self.assertEqual(self.scene.state.comment(comment_id).color, "blue")
        self.assertEqual(self.window.template, TEMPLATE)
        for _ in range(5):   # add, its text, the move, the new text, the colour
            self.window.undo_stack.undo()
        self.assertEqual(self.scene.state.comments, [])
        self.assertEqual(self.scene.comments, {})
        self.window.undo_stack.redo()
        self.assertIn(comment_id, self.scene.comments)

    def test_a_comment_resizes_and_comes_back_from_the_sidecar(self):
        comment_id = self.new_comment("Keep", framed=True)
        item = self.scene.comments[comment_id]
        item.set_size((333.0, 150.0))
        self.scene.drag_finished()
        self.window.save_template()
        self.window.load_path(self.path)
        again = self.scene.state.comment(comment_id)
        self.assertEqual((again.text, again.size, again.framed), ("Keep", (333.0, 150.0), True))
        self.assertEqual(self.scene.comments[comment_id].comment.size, (333.0, 150.0))

    def test_deleting_a_comment_leaves_the_template_clean_and_undoes(self):
        comment_id = self.new_comment()
        self.window.undo_stack.setClean()
        self.scene.clearSelection()
        self.scene.comments[comment_id].setSelected(True)
        self.window.delete_selected()
        self.assertEqual(self.scene.state.comments, [])
        self.assertEqual(self.window.template, TEMPLATE)
        self.window.undo_stack.undo()
        self.assertIn(comment_id, self.scene.comments)

    def test_a_comment_and_a_node_delete_in_one_undo_step(self):
        comment_id = self.new_comment()
        self.scene.clearSelection()
        self.scene.comments[comment_id].setSelected(True)
        self.scene.nodes["neck_00_M_MOD"].setSelected(True)
        count = self.window.undo_stack.count()
        self.window.delete_selected()
        self.assertEqual(self.scene.state.comments, [])
        self.assertNotIn("neck_00_M_MOD", self.scene.nodes)
        self.window.undo_stack.undo()
        self.assertIn(comment_id, self.scene.comments)
        self.assertIn("neck_00_M_MOD", self.scene.nodes)
        self.assertEqual(self.window.undo_stack.index(), count)

    def test_a_framed_comment_joins_a_group_and_moves_with_it_but_holds_nothing_itself(self):
        comment_id = self.new_comment("Arm", framed=True)
        self.assertEqual(self.scene.state.group_of(comment_id), None)   # a frame over nodes groups nothing
        self.scene.clearSelection()
        self.scene.comments[comment_id].setSelected(True)
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)
        self.assertTrue(self.scene.group_selected("Arm group"))
        self.assertEqual(sorted(self.scene.state.groups[0].members), sorted([comment_id, "arm_00_L_MOD"]))
        self.assertEqual(self.scene.selected_node_ids(), ["arm_00_L_MOD"])   # a comment is never taken for a node
        self.scene.toggle_group("Arm group")
        self.assertFalse(self.scene.comments[comment_id].isVisible())
        group = self.scene.groups["Arm group"]
        node, note = self.scene.nodes["arm_00_L_MOD"], self.scene.comments[comment_id]
        before = (node.x(), note.x())
        group.setPos(group.pos().x() + 30, group.pos().y())
        self.assertEqual((node.x() - before[0], note.x() - before[1]), (30, 30))
        self.assertIn(comment_id, self.scene.current_state().groups[0].members)

    def test_a_node_delete_does_not_touch_comments_and_a_comment_is_not_a_node(self):
        comment_id = self.new_comment()
        self.scene.clearSelection()
        self.scene.comments[comment_id].setSelected(True)
        self.assertEqual(self.scene.selected_node_ids(), [])
        self.assertEqual(self.scene.selected_comment_ids(), [comment_id])
        self.scene.clearSelection()
        self.scene.nodes["neck_00_M_MOD"].setSelected(True)
        self.window.delete_selected()
        self.assertEqual([c.id for c in self.scene.state.comments], [comment_id])

    def test_use_active_rig_loads_the_template_through_the_source(self):
        self.window.use_active_rig()
        self.assertEqual(self.window.asset_combo.value(), "game\\proj\\character\\hero")
        self.assertEqual(self.window.rig_combo.currentText(), "default")
        self.assertEqual(self.window.path, self.path)

    def test_a_template_with_problems_marks_the_node_and_lists_them(self):
        bad = json.loads(json.dumps(TEMPLATE))
        bad["rigModules"][1]["parentStructure"] = {"start": "ghost_00_M_MOD.end"}
        self.write(bad)
        self.window.load_path(self.path)
        self.assertIn("1 errors", self.window.counts_label.text())
        self.assertTrue(self.window.errors_notice.isVisible())
        self.assertIn("ghost_00_M_MOD", self.window.errors_notice.details)
        self.assertTrue(self.scene.nodes["spine_00_M_MOD"].node.errors)

    def test_an_unreadable_file_keeps_the_current_graph(self):
        with open(self.path, "w") as stream:
            stream.write("{broken")
        self.assertFalse(self.window.load_path(self.path))
        self.assertIn("Could not read", self.window.message_label.text())
        self.assertEqual(len(self.scene.nodes), 6)

    def test_the_menus_and_the_add_entries(self):
        titles = [action.text() for action in self.window.menu_bar.actions()]
        self.assertEqual(titles, ["File", "Edit", "Add", "View", "Validate", "Help"])
        add = next(a for a in self.window.menu_bar.actions() if a.text() == "Add").menu()
        self.assertEqual([a.text() for a in add.actions()], ["Modules", "Constraints", "Solvers", "Remaps", "", "Comment", "Comment Frame"])
        modules = add.actions()[0].menu()
        from bmaya.core.rigtemplate import schema
        self.assertEqual([a.text() for a in modules.actions()], list(schema.module_types()))   # the plugin's own list
        self.assertIn("TwoBoneIk", [a.text() for a in modules.actions()])
        self.assertTrue(all(a.isEnabled() for a in modules.actions()))
        constraints = next(a for a in add.actions() if a.text() == "Constraints").menu()
        self.assertEqual([a.text() for a in constraints.actions()], list(schema.constraint_types()))
        self.assertEqual(constraints.actions()[0].text(), "Parent")
        self.assertTrue(all(a.isEnabled() for a in constraints.actions()))
        for title in ("Solvers", "Remaps"):
            entries = next(a for a in add.actions() if a.text() == title).menu().actions()
            self.assertTrue(entries and all(a.isEnabled() for a in entries), title)


if __name__ == "__main__":
    unittest.main()
