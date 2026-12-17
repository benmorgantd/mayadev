"""Rig Template Editor feedback round 6: the header follows an opened file, typing in a number field, room around a list's separators,
a new constraint on the selected module, the ports a module has only with an argument on, and the marks that say what a port is for.
Offscreen in mayapy; the look is checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_feedback.py"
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

from bmaya.core.rigtemplate import edit, graph as rig_graph, schema

try:
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
except ImportError:
    QtWidgets = None


class TwoAssetSource(base.FakeSource):
    """Two assets with a rig each; each template is a file of its own."""

    def __init__(self, paths):
        super().__init__("")
        self.paths = paths

    def asset_ids(self):
        return list(self.paths)

    def rigs(self, asset_id):
        return list(self.paths[asset_id])

    def template_path(self, asset_id, rig):
        return self.paths[asset_id][rig]


class EditorFixture(unittest.TestCase):
    """The window of the editor tests with a template on disk, without their tests (a subclass would run them all again)."""
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write


class HeaderFollowsFileTest(EditorFixture):
    def setUp(self):
        super().setUp()
        self.other = os.path.join(self.folder.name, "other.json")
        with open(self.other, "w", encoding="utf-8") as stream:
            json.dump(base.TEMPLATE, stream)
        self.window.source = TwoAssetSource({"game\\a\\hero": {"default": self.path}, "game\\a\\villain": {"default": "x", "alt": self.other}})
        self.window.refresh_assets()

    def test_opening_a_file_sets_the_asset_and_the_rig_to_its_owner(self):
        self.assertTrue(self.window.load_path(self.other))
        self.assertEqual(self.window.asset_combo.value(), "game\\a\\villain")
        self.assertEqual(self.window.rig_combo.currentText(), "alt")
        self.assertEqual([self.window.rig_combo.itemText(i) for i in range(self.window.rig_combo.count())], ["default", "alt"])
        self.assertEqual(self.window.path, self.other)   # the file was loaded once, by the open

    def test_opening_the_first_asset_again_follows_back(self):
        self.window.load_path(self.other)
        self.window.load_path(self.path)
        self.assertEqual((self.window.asset_combo.value(), self.window.rig_combo.currentText()), ("game\\a\\hero", "default"))

    def test_a_file_no_asset_owns_leaves_the_header_alone(self):
        self.window.load_path(self.other)
        loose = os.path.join(self.folder.name, "loose.json")
        with open(loose, "w", encoding="utf-8") as stream:
            json.dump(base.TEMPLATE, stream)
        self.assertTrue(self.window.load_path(loose))
        self.assertEqual((self.window.asset_combo.value(), self.window.rig_combo.currentText()), ("game\\a\\villain", "alt"))

    def test_following_does_not_load_the_rig_again(self):
        loads = []
        original = self.window.load_path
        self.window.load_path = lambda *args, **kwargs: (loads.append(args), original(*args, **kwargs))[1]
        self.window.load_path(self.other)
        self.assertEqual(len(loads), 1)


class NumberFieldTypingTest(unittest.TestCase):
    def setUp(self):
        from bmaya.maya_ui import templatefields
        self.fields = templatefields
        self.row = templatefields.DriverRow(["spine_00_M_MOD.end"])
        self.row.show()
        self.addCleanup(self.row.deleteLater)
        self.seen = []
        self.row.changed.connect(self.seen.append)

    def type_into_weight(self, text, key=QtCore.Qt.Key.Key_Return):
        spin = self.row.weight.spin
        spin.lineEdit().selectAll()   # what a click does since the box selects its number
        QtTest.QTest.keyClicks(spin.lineEdit(), text)
        QtTest.QTest.keyClick(spin.lineEdit(), key)

    def test_dot_five_and_enter_is_a_half(self):
        self.type_into_weight(".5")
        self.assertEqual(self.row.weight.value(), 0.5)
        self.assertEqual(self.row.value()["weight"], 0.5)
        self.assertTrue(self.seen)

    def test_typing_replaces_the_old_number(self):
        self.row.weight.set_value(0.75)
        self.type_into_weight("1")
        self.assertEqual(self.row.weight.value(), 1.0)

    def test_leaving_the_field_commits(self):
        spin = self.row.weight.spin
        spin.lineEdit().selectAll()
        QtTest.QTest.keyClicks(spin.lineEdit(), ".25")
        spin.clearFocus()
        spin.interpretText()   # what losing the focus does
        self.assertEqual(self.row.weight.value(), 0.25)

    def test_the_value_text_reads_a_bare_point_and_ignores_the_prefix(self):
        spin = self.row.weight.spin
        self.assertEqual(spin.valueFromText("weight .5"), 0.5)
        self.assertEqual(spin.valueFromText("weight 0.125"), 0.125)

    def test_the_box_selects_its_number_when_it_gets_the_focus(self):
        spin = self.row.weight.spin
        spin.setFocus()
        QtWidgets.QApplication.processEvents()
        if not spin.hasFocus():
            self.skipTest("offscreen platform gave no focus")
        QtTest.QTest.qWait(20)
        self.assertTrue(spin.lineEdit().hasSelectedText())
        self.assertNotIn("weight", spin.lineEdit().selectedText())   # the prefix stays out of the selection

    def test_the_vector_field_takes_the_same_input(self):
        vector = self.fields.VectorField()
        vector.show()
        self.addCleanup(vector.deleteLater)
        vector.spins[0].lineEdit().selectAll()
        QtTest.QTest.keyClicks(vector.spins[0].lineEdit(), ".5")
        QtTest.QTest.keyClick(vector.spins[0].lineEdit(), QtCore.Qt.Key.Key_Return)
        self.assertEqual(vector.value(), [0.5, 0.0, 0.0])


class ListSeparatorTest(unittest.TestCase):
    def test_a_separator_has_room_above_and_below_its_line(self):
        from bmaya.maya_ui import templatefields
        drivers = templatefields.DriverList(["spine_00_M_MOD.end"])
        drivers.set_value([{"driver": "a.b"}, {"driver": "c.d"}])
        drivers.show()
        self.addCleanup(drivers.deleteLater)
        QtWidgets.QApplication.processEvents()
        lines = drivers.findChildren(QtWidgets.QFrame, "listSeparator")
        holder = lines[1].parentWidget()
        self.assertTrue(holder.isVisible())
        self.assertGreaterEqual(holder.height(), 1 + 2 * templatefields.SEPARATOR_GAP)
        self.assertGreaterEqual(lines[1].y(), templatefields.SEPARATOR_GAP)
        self.assertGreaterEqual(holder.height() - lines[1].geometry().bottom() - 1, templatefields.SEPARATOR_GAP)


class AddConstraintOnSelectionTest(EditorFixture):
    def new_constraint(self):
        return self.window.template["constraints"][-1]

    def test_with_a_module_selected_the_constraint_targets_its_first_free_plug_and_sits_on_it(self):
        self.scene.clearSelection()
        self.scene.nodes["neck_00_M_MOD"].setSelected(True)
        self.window.add_constraint("Orient")
        entry = self.new_constraint()
        self.assertEqual(entry["target"], "neck_00_M_MOD.start")
        self.assertIn(entry["name"], [pill.id for pill in self.scene.graph.pills_for("neck_00_M_MOD")])
        self.assertNotIn(entry["name"], [pill.id for pill in self.scene.graph.pills_for(rig_graph.LAYOUT_ID)])
        self.assertEqual(self.window.inspector.shown_id, entry["name"])

    def test_a_plug_already_targeted_is_skipped(self):
        self.scene.clearSelection()
        self.scene.nodes["arm_00_L_MOD"].setSelected(True)   # shoulderSpace_00_L_CON takes its start
        self.window.add_constraint("Parent")
        self.assertEqual(self.new_constraint()["target"], "arm_00_L_MOD.ik")

    def test_a_plug_with_no_control_is_never_the_target(self):
        plugs = [plug for plug in rig_graph.ref_choices(self.window.template)[0] if plug.startswith("arm_00_L_MOD.")]
        self.assertNotIn("arm_00_L_MOD.ikTarget", plugs)
        self.assertNotIn("arm_00_L_MOD.ikTarget", [rig_graph.default_target(self.window.template, "arm_00_L_MOD")])

    def test_with_nothing_selected_it_has_no_target_and_sits_on_the_layout(self):
        self.scene.clearSelection()
        self.window.add_constraint("Parent")
        entry = self.new_constraint()
        self.assertNotIn("target", entry)
        self.assertIn(entry["name"], [pill.id for pill in self.scene.graph.pills_for(rig_graph.LAYOUT_ID)])

    def test_with_a_constraint_selected_the_new_one_goes_on_the_same_module(self):
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        self.window.add_constraint("Parent")
        self.assertTrue(self.new_constraint()["target"].startswith("arm_00_L_MOD."))

    def test_the_layout_selected_adds_a_constraint_with_no_target(self):
        self.scene.clearSelection()
        self.scene.nodes[rig_graph.LAYOUT_ID].setSelected(True)
        self.window.add_constraint("Parent")
        self.assertNotIn("target", self.new_constraint())

    def test_the_edit_function_takes_a_target(self):
        template = copy.deepcopy(base.TEMPLATE)
        name = edit.add_constraint(template, "Parent", "neck_00_M_MOD.start")
        self.assertEqual(template["constraints"][-1], {"name": name, "target": "neck_00_M_MOD.start", "drivers": []})

    def test_undo_removes_it(self):
        self.scene.nodes["neck_00_M_MOD"].setSelected(True)
        self.window.add_constraint("Parent")
        self.window.undo_stack.undo()
        self.assertEqual(len(self.window.template["constraints"]), 1)


class PortUsesTest(unittest.TestCase):
    def test_what_a_port_can_be_used_for(self):
        plug = schema.Port("start", False, "chain", "parent")
        socket = schema.Port("end", True, "chain", "last")
        self.assertEqual(rig_graph.port_uses(plug), (rig_graph.DAG, rig_graph.MATRIX, rig_graph.CONSTRAINT))
        self.assertEqual(rig_graph.port_uses(socket), (rig_graph.DAG, rig_graph.MATRIX, rig_graph.CONSTRAINT))
        self.assertEqual(rig_graph.port_uses(schema.Port("endFollow", False, "matrix", "end follow", True)), (rig_graph.MATRIX,))
        self.assertEqual(rig_graph.port_uses(schema.Port("toe", True, "matrix", "toe", True)), (rig_graph.MATRIX, rig_graph.CONSTRAINT))

    def test_the_schema_ports_of_the_template_get_their_uses(self):
        graph = rig_graph.build_graph(copy.deepcopy(base.TEMPLATE))
        arm = graph.nodes["arm_00_L_MOD"]
        self.assertNotIn(rig_graph.CONSTRAINT, rig_graph.port_uses(arm.port_info[(False, "ikTarget")]))
        self.assertEqual(rig_graph.port_uses(arm.port_info[(False, "ikTarget")]), (rig_graph.MATRIX,))

    def test_the_template_marks_the_ports_it_uses(self):
        graph = rig_graph.build_graph(copy.deepcopy(base.TEMPLATE))
        self.assertEqual(graph.nodes["root_00_M_MOD"].port_used[(True, "end")], {rig_graph.DAG})              # the spine hangs from it
        self.assertEqual(graph.nodes["spine_00_M_MOD"].port_used[(False, "start")], {rig_graph.DAG})
        self.assertEqual(graph.nodes["arm_00_L_MOD"].port_used[(False, "start")], {rig_graph.DAG, rig_graph.CONSTRAINT})   # and a constraint targets it
        self.assertEqual(graph.nodes["spine_00_M_MOD"].port_used[(True, "end")], {rig_graph.DAG, rig_graph.CONSTRAINT})    # also drives a constraint
        self.assertEqual(graph.nodes[rig_graph.LAYOUT_ID].port_used[(True, "end")], {rig_graph.CONSTRAINT})                 # implicit parents do not count

    def test_a_matrix_parent_marks_a_matrix_use(self):
        template = copy.deepcopy(base.TEMPLATE)
        edit.connect(template, "neck_00_M_MOD", "start", "root_00_M_MOD", "end", matrix=True)
        graph = rig_graph.build_graph(template)
        self.assertIn(rig_graph.MATRIX, graph.nodes["neck_00_M_MOD"].port_used[(False, "start")])


class LockedPortsTest(unittest.TestCase):
    def build(self, **args):
        template = copy.deepcopy(base.TEMPLATE)
        next(entry for entry in template["rigModules"] if entry["name"] == "neck_00_M_MOD")["moduleArgs"].update(args)
        return rig_graph.build_graph(template).nodes["neck_00_M_MOD"]

    def test_a_ribbon_that_is_not_fk_style_lists_what_fk_style_adds(self):
        node = self.build()
        self.assertEqual(node.locked[(False, "endFollow")], "fkStyle")
        self.assertEqual(node.locked[(False, "ikStart")], "fkStyle")
        self.assertEqual(node.locked[(True, "fk_0")], "fkStyle")
        self.assertNotIn((False, "start"), node.locked)
        self.assertNotIn((False, "end"), node.locked)   # it has this one now
        self.assertEqual(node.plug_choices[-2:], ["endFollow", "ikStart"])   # after the real ones

    def test_an_fk_style_ribbon_has_them_for_real(self):
        node = self.build(fkStyle=True)
        self.assertEqual(node.locked, {})
        self.assertIn("endFollow", node.plug_choices)

    def test_locked_ports_have_their_schema_port_for_the_colour_and_the_tip(self):
        node = self.build()
        port = node.port_info[(False, "endFollow")]
        self.assertTrue(port.matrix_only)
        self.assertEqual(rig_graph.port_uses(port), (rig_graph.MATRIX,))

    def test_modules_with_no_bool_that_changes_ports_have_none(self):
        graph = rig_graph.build_graph(copy.deepcopy(base.TEMPLATE))
        for name in ("root_00_M_MOD", "arm_00_L_MOD", "clavicle_00_L_MOD"):
            self.assertEqual(graph.nodes[name].locked, {}, name)

    def test_the_same_graph_without_the_plugin_has_none(self):
        schema.use({})
        self.addCleanup(schema.use, None)
        self.assertEqual(rig_graph.build_graph(copy.deepcopy(base.TEMPLATE)).nodes["neck_00_M_MOD"].locked, {})


class ConnectToLockedPortTest(EditorFixture):
    def neck(self):
        return next(entry for entry in self.window.template["rigModules"] if entry["name"] == "neck_00_M_MOD")

    def test_connecting_to_endfollow_turns_fk_style_on_and_is_one_undo_step(self):
        before = copy.deepcopy(self.window.template)
        self.window._on_connect("clavicle_00_L_MOD", "end", "neck_00_M_MOD", "endFollow", False)
        self.assertTrue(self.neck()["moduleArgs"]["fkStyle"])
        self.assertEqual(self.neck()["matrixParentStructure"], {"endFollow": "clavicle_00_L_MOD.end"})   # a plug with no control: a matrix parent
        self.assertNotIn("endFollow", self.neck().get("parentStructure", {}))
        self.assertIn((False, "endFollow"), self.scene.graph.nodes["neck_00_M_MOD"].port_used)
        self.assertNotIn((False, "endFollow"), self.scene.graph.nodes["neck_00_M_MOD"].locked)
        self.assertIn("fkStyle", self.window.message_label.text())
        self.window.undo_stack.undo()
        self.assertEqual(self.window.template, before)

    def test_connecting_to_a_real_port_leaves_the_arguments_alone(self):
        self.window._on_connect("clavicle_00_L_MOD", "end", "neck_00_M_MOD", "start", False)
        self.assertNotIn("fkStyle", self.neck()["moduleArgs"])

    def test_the_drop_menu_offers_the_locked_ports(self):
        self.assertIn("endFollow", self.scene.nodes["neck_00_M_MOD"].node.plug_choices)   # the list a drop on the module's body asks the chooser with


class PortMarksTest(EditorFixture):
    def setUp(self):
        super().setUp()
        self.scene.set_default_mode("full")
        from bmaya.maya_ui.graphview import items
        self.items = items

    def test_rows_make_room_for_the_marks(self):
        node = self.scene.nodes["arm_00_L_MOD"].node
        rows = self.items.port_rows(node, "full")[0]
        port_row = next(row for row in rows if row.kind == "port")
        _name, tag = self.items.row_label(node, port_row, False, "full")
        bare = self.items.text_width(port_row.name) + (8 + self.items.text_width(tag) if tag else 0.0)
        self.assertAlmostEqual(self.items.row_text_width(node, port_row, False, "full"), bare + self.items.marks_width())

    def test_a_locked_port_is_labelled_with_what_turns_it_on(self):
        node = self.scene.nodes["neck_00_M_MOD"].node
        row = next(row for row in self.items.port_rows(node, "full")[0] if row.name == "endFollow")
        self.assertEqual(self.items.row_label(node, row, False, "full"), ("endFollow", "needs fkStyle"))

    def test_the_full_collapse_mode_draws_every_possible_port(self):
        plugs, sockets = self.items.shown_ports(self.scene.nodes["neck_00_M_MOD"].node, "full")
        for name in ("start", "end", "endFollow", "ikStart"):
            self.assertIn(name, plugs)
        self.assertIn("fk_2", sockets)

    def test_the_graph_paints_with_the_marks(self):
        image = QtGui.QImage(1400, 900, QtGui.QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QtGui.QPainter(image)
        self.scene.render(painter)
        painter.end()
        self.assertFalse(image.isNull())

    def test_the_tooltip_says_what_the_port_is_for(self):
        tip = self.scene.describe_port("arm_00_L_MOD", False, "start")
        self.assertIn("DAG parent", tip)
        self.assertIn("constraint target", tip)
        self.assertIn("Shift", tip)
        tip = self.scene.describe_port("neck_00_M_MOD", False, "endFollow")
        self.assertIn("no control", tip)
        self.assertIn("fkStyle", tip)
        self.assertNotIn("DAG parent (parentStructure)", tip)
        self.assertNotIn("constraint target", tip)
        socket_tip = self.scene.describe_port("spine_00_M_MOD", True, "end")
        self.assertIn("constraint driver", socket_tip)

    def test_the_marks_use_the_edge_colours(self):
        from bmaya.maya_ui import theme
        self.assertEqual(theme.PORT_USE_COLORS, {"dag": theme.GRAPH_EDGE, "matrix": theme.GRAPH_EDGE_MATRIX, "constraint": theme.EDGE_DRIVER})

    def test_the_legend_is_in_the_view_and_follows_the_view_menu(self):
        legend = self.window.legend
        self.assertTrue(legend.testAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertIs(legend.parentWidget(), self.view.viewport())
        self.assertTrue(self.window.legend_action.isChecked())
        self.window.legend_action.trigger()
        self.assertFalse(legend.isVisibleTo(self.view.viewport()))
        self.assertFalse(self.settings.value("showPortLegend", True, type=bool))
        self.window.legend_action.trigger()
        self.assertTrue(legend.isVisibleTo(self.view.viewport()))


if __name__ == "__main__":
    unittest.main()
