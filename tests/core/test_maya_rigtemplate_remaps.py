"""Remaps and the ramp in the Rig Template Editor: the curve functions, the edit functions, what the graph says about a remap, the ramp
field, and the sidebar form with the Add menu, offscreen in mayapy. The look is checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_remaps.py"
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maya_rigtemplate_editor_view as base
from test_maya_rigtemplate_editor_view import setUpModule  # noqa: F401  (unittest runs it)

from bmaya.core.rigtemplate import edit, graph as rig_graph, ramp

try:
    from PySide6 import QtCore, QtTest, QtWidgets
except ImportError:
    QtWidgets = None


def remap(template, name="remap_00_M_CON"):
    return next(entry for entry in template["remaps"] if entry["name"] == name)


class RampTest(unittest.TestCase):
    def test_check_says_what_is_wrong(self):
        self.assertIsNone(ramp.check([[0, 0], [0.5, 0.2], [1, 1]]))
        self.assertIn("2 to 32", ramp.check([[0, 0]]))
        self.assertIn("2 to 32", ramp.check([[i / 40, 0] for i in range(33)]))
        self.assertIn("strictly", ramp.check([[0, 0], [0.5, 1], [0.5, 2]]))
        self.assertIn("0 to 1", ramp.check([[0, 0], [1.5, 1]]))
        self.assertIn("finite", ramp.check([[0, 0], [1, float("nan")]]))
        self.assertIn("pairs", ramp.check("curve"))

    def test_the_curve_holds_its_ends_and_each_interpolation_shapes_a_segment(self):
        points = [[0.2, 1.0], [0.6, 3.0]]
        self.assertEqual(ramp.evaluate(points, "linear", 0.0), 1.0)    # before the first point
        self.assertEqual(ramp.evaluate(points, "linear", 1.0), 3.0)    # after the last
        self.assertAlmostEqual(ramp.evaluate(points, "linear", 0.4), 2.0)
        self.assertEqual(ramp.evaluate(points, "step", 0.5), 1.0)
        self.assertAlmostEqual(ramp.evaluate(points, "smooth", 0.4), 2.0)   # the cosine ease is half way at half way
        self.assertLess(ramp.evaluate(points, "smooth", 0.3), ramp.evaluate(points, "linear", 0.3))
        self.assertAlmostEqual(ramp.evaluate(points, "spline", 0.2), 1.0)
        self.assertAlmostEqual(ramp.evaluate(points, "spline", 0.6), 3.0)

    def test_a_spline_overshoots_where_the_points_ask_it_to(self):
        points = [[0.0, 0.0], [0.4, 1.0], [0.6, 1.0], [1.0, 0.0]]
        self.assertGreater(max(ramp.evaluate(points, "spline", x / 100) for x in range(101)), 1.0)
        self.assertLessEqual(max(ramp.evaluate(points, "linear", x / 100) for x in range(101)), 1.0)

    def test_points_are_inserted_in_order_moved_between_their_neighbours_and_kept_to_the_least(self):
        points, index = ramp.insert_point([[0, 0], [1, 1]], 0.5, 0.2)
        self.assertEqual((points, index), ([[0, 0], [0.5, 0.2], [1, 1]], 1))
        moved = ramp.move_point(points, 1, 2.0, 5.0)   # past the last point: stops a GAP short of it
        self.assertAlmostEqual(moved[1][0], 1 - ramp.GAP)
        self.assertEqual(moved[1][1], 5.0)
        self.assertIsNone(ramp.check(moved))
        self.assertEqual(ramp.remove_point([[0, 0], [1, 1]], 0), [[0, 0], [1, 1]])   # two points are the least
        self.assertEqual(len(ramp.remove_point(points, 1)), 2)

    def test_a_full_curve_takes_no_more_points(self):
        full = [[i / 31, 0.0] for i in range(32)]
        points, _index = ramp.insert_point(full, 0.011, 0.5)
        self.assertEqual(len(points), 32)


class RemapEditTest(unittest.TestCase):
    def template(self):
        return copy.deepcopy(base.TEMPLATE)

    def test_a_new_remap_has_one_channel(self):
        template = self.template()
        name = edit.add_remap(template)
        self.assertEqual(remap(template, name), {"name": "remap_00_M_CON", "channels": [{"name": "channel0"}]})
        self.assertNotEqual(edit.add_remap(template), name)

    def test_channels_are_replaced_with_unset_keys_left_out_and_unknown_keys_kept(self):
        template = self.template()
        name = edit.add_remap(template)
        edit.set_remap_channels(template, name, [{"name": "blink", "source": "a_00_M_CTRL.translateY", "inMin": None, "future": 3},
                                                 {"name": "drive", "interp": "smooth"}])
        self.assertEqual(remap(template, name)["channels"], [{"name": "blink", "source": "a_00_M_CTRL.translateY", "future": 3},
                                                            {"name": "drive", "interp": "smooth"}])

    def test_a_bad_channel_list_is_refused_and_leaves_the_remap_alone(self):
        template = self.template()
        name = edit.add_remap(template)
        before = copy.deepcopy(template)
        for bad in ([], [{"name": ""}], [{"name": "1abc"}], [{"name": "a"}, {"name": "a"}], ["a"]):
            with self.assertRaises(edit.EditError):
                edit.set_remap_channels(template, name, bad)
        self.assertEqual(template, before)


class RemapGraphTest(unittest.TestCase):
    def build(self, channel):
        template = copy.deepcopy(base.TEMPLATE)
        name = edit.add_remap(template)
        remap(template, name)["channels"] = [channel]
        return rig_graph.build_graph(template).nodes[name].errors

    def test_a_default_remap_has_no_problems(self):
        self.assertEqual(self.build({"name": "channel0"}), [])

    def test_a_good_channel_has_no_problems(self):
        good = {"name": "blink", "source": "a_00_M_CTRL.translateY", "connectTo": "b_00_M_CTRL.translateY", "inMin": 0, "inMax": 2,
                "outMin": 0, "outMax": 10, "interp": "spline", "clamp": False, "curve": [[0, 0], [0.5, 0.2], [1, 1]]}
        self.assertEqual(self.build(good), [])

    def test_each_rule_of_a_channel_is_reported(self):
        errors = " ".join(self.build({"name": "1bad", "inMin": 1, "inMax": 1, "outMax": float("inf"), "interp": "cubic", "clamp": "yes",
                                      "curve": [[0, 0]], "source": "nodot", "connectTo": ".x"}))
        for word in ("needs a name", "must differ", "outMax must be a finite number", "interp must be", "clamp is true or false",
                     "2 to 32", "source is written", "connectTo is written"):
            self.assertIn(word, errors)

    def test_a_remap_with_no_channels_and_a_bad_name_are_reported(self):
        template = copy.deepcopy(base.TEMPLATE)
        template["remaps"] = [{"name": "lid", "channels": []}]
        errors = rig_graph.build_graph(template).nodes["lid"].errors
        self.assertTrue(any("must follow" in error for error in errors))
        self.assertIn("It has no channels.", errors)


@unittest.skipIf(QtWidgets is None, "PySide6 is not installed")
class RampFieldTest(unittest.TestCase):
    def make(self, points=None):
        from bmaya.maya_ui import rampfield
        field = rampfield.RampField()
        field.resize(300, 200)
        field.show()
        QtWidgets.QApplication.instance().processEvents()
        field.set_value(points)
        self.addCleanup(field.deleteLater)
        return field

    def click(self, field, position, button=QtCore.Qt.MouseButton.LeftButton, to=None):
        canvas = field.canvas
        start = canvas.to_pixel(*position).toPoint()
        QtTest.QTest.mousePress(canvas, button, QtCore.Qt.KeyboardModifier.NoModifier, start)
        if to is not None:
            QtTest.QTest.mouseMove(canvas, canvas.to_pixel(*to).toPoint())
        QtTest.QTest.mouseRelease(canvas, button, QtCore.Qt.KeyboardModifier.NoModifier, canvas.to_pixel(*(to or position)).toPoint())

    def test_it_shows_the_default_curve_and_the_curve_it_is_given(self):
        self.assertEqual(self.make().value(), [[0.0, 0.0], [1.0, 1.0]])
        self.assertEqual(self.make([[0, 0], [0.5, 0.2], [1, 1]]).value(), [[0.0, 0.0], [0.5, 0.2], [1.0, 1.0]])
        self.assertEqual(self.make([[0, 0]]).value(), [[0.0, 0.0], [1.0, 1.0]])   # an invalid curve shows the default and is not edited

    def test_clicking_empty_space_adds_a_point_once_and_says_so_when_the_edit_ends(self):
        field = self.make()
        seen = []
        field.changed.connect(seen.append)
        self.click(field, (0.5, 0.8))
        self.assertEqual(len(field.value()), 3)
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(field.value()[1][0], 0.5, places=1)

    def test_dragging_a_point_moves_it_and_one_drag_is_one_change(self):
        field = self.make([[0, 0], [0.5, 0.5], [1, 1]])
        seen = []
        field.changed.connect(seen.append)
        self.click(field, (0.5, 0.5), to=(0.7, 0.9))
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(field.value()[1][0], 0.7, places=1)
        self.assertAlmostEqual(field.value()[1][1], 0.9, places=1)
        self.assertEqual(len(field.value()), 3)

    def test_right_click_and_delete_remove_a_point_but_never_the_last_two(self):
        field = self.make([[0, 0], [0.5, 0.5], [1, 1]])
        self.click(field, (0.5, 0.5), button=QtCore.Qt.MouseButton.RightButton)
        self.assertEqual(len(field.value()), 2)
        self.click(field, (0.0, 0.0), button=QtCore.Qt.MouseButton.RightButton)
        self.assertEqual(len(field.value()), 2)
        field.set_value([[0, 0], [0.5, 0.5], [1, 1]])
        field.canvas.select(1)
        QtTest.QTest.keyClick(field.canvas, QtCore.Qt.Key.Key_Delete)
        self.assertEqual(field.value(), [[0.0, 0.0], [1.0, 1.0]])

    def test_the_fields_under_the_graph_edit_the_selected_point(self):
        field = self.make([[0, 0], [0.5, 0.5], [1, 1]])
        field.canvas.select(1)
        seen = []
        field.changed.connect(seen.append)
        field.value_box.setValue(1.7)   # an overshoot is allowed
        field.position.setValue(0.4)
        self.assertEqual(field.value()[1], [0.4, 1.7])
        self.assertEqual(len(seen), 2)

    def test_it_draws_without_error(self):
        field = self.make([[0, 0], [0.3, 1.4], [1, 1]])
        field.set_interp("spline")
        self.assertFalse(field.grab().isNull())


@unittest.skipIf(QtWidgets is None, "PySide6 is not installed")
class RemapFormTest(unittest.TestCase):
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write
    shown_edges = base.EditorTest.shown_edges

    def test_add_remap_places_selects_and_shows_its_channel(self):
        from bmaya.maya_ui import remapfields
        self.window.add_remap()
        self.assertEqual(self.window.inspector.shown_id, "remap_00_M_CON")
        self.assertTrue(self.scene.nodes["remap_00_M_CON"].isSelected())
        editors = self.window.inspector.widget().findChildren(remapfields.ChannelEditor)
        self.assertEqual([editor.name.value() for editor in editors], ["channel0"])
        self.window.undo_stack.undo()
        self.assertNotIn("remaps", self.window.template)

    def test_typing_in_a_channel_writes_only_what_differs_from_the_defaults(self):
        from bmaya.maya_ui import remapfields
        self.window.add_remap()
        editor = self.window.inspector.widget().findChildren(remapfields.ChannelEditor)[0]
        editor.source.set_value("a_00_M_CTRL.translateY")
        editor.source.changed.emit("a_00_M_CTRL.translateY")
        editor.in_max.spin.setValue(2.0)
        editor.interp.setCurrentText("smooth")
        editor.interp.activated.emit(editor.interp.currentIndex())
        self.assertEqual(remap(self.window.template)["channels"], [{"name": "channel0", "source": "a_00_M_CTRL.translateY", "inMax": 2.0, "interp": "smooth"}])
        editor.clamp.setChecked(False)
        self.assertIs(remap(self.window.template)["channels"][0]["clamp"], False)
        self.assertEqual(self.window.inspector.shown_id, "remap_00_M_CON")   # the page was kept while typing

    def test_editing_the_curve_writes_it_and_the_default_curve_is_left_out(self):
        from bmaya.maya_ui import remapfields
        self.window.add_remap()
        editor = self.window.inspector.widget().findChildren(remapfields.ChannelEditor)[0]
        editor.curve.canvas.select(1)
        editor.curve.value_box.setValue(0.5)
        self.assertEqual(remap(self.window.template)["channels"][0]["curve"], [[0.0, 0.0], [1.0, 0.5]])
        editor.curve.value_box.setValue(1.0)
        self.assertNotIn("curve", remap(self.window.template)["channels"][0])

    def test_channels_are_added_at_the_end_with_the_next_free_name_and_the_last_cannot_go(self):
        from bmaya.maya_ui import remapfields
        self.window.add_remap()
        channels = self.window.inspector.widget().findChildren(remapfields.ChannelList)[0]
        channels.add_button.click()
        self.assertEqual([channel["name"] for channel in remap(self.window.template)["channels"]], ["channel0", "channel1"])
        channels._remove_clicked(channels._rows[0][0])
        self.assertEqual([channel["name"] for channel in remap(self.window.template)["channels"]], ["channel1"])
        channels._remove_clicked(channels._rows[0][0])   # the last one stays
        self.assertEqual(len(remap(self.window.template)["channels"]), 1)

    def test_an_existing_remaps_unknown_keys_survive_an_edit(self):
        from bmaya.maya_ui import remapfields
        self.window.add_remap()
        self.window.apply_edit("Seed", lambda template: edit.set_remap_channels(template, "remap_00_M_CON", [{"name": "x", "future": 1}]))
        self.window.undo_stack.undo()
        self.window.undo_stack.redo()
        self.scene.clearSelection()
        self.scene.nodes["remap_00_M_CON"].setSelected(True)
        editor = self.window.inspector.widget().findChildren(remapfields.ChannelEditor)[0]
        editor.source.set_value("a_00_M_CTRL.translateX")
        editor.source.changed.emit("a_00_M_CTRL.translateX")
        self.assertEqual(remap(self.window.template)["channels"], [{"name": "x", "source": "a_00_M_CTRL.translateX", "future": 1}])

    def test_a_remap_is_deleted_like_any_node(self):
        self.window.add_remap()
        self.window.delete_selected()
        self.assertEqual(self.window.template.get("remaps"), [])


if __name__ == "__main__":
    unittest.main()
