"""Collisions (push outs) in the Rig Template Editor: the edit functions, what the graph says about one, and the sidebar form with the Add
menu, offscreen in mayapy. The look is checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_collisions.py"
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maya_rigtemplate_editor_view as base
from test_maya_rigtemplate_editor_view import setUpModule  # noqa: F401  (unittest runs it)

from bmaya.core.rigtemplate import edit, graph as rig_graph

try:
    from PySide6 import QtWidgets
except ImportError:
    QtWidgets = None


def collision(template, name):
    return next(entry for entry in template["collisions"] if entry["name"] == name)


def complete(template, name):
    """Gives the new push out a target and a joint to follow."""
    edit.set_collision_target(template, name, "neck_00_M_MOD.start")
    edit.set_capsule(template, name, "follow", ["Center", "j_00"])


class CollisionEditTest(unittest.TestCase):
    def template(self):
        return copy.deepcopy(base.TEMPLATE)

    def test_a_new_push_out_is_a_sphere_that_follows_nothing_yet(self):
        template = self.template()
        name = edit.add_collision(template)
        self.assertEqual(name, "push_00_M_CON")
        self.assertEqual(collision(template, name), {"name": name, "type": "PushOut", "capsule": {"follow": ["Center", ""], "radius": 1.0}})
        self.assertNotEqual(edit.add_collision(template), name)

    def test_the_target_needs_a_plug_and_an_empty_one_removes_it(self):
        template = self.template()
        name = edit.add_collision(template)
        edit.set_collision_target(template, name, "neck_00_M_MOD.start")
        self.assertEqual(collision(template, name)["target"], "neck_00_M_MOD.start")
        with self.assertRaises(edit.EditError):
            edit.set_collision_target(template, name, "neck_00_M_MOD")
        edit.set_collision_target(template, name, "")
        self.assertNotIn("target", collision(template, name))

    def test_capsule_keys_are_set_and_removed(self):
        template = self.template()
        name = edit.add_collision(template)
        edit.set_capsule(template, name, "halfLength", 2.5)
        self.assertEqual(collision(template, name)["capsule"]["halfLength"], 2.5)
        edit.set_capsule(template, name, "halfLength", None)
        self.assertNotIn("halfLength", collision(template, name)["capsule"])
        with self.assertRaises(edit.EditError):
            edit.set_capsule(template, name, "margin", 1)

    def test_the_offset_is_left_out_when_nothing_is_set(self):
        template = self.template()
        name = edit.add_collision(template)
        edit.set_capsule_offset(template, name, "translate", [0, 0.5, 0])
        edit.set_capsule_offset(template, name, "rotate", [0, 0, 90])
        self.assertEqual(collision(template, name)["capsule"]["offset"], {"translate": [0.0, 0.5, 0.0], "rotate": [0.0, 0.0, 90.0]})
        edit.set_capsule_offset(template, name, "translate", None)
        edit.set_capsule_offset(template, name, "rotate", None)
        self.assertNotIn("offset", collision(template, name)["capsule"])

    def test_a_push_out_is_renamed_with_the_other_kinds_names_kept_unique(self):
        template = self.template()
        name = edit.add_collision(template)
        edit.rename_entry(template, "collisions", name, "collarPush_00_L_CON")
        self.assertEqual(template["collisions"][0]["name"], "collarPush_00_L_CON")
        with self.assertRaises(edit.EditError):
            edit.rename_entry(template, "collisions", "collarPush_00_L_CON", "shoulderSpace_00_L_CON")


class CollisionGraphTest(unittest.TestCase):
    def build(self, finish=True):
        template = copy.deepcopy(base.TEMPLATE)
        name = edit.add_collision(template)
        if finish:
            complete(template, name)
        return rig_graph.build_graph(template), name, template

    def test_a_new_push_out_says_what_it_lacks(self):
        graph, name, _template = self.build(finish=False)
        self.assertEqual(graph.nodes[name].kind, rig_graph.COLLISION)
        self.assertIn("It has no target.", graph.nodes[name].errors)
        self.assertIn("The capsule follows no joint: give a side and a usage.", graph.nodes[name].errors)

    def test_a_finished_push_out_has_no_problems(self):
        graph, name, _template = self.build()
        self.assertEqual(graph.nodes[name].errors, [])
        self.assertEqual(graph.nodes[name].targets, ["neck_00_M_MOD.start"])

    def test_a_bad_radius_a_missing_module_and_a_second_push_out_on_the_plug_are_reported(self):
        graph, name, template = self.build()
        collision(template, name)["capsule"]["radius"] = 0
        second = edit.add_collision(template)
        complete(template, second)
        edit.set_collision_target(template, "push_00_M_CON", "nowhere_00_M_MOD.start")
        graph = rig_graph.build_graph(template)
        self.assertIn("The capsule's radius must be above 0.", graph.nodes["push_00_M_CON"].errors)
        self.assertTrue(any("names no module" in error for error in graph.nodes["push_00_M_CON"].errors))
        edit.set_collision_target(template, "push_00_M_CON", "neck_00_M_MOD.start")
        graph = rig_graph.build_graph(template)
        self.assertTrue(any("Another push out already targets" in error for error in graph.nodes["push_01_M_CON"].errors))

    def test_a_badly_named_push_out_is_reported(self):
        graph, name, template = self.build()
        edit.rename_entry(template, "collisions", name, "pushOut")
        self.assertTrue(any("must follow" in error for error in rig_graph.build_graph(template).nodes["pushOut"].errors))


@unittest.skipIf(QtWidgets is None, "PySide6 is not installed")
class CollisionFormTest(unittest.TestCase):
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write
    shown_edges = base.EditorTest.shown_edges

    def push_out(self):
        return collision(self.window.template, "push_00_M_CON")

    def test_add_push_out_places_selects_and_shows_its_form(self):
        self.window.add_collision()
        self.assertEqual(self.window.inspector.shown_id, "push_00_M_CON")
        self.assertIn("push_00_M_CON", self.scene.nodes)
        self.assertTrue(self.scene.nodes["push_00_M_CON"].isSelected())
        self.window.undo_stack.undo()
        self.assertNotIn("collisions", self.window.template)

    def test_the_add_menu_entry_is_enabled(self):
        add = next(a for a in self.window.menu_bar.actions() if a.text() == "Add").menu()
        menu = next(a for a in add.actions() if a.text() == "Collisions").menu()
        self.assertEqual([a.text() for a in menu.actions()], ["Push Out"])
        self.assertTrue(menu.actions()[0].isEnabled())

    def test_typing_in_the_form_writes_the_target_numbers_and_capsule(self):
        from bmaya.maya_ui import filtercombo, templatefields
        self.window.add_collision()
        inspector = self.window.inspector
        target = next(c for c in inspector.widget().findChildren(filtercombo.FilterCombo) if c.lineEdit().placeholderText() == "module.childPlug")
        target.set_value("neck_00_M_MOD.start")
        target.committed.emit("neck_00_M_MOD.start")
        self.assertEqual(self.push_out()["target"], "neck_00_M_MOD.start")
        self.assertEqual(self.window.inspector.shown_id, "push_00_M_CON")
        fields = inspector.widget().findChildren(templatefields.NumberField)
        by_tip = {field.toolTip(): field for field in fields}
        by_tip["The most the control is moved."].spin.setValue(3.0)
        self.assertEqual(self.push_out()["maxPush"], 3.0)
        by_tip["The capsule's radius, above 0."].spin.setValue(2.5)
        self.assertEqual(self.push_out()["capsule"]["radius"], 2.5)
        joint = inspector.widget().findChildren(templatefields.JointSelector)[0]
        joint.usage.setText("j_00")
        joint.usage.editingFinished.emit()
        self.assertEqual(self.push_out()["capsule"]["follow"], ["Center", "j_00"])
        vectors = inspector.widget().findChildren(templatefields.VectorField)
        vectors[0].spins[1].setValue(0.5)
        self.assertEqual(self.push_out()["capsule"]["offset"], {"translate": [0.0, 0.5, 0.0]})
        vectors[0].reset_button.click()
        self.assertNotIn("offset", self.push_out()["capsule"])

    def test_a_push_out_is_deleted_like_any_node(self):
        self.window.add_collision()
        self.window.delete_selected()
        self.assertEqual(self.window.template.get("collisions"), [])


if __name__ == "__main__":
    unittest.main()
