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

    def test_a_constraint_is_shown_read_only(self):
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        self.assertEqual(self.window.inspector.shown_id, "shoulderSpace_00_L_CON")
        self.assertEqual(fields(self.window.inspector, QtWidgets.QLineEdit), [])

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

    def test_the_shape_is_a_combo_and_the_default_is_left_out_of_the_template(self):
        self.select("arm_00_L_MOD")
        combo = next(c for c in fields(self.window.inspector, QtWidgets.QComboBox) if c.findText("Sphere") >= 0)
        self.assertEqual(combo.currentText(), "Box")
        combo.setCurrentText("Sphere")
        combo.activated.emit(combo.currentIndex())
        self.assertEqual(self.module_template("arm_00_L_MOD")["shapeType"], "Sphere")
        combo.setCurrentText("Box")
        combo.activated.emit(combo.currentIndex())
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
