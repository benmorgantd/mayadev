"""The Rig Template Editor's properties sidebar and template editing, offscreen in mayapy: what a selection shows, an edit as one undo
step, a rename following the layout, errors shown on the node, and Save Template. The look is checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_inspector.py"
"""

import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maya_rigtemplate_editor_view as base
from test_maya_rigtemplate_editor_view import setUpModule  # noqa: F401  (unittest runs it)

try:
    from PySide6 import QtWidgets
except ImportError:
    QtWidgets = None


def fields(inspector, cls):
    return inspector.widget().findChildren(cls)


class InspectorTest(unittest.TestCase):
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write
    shown_edges = base.EditorTest.shown_edges

    def select(self, node_id):
        self.scene.clearSelection()
        self.scene.nodes[node_id].setSelected(True)

    def module_template(self, name):
        return next(entry for entry in self.window.template["rigModules"] if entry["name"] == name)

    def test_nothing_selected_shows_the_rig(self):
        self.scene.clearSelection()
        edits = {w.text() for w in fields(self.window.inspector, QtWidgets.QLineEdit)}
        self.assertIn("default", edits)
        self.assertIn("hero", edits)

    def test_a_module_shows_its_name_type_side_and_arguments(self):
        self.select("arm_00_L_MOD")
        inspector = self.window.inspector
        self.assertEqual(inspector.shown_id, "arm_00_L_MOD")
        labels = {w.text() for w in fields(inspector, QtWidgets.QLabel)}
        self.assertIn("TwoBoneIk", labels)
        self.assertIn("joints *", labels)
        self.assertIn("ikFkBlend", labels)
        self.assertIn("poleParentDefault", labels)

    def test_an_edit_is_one_undo_step_and_undo_restores_the_fields(self):
        self.select("arm_00_L_MOD")
        self.window.apply_edit("Set ikFkBlend", lambda t: __import__("bmaya.core.rigtemplate.edit", fromlist=["x"]).set_arg(t, module="arm_00_L_MOD", key="ikFkBlend", value=0.0))
        self.assertEqual(self.module_template("arm_00_L_MOD")["moduleArgs"]["ikFkBlend"], 0.0)
        self.assertEqual(self.window.undo_stack.count(), 1)
        self.window.undo_stack.undo()
        self.assertNotIn("ikFkBlend", self.module_template("arm_00_L_MOD")["moduleArgs"])
        self.window.undo_stack.redo()
        self.assertEqual(self.module_template("arm_00_L_MOD")["moduleArgs"]["ikFkBlend"], 0.0)

    def test_typing_in_a_field_edits_the_template(self):
        self.select("arm_00_L_MOD")
        spins = fields(self.window.inspector, QtWidgets.QDoubleSpinBox)
        blend = next(spin for spin in spins if spin.maximum() == 1 and spin.parent().__class__.__name__ == "NumberField")
        blend.setValue(0.25)
        self.assertEqual(self.module_template("arm_00_L_MOD")["moduleArgs"]["ikFkBlend"], 0.25)
        self.assertEqual(self.window.inspector.shown_id, "arm_00_L_MOD")

    def test_a_rename_keeps_position_and_selection_and_the_references(self):
        self.select("clavicle_00_L_MOD")
        position = self.scene.nodes["clavicle_00_L_MOD"].pos()
        name = next(w for w in fields(self.window.inspector, QtWidgets.QLineEdit) if w.text() == "clavicle_00_L_MOD")
        name.setText("collar_00_L_MOD")
        name.editingFinished.emit()
        self.assertIn("collar_00_L_MOD", self.scene.nodes)
        self.assertNotIn("clavicle_00_L_MOD", self.scene.nodes)
        self.assertEqual(self.scene.nodes["collar_00_L_MOD"].pos(), position)
        self.assertEqual(self.module_template("arm_00_L_MOD")["parentStructure"]["start"], "collar_00_L_MOD.end")
        self.assertEqual(self.window.inspector.shown_id, "collar_00_L_MOD")
        self.assertEqual(self.window.scene.graph.problem_count(), 0)
        self.window.undo_stack.undo()
        self.assertIn("clavicle_00_L_MOD", self.scene.nodes)
        self.assertEqual(self.scene.nodes["clavicle_00_L_MOD"].pos(), position)

    def test_a_refused_edit_says_why_and_changes_nothing(self):
        self.select("clavicle_00_L_MOD")
        name = next(w for w in fields(self.window.inspector, QtWidgets.QLineEdit) if w.text() == "clavicle_00_L_MOD")
        name.setText("arm_00_L_MOD")
        name.editingFinished.emit()
        self.assertIn("already used", self.window.message_label.text())
        self.assertEqual(self.window.undo_stack.count(), 0)
        self.assertIn("clavicle_00_L_MOD", self.scene.nodes)

    def test_a_node_with_a_problem_lists_it_in_the_sidebar(self):
        data = copy.deepcopy(base.TEMPLATE)
        data["rigModules"][4]["parentStructure"] = {"start": "nowhere_00_M_MOD.end"}
        self.write(data)
        self.window.load_path(self.path)
        self.select("neck_00_M_MOD")
        texts = [w.text() for w in fields(self.window.inspector, QtWidgets.QLabel)]
        self.assertTrue(any("no module 'nowhere_00_M_MOD'" in text for text in texts), texts)

    def test_a_constraint_shows_its_own_form(self):
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        self.assertEqual(self.window.inspector.shown_id, "shoulderSpace_00_L_CON")
        self.assertIn("shoulderSpace_00_L_CON", [edit.text() for edit in fields(self.window.inspector, QtWidgets.QLineEdit)])

    def test_a_short_window_scrolls_the_page_and_never_squeezes_the_fields(self):
        from bmaya.maya_ui import templatefields
        self.window.resize(1100, 380)
        self.select("arm_00_L_MOD")
        _APP = QtWidgets.QApplication.instance()
        for _pass in range(3):   # a page's layout settles over a few passes of the event loop
            _APP.processEvents()
        page =self.window.inspector.widget()
        self.assertGreaterEqual(page.height(), page.layout().totalMinimumSize().height())
        for joints in fields(self.window.inspector, templatefields.JointList):
            self.assertGreaterEqual(joints.height(), joints.minimumSizeHint().height())

    def test_an_icon_button_never_caps_the_height_of_its_row(self):
        from bmaya.maya_ui import templatefields
        button = templatefields.icon_button("close", "x")
        self.assertEqual(button.maximumHeight(), 16777215)
        self.select("arm_00_L_MOD")
        for chooser in fields(self.window.inspector, templatefields.JointSelector):
            self.assertEqual(chooser.maximumHeight(), 16777215)
            row = chooser.parentWidget()
            self.assertGreaterEqual(row.layout().totalMaximumSize().height(), chooser.usage.sizeHint().height())

    def test_the_x_buttons_are_square_and_every_field_ends_at_the_same_edge(self):
        from bmaya.maya_ui import templatefields
        self.select("arm_00_L_MOD")
        for _pass in range(4):
            QtWidgets.QApplication.instance().processEvents()
        buttons = [b for b in fields(self.window.inspector, templatefields.SquareButton) if b.isVisible()]
        self.assertTrue(buttons)
        for button in buttons:
            self.assertEqual(button.width(), max(templatefields.ICON_BUTTON, button.height()))
        page = self.window.inspector.widget()
        rights = {b.mapTo(page, b.rect().topRight()).x() for b in buttons}
        self.assertEqual(len(rights), 1, rights)

    # ---- phase 3: add, delete, connect -----------------------------------------------------

    def add_action(self, module_type):
        add = next(a for a in self.window.menu_bar.actions() if a.text() == "Add").menu()
        modules = add.actions()[0].menu()
        return next(a for a in modules.actions() if a.text() == module_type)

    def drag(self, source, socket, target, plug, modifiers=None):
        """A drag from a socket to a plug, through the scene's own connect calls (the items call these from the mouse)."""
        out = self.scene.nodes[source].port_pos(True, socket)
        into = self.scene.nodes[target].port_pos(False, plug)
        self.scene.begin_connect(self.scene.nodes[source], True, socket)
        self.scene.update_connect(into)
        self.scene.finish_connect(into, bool(modifiers))
        return out

    def test_adding_a_module_selects_it_in_the_view_and_undo_removes_it(self):
        self.add_action("Aim").trigger()
        self.assertIn("aim_00_M_MOD", self.scene.nodes)
        self.assertEqual(self.module_template("aim_00_M_MOD")["moduleType"], "Aim")
        self.assertEqual(self.window.inspector.shown_id, "aim_00_M_MOD")
        self.assertTrue(self.scene.nodes["aim_00_M_MOD"].isSelected())
        centre = self.view.mapToScene(self.view.viewport().rect().center())
        self.assertLess((self.scene.nodes["aim_00_M_MOD"].pos() - centre).manhattanLength(), 1.0)
        self.window.undo_stack.undo()
        self.assertNotIn("aim_00_M_MOD", self.scene.nodes)

    def test_deleting_a_module_removes_only_it_and_undo_brings_it_back_exactly(self):
        self.select("spine_00_M_MOD")
        before = copy.deepcopy(self.window.template)
        positions = self.scene.current_state().positions
        self.window.delete_selected()   # no scripted answer: asking would raise
        self.assertEqual(self.prompter.asked, [])
        self.assertNotIn("spine_00_M_MOD", self.scene.nodes)
        expected = copy.deepcopy(before)
        del expected["rigModules"][1]
        self.assertEqual(self.window.template, expected)   # the constraint, and the parents that named the spine, are as they were
        self.assertEqual(self.window.inspector.shown_id, "")
        self.assertIn("point at nothing", self.window.message_label.text())
        self.window.undo_stack.undo()
        self.assertEqual(self.window.template, before)
        self.assertEqual(self.scene.current_state().positions, positions)
        self.window.undo_stack.redo()
        self.assertEqual(self.window.template, expected)

    def test_deleting_a_node_moves_no_other_node(self):
        for doomed in ("root_00_M_MOD", "clavicle_00_L_MOD", "arm_00_L_MOD", "neck_00_M_MOD"):   # the first, a middle one, and the last
            self.window.load_path(self.path)
            for name in ("spine_00_M_MOD", "neck_00_M_MOD"):   # positions the author chose, not the auto layout's
                item = self.scene.nodes[name]
                item.setPos(item.x() + 123, item.y() + 45)
            self.scene.drag_finished()
            before = self.scene.current_state().positions
            self.select(doomed)
            self.window.delete_selected()
            after = self.scene.current_state().positions
            self.assertNotIn(doomed, after)
            self.assertEqual(after, {key: value for key, value in before.items() if key != doomed}, doomed)

    def test_deleting_forgets_only_the_deleted_node_in_the_saved_layout(self):
        self.select("neck_00_M_MOD")
        before = self.scene.current_state().positions
        self.window.delete_selected()
        self.window.save_template()
        with open(self.layout.sidecar_path(self.path), encoding="utf-8") as stream:
            saved = json.load(stream)["positions"]
        self.assertNotIn("neck_00_M_MOD", saved)
        self.assertEqual({key: tuple(value) for key, value in saved.items()},
                         {key: (round(x, 1), round(y, 1)) for key, (x, y) in before.items() if key != "neck_00_M_MOD"})

    def test_adding_a_node_after_a_delete_still_lays_out_the_new_node_only(self):
        self.select("neck_00_M_MOD")
        self.window.delete_selected()
        before = self.scene.current_state().positions
        self.add_action("Aim").trigger()
        after = self.scene.current_state().positions
        self.assertEqual({key: value for key, value in after.items() if key != "aim_00_M_MOD"}, before)

    def test_a_missing_position_is_still_laid_out_on_load(self):
        state = self.scene.current_state()
        del state.positions["neck_00_M_MOD"]
        self.scene.load(self.scene.graph, state)
        self.assertIn("neck_00_M_MOD", self.scene.current_state().positions)

    def test_a_constraint_whose_target_module_is_deleted_stays_on_the_layout_marked(self):
        self.select("arm_00_L_MOD")
        self.window.delete_selected()
        self.assertEqual(len(self.window.template["constraints"]), 1)
        graph = self.scene.graph
        self.assertIn("shoulderSpace_00_L_CON", self.scene.pill_for)
        self.assertTrue(any(p.node_id == "shoulderSpace_00_L_CON" and "names no module" in p.message for p in graph.problems))
        self.assertEqual(self.scene.pill_for["shoulderSpace_00_L_CON"].parentItem().node.id, "layout_00_M_MOD")
        self.assertIn("errors", self.window.counts_label.text())
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)   # its sidebar page builds with a target that is not a choice
        self.assertEqual(self.window.inspector.shown_id, "shoulderSpace_00_L_CON")

    def test_every_view_and_check_copes_with_references_to_a_deleted_module(self):
        extra = copy.deepcopy(self.window.template)
        extra["poseSolvers"] = [{"name": "pose_00_L_CON", "targets": ["arm_00_L_MOD.start"], "drivers": [{"source": "spine_00_M_MOD.end"}]}]
        extra["collisions"] = [{"name": "push_00_L_CON", "type": "PushOut", "target": "arm_00_L_MOD.start",
                                "capsule": {"follow": ["Left", "arm"], "radius": 1.0}}]
        extra["remaps"] = [{"name": "remap_00_L_CON", "channels": [{"name": "bend", "source": "arm_00_L_MOD.start.rotateX"}]}]
        extra["rigModules"][4]["matrixParentStructure"] = {"start": "arm_00_L_MOD.end"}
        self.write(extra)
        self.assertTrue(self.window.load_path(self.path))
        self.scene.clearSelection()
        for name in ("clavicle_00_L_MOD", "arm_00_L_MOD"):
            self.scene.nodes[name].setSelected(True)
        self.assertTrue(self.scene.group_selected("limb"))   # a group with a member that is about to go
        grouped = self.window.undo_stack.index()
        self.select("arm_00_L_MOD")
        self.window.delete_selected()
        self.select("spine_00_M_MOD")
        self.window.delete_selected()
        self.assertNotIn("limb", self.scene.groups)   # one member left: no group
        for mode in self.layout.MODES:
            self.scene.set_default_mode(mode)
        self.scene.auto_layout()
        self.window.check_template()
        self.assertIn("problems found", self.window.message_label.text())
        self.window.check_with_rigmodules()
        self.assertIn("RigModules found", self.window.message_label.text())
        for node_id in list(self.scene.graph.nodes):
            self.scene.clearSelection()
            item = self.scene.nodes.get(node_id) or self.scene.pill_for.get(node_id)
            item.setSelected(True)
            self.assertEqual(self.window.inspector.shown_id, "" if node_id == "layout_00_M_MOD" else node_id)
        for node_id in ("neck_00_M_MOD", "clavicle_00_L_MOD"):   # their parents are gone: the edge is not drawn, the node is marked
            self.assertTrue(self.scene.graph.nodes[node_id].errors)
        self.scene.set_edge_options(show_implicit=True, show_constraint_edges=True)
        self.scene.update_edges()
        self.window.undo_stack.setIndex(grouped)   # every step back, the layout and mode changes too
        self.assertEqual(self.window.template, extra)
        self.assertIn("arm_00_L_MOD", self.scene.nodes)
        self.assertIn("spine_00_M_MOD", self.scene.nodes)
        self.assertIn("limb", self.scene.groups)

    def test_a_constraint_pill_is_deleted_alone(self):
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        self.window.delete_selected()
        self.assertEqual(self.window.template["constraints"], [])
        self.assertEqual(len(self.window.template["rigModules"]), 5)

    def test_dragging_from_a_socket_to_a_plug_parents_it(self):
        self.drag("root_00_M_MOD", "end", "neck_00_M_MOD", "start")
        self.assertEqual(self.module_template("neck_00_M_MOD")["parentStructure"]["start"], "root_00_M_MOD.end")
        self.assertIn(("root_00_M_MOD", "neck_00_M_MOD"), self.shown_edges("dag"))
        self.window.undo_stack.undo()
        self.assertEqual(self.module_template("neck_00_M_MOD")["parentStructure"]["start"], "spine_00_M_MOD.end")

    def test_a_drop_on_a_node_s_body_offers_every_port_including_the_ones_not_drawn(self):
        asked = []
        self.scene.port_chooser = lambda names, title: (asked.append((names, title)), "bind_1")[1]
        body = self.scene.nodes["spine_00_M_MOD"].mapToScene(__import__("PySide6.QtCore", fromlist=["x"]).QPointF(30, 10))   # the title bar, not a port
        self.scene.begin_connect(self.scene.nodes["neck_00_M_MOD"], False, "start")   # from a plug, so the menu lists sockets
        self.scene.finish_connect(body, True)
        names, title = asked[0]
        self.assertIn("bind_1", names)
        self.assertIn("index_1", names)
        self.assertEqual(title, "Socket of spine_00_M_MOD")
        self.assertEqual(self.module_template("neck_00_M_MOD")["matrixParentStructure"], {"start": "spine_00_M_MOD.bind_1"})

    def test_cancelling_the_port_menu_connects_nothing(self):
        self.scene.port_chooser = lambda names, title: None
        body = self.scene.nodes["spine_00_M_MOD"].mapToScene(__import__("PySide6.QtCore", fromlist=["x"]).QPointF(30, 10))
        self.scene.begin_connect(self.scene.nodes["neck_00_M_MOD"], False, "start")
        self.scene.finish_connect(body, False)
        self.assertEqual(self.window.undo_stack.count(), 0)

    def test_enter_in_the_add_parent_row_adds_the_parent(self):
        self.select("neck_00_M_MOD")
        edits = fields(self.window.inspector, QtWidgets.QLineEdit)
        plug = next(e for e in edits if e.placeholderText() == "plug")   # the add row of the DAG parents
        ref = edits[edits.index(plug) + 1]
        plug.setText("end")
        ref.setText("spine_00_M_MOD.bind_0")
        ref.returnPressed.emit()
        self.assertEqual(self.module_template("neck_00_M_MOD")["parentStructure"]["end"], "spine_00_M_MOD.bind_0")

    def test_a_real_mouse_drag_from_a_socket_to_a_plug_connects(self):
        from PySide6 import QtCore, QtTest
        self.view.frame(False)
        QtWidgets.QApplication.instance().processEvents()
        source = self.scene.nodes["root_00_M_MOD"].port_pos(True, "end") - QtCore.QPointF(6, 0)   # just inside the node's edge
        target = self.scene.nodes["neck_00_M_MOD"].port_pos(False, "start") + QtCore.QPointF(6, 0)
        before = self.scene.nodes["root_00_M_MOD"].pos()
        viewport = self.view.viewport()
        start, end = self.view.mapFromScene(source), self.view.mapFromScene(target)
        QtTest.QTest.mousePress(viewport, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, start)
        QtTest.QTest.mouseMove(viewport, end)
        QtTest.QTest.mouseRelease(viewport, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, end)
        self.assertEqual(self.module_template("neck_00_M_MOD")["parentStructure"]["start"], "root_00_M_MOD.end")
        self.assertEqual(self.scene.nodes["root_00_M_MOD"].pos(), before)   # the drag connected and did not move the node

    def test_shift_makes_the_connection_a_matrix_parent(self):
        self.drag("root_00_M_MOD", "end", "neck_00_M_MOD", "start", modifiers=True)
        self.assertEqual(self.module_template("neck_00_M_MOD")["matrixParentStructure"], {"start": "root_00_M_MOD.end"})
        self.assertNotIn("start", self.module_template("neck_00_M_MOD").get("parentStructure", {}))

    def test_a_connection_that_would_make_a_loop_is_refused(self):
        self.drag("arm_00_L_MOD", "end", "spine_00_M_MOD", "start")
        self.assertIn("its own parent", self.window.message_label.text())
        self.assertEqual(self.window.undo_stack.count(), 0)

    def test_a_drop_that_is_not_on_a_port_says_what_to_do(self):
        self.scene.begin_connect(self.scene.nodes["root_00_M_MOD"], True, "end")
        self.scene.finish_connect(self.scene.nodes["root_00_M_MOD"].scenePos() + __import__("PySide6.QtCore", fromlist=["x"]).QPointF(5000, 5000), False)
        self.assertIn("Drop on", self.window.message_label.text())

    def test_a_selected_connection_is_disconnected_with_delete(self):
        edge = next(e for e in self.scene.edges if e.edge.target == "neck_00_M_MOD" and e.edge.kind == "dag")
        self.scene.clearSelection()
        edge.setSelected(True)
        self.window.delete_selected()
        self.assertNotIn("parentStructure", self.module_template("neck_00_M_MOD"))
        self.assertEqual(len(self.scene.nodes), 6)

    def test_a_new_module_offers_its_ports_to_connect(self):
        self.add_action("TwoBoneIk").trigger()
        node = self.scene.graph.nodes["twoBoneIk_00_M_MOD"]
        from bmaya.maya_ui.graphview import items
        self.assertEqual(node.plug_choices[:3], ["start", "ik", "pole"])
        self.scene.set_default_mode("full")   # full mode draws every port the module can be connected through
        self.assertEqual(items.shown_ports(self.scene.graph.nodes["twoBoneIk_00_M_MOD"], "full")[0][:3], ["start", "ik", "pole"])
        self.assertEqual(items.shown_ports(self.scene.graph.nodes["twoBoneIk_00_M_MOD"], "partial")[0], [])
        self.assertEqual(items.shown_ports(self.scene.graph.nodes["twoBoneIk_00_M_MOD"], "minimal"), ([], []))
        self.drag("spine_00_M_MOD", "end", "twoBoneIk_00_M_MOD", "start")
        self.assertEqual(self.module_template("twoBoneIk_00_M_MOD")["parentStructure"], {"start": "spine_00_M_MOD.end"})

    def test_node_rows_grow_with_the_font_so_text_is_never_cut_off(self):
        """On a 200% display the font is twice as tall while scene units stay pixels: every row has to follow the font."""
        from PySide6 import QtGui
        from bmaya.maya_ui import theme
        from bmaya.maya_ui.graphview import items
        original = theme.FONT_SIZE_PT
        self.addCleanup(lambda: (setattr(theme, "FONT_SIZE_PT", original), items.rescale()))
        for points in (9, 18, 27):
            theme.FONT_SIZE_PT = points
            scale = items.rescale()
            height = QtGui.QFontMetricsF(items.node_font()).height()
            for name in ("ROW_H", "SUMMARY_H", "HEADER_H", "PILL_H"):
                self.assertGreaterEqual(getattr(items, name), height * 0.95, f"{name} at {points} pt")
            self.assertGreaterEqual(scale, 1.0)
        self.scene.set_default_mode("full")
        self.window.scene.load(self.scene.graph, self.scene.current_state())
        node = self.scene.graph.nodes["arm_00_L_MOD"]
        width, body = items.box_size(node, "full")
        widest = max(items.text_width(line) for line in node.summary)
        self.assertGreaterEqual(width, widest)   # measured with the font it is drawn with
        self.assertGreaterEqual(body, items.HEADER_H + (len(node.plug_choices) + len(node.summary)) * items.SUMMARY_H)

    def test_the_shape_is_a_combo_and_the_default_is_left_out_of_the_template(self):
        self.select("arm_00_L_MOD")
        combo = next(c for c in fields(self.window.inspector, QtWidgets.QComboBox) if c.findText("Sphere") >= 0)
        self.assertEqual(combo.currentText(), "Box")
        combo.setCurrentText("Sphere")
        combo.committed.emit(combo.currentText())
        self.assertEqual(self.module_template("arm_00_L_MOD")["shapeType"], "Sphere")
        combo.setCurrentText("Box")
        combo.committed.emit(combo.currentText())
        self.assertNotIn("shapeType", self.module_template("arm_00_L_MOD"))

    def test_save_template_writes_the_edit_and_the_layout(self):
        self.window.apply_edit("Set author", lambda t: t.__setitem__("rigAuthor", "someone"))
        self.assertFalse(self.window.undo_stack.isClean())
        self.assertTrue(self.window.save_template())
        self.assertTrue(self.window.undo_stack.isClean())
        with open(self.path, encoding="utf-8") as stream:
            saved = json.load(stream)
        self.assertEqual(saved["rigAuthor"], "someone")
        self.assertEqual(saved["rigModules"], base.TEMPLATE["rigModules"])
        self.assertTrue(os.path.isfile(self.layout.sidecar_path(self.path)))

    def test_save_as_writes_another_file_and_switches_to_it(self):
        other = os.path.join(self.folder.name, "other.json")
        self.prompter.queue_file(other) if hasattr(self.prompter, "queue_file") else None
        self.assertTrue(self.window.save_template(other))
        self.assertEqual(self.window.path, other)
        self.assertTrue(os.path.isfile(other))


if __name__ == "__main__":
    unittest.main()
