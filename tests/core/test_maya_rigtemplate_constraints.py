"""Constraints in the Rig Template Editor: the edit functions, what the graph says about a constraint, and the sidebar form with the Add
menu, offscreen in mayapy. The look is checked by hand in a GUI Maya.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_constraints.py"
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maya_rigtemplate_editor_view as base
from test_maya_rigtemplate_editor_view import setUpModule  # noqa: F401  (unittest runs it)

from bmaya.core.rigtemplate import edit, graph as rig_graph, schema

try:
    from PySide6 import QtWidgets
except ImportError:
    QtWidgets = None


def constraint(template, name):
    return next(entry for entry in template["constraints"] if entry["name"] == name)


class ConstraintEditTest(unittest.TestCase):
    def template(self):
        return copy.deepcopy(base.TEMPLATE)

    def test_a_new_constraint_has_no_target_and_no_drivers(self):
        template = self.template()
        name = edit.add_constraint(template, "Twist")
        self.assertEqual(name, "space_00_M_CON")
        self.assertEqual(constraint(template, name), {"name": name, "type": "Twist", "drivers": []})

    def test_parent_the_default_type_is_left_out_and_names_stay_unique(self):
        template = self.template()
        first, second = edit.add_constraint(template, "Parent"), edit.add_constraint(template, "Parent")
        self.assertNotIn("type", constraint(template, first))
        self.assertNotEqual(first, second)

    def test_an_unknown_type_is_refused(self):
        with self.assertRaises(edit.EditError):
            edit.add_constraint(self.template(), "Banana")

    def test_the_target_is_a_plug_or_a_control_and_one_replaces_the_other(self):
        template = self.template()
        name = edit.add_constraint(template, "Parent")
        edit.set_constraint_target(template, name, "arm_00_L_MOD.start")
        name = template["constraints"][-1]["name"]   # the untouched default name follows the side of the target
        self.assertEqual(constraint(template, name)["target"], "arm_00_L_MOD.start")
        edit.set_constraint_target(template, name, ["Left", "lowerArm"])
        self.assertNotIn("target", constraint(template, name))
        self.assertEqual(constraint(template, name)["targetControl"], ["Left", "lowerArm"])
        edit.set_constraint_target(template, name, "neck_00_M_MOD.start")
        name = template["constraints"][-1]["name"]
        self.assertNotIn("targetControl", constraint(template, name))

    def test_an_empty_target_changes_nothing_and_a_target_without_a_plug_is_refused(self):
        template = self.template()
        name = edit.add_constraint(template, "Parent")
        before = copy.deepcopy(template)
        edit.set_constraint_target(template, name, "")
        edit.set_constraint_target(template, name, ["Left", ""])
        self.assertEqual(template, before)
        with self.assertRaises(edit.EditError):
            edit.set_constraint_target(template, name, "arm_00_L_MOD")

    def test_a_plug_whose_control_takes_slot_drivers_is_refused_as_a_target(self):
        template = self.template()
        name = edit.add_constraint(template, "Parent")
        before = copy.deepcopy(template)
        with self.assertRaisesRegex(edit.EditError, "takes no plug constraint"):
            edit.set_constraint_target(template, name, "arm_00_L_MOD.pole")
        with self.assertRaises(edit.EditError):
            edit.add_constraint(template, "Parent", target="arm_00_L_MOD.settings")
        self.assertEqual(template, before)
        edit.set_constraint_target(template, name, ["Left", "armPole"])   # its control is the way in
        self.assertEqual(template["constraints"][-1]["targetControl"], ["Left", "armPole"])

    def test_a_constraint_takes_its_targets_side_in_the_default_name(self):
        template = self.template()
        self.assertEqual(edit.add_constraint(template, "Parent", "arm_00_L_MOD.start"), "space_00_L_CON")
        self.assertEqual(edit.add_constraint(template, "Parent", "neck_00_M_MOD.start"), "space_00_M_CON")
        self.assertEqual(edit.add_constraint(template, "Parent", "arm_00_L_MOD.start"), "space_01_L_CON")   # unique per side letter
        template["rigModules"].append(base.entry("leg_00_R_MOD", "FkChain", side="Right"))
        self.assertEqual(edit.add_constraint(template, "Parent", "leg_00_R_MOD.start"), "space_00_R_CON")
        self.assertEqual(edit.add_constraint(template, "Parent"), "space_01_M_CON")   # no target yet: M

    def test_setting_the_target_later_renames_only_an_untouched_default_name(self):
        template = self.template()
        name = edit.add_constraint(template, "Parent")
        edit.set_constraint_target(template, name, "arm_00_L_MOD.start")
        self.assertEqual(template["constraints"][-1]["name"], "space_00_L_CON")
        edit.set_constraint_target(template, "space_00_L_CON", ["Right", "j_01"])
        self.assertEqual(template["constraints"][-1]["name"], "space_00_R_CON")
        edit.set_constraint_target(template, "space_00_R_CON", "arm_00_L_MOD.start")
        edit.rename_entry(template, "constraints", "space_00_L_CON", "armFollow_00_L_CON")
        edit.set_constraint_target(template, "armFollow_00_L_CON", "neck_00_M_MOD.start")
        self.assertEqual(template["constraints"][-1]["name"], "armFollow_00_L_CON")   # a name the user typed stays
        self.assertEqual(template["constraints"][0]["name"], "shoulderSpace_00_L_CON")   # an existing template is never renamed

    def test_a_default_name_that_is_taken_gets_the_next_index_on_its_new_side(self):
        template = self.template()
        edit.add_constraint(template, "Parent", "arm_00_L_MOD.start")
        name = edit.add_constraint(template, "Parent")
        edit.set_constraint_target(template, name, "arm_00_L_MOD.start")
        self.assertEqual([c["name"] for c in template["constraints"]], ["shoulderSpace_00_L_CON", "space_00_L_CON", "space_01_L_CON"])

    def test_drivers_keep_only_what_the_user_set(self):
        template = self.template()
        name = edit.add_constraint(template, "Parent")
        edit.set_constraint_drivers(template, name, [
            {"driver": "layout_00_M_MOD.end", "label": "World", "weight": 1.0},
            {"driver": " spine_00_M_MOD.end ", "label": "", "weight": None},
            {"driver": "", "label": "Lost", "weight": 0.5}])
        self.assertEqual(constraint(template, name)["drivers"], [
            {"driver": "layout_00_M_MOD.end", "label": "World", "weight": 1.0}, {"driver": "spine_00_M_MOD.end"}])

    def test_a_constraint_is_renamed_without_touching_anything_else(self):
        template = self.template()
        edit.rename_entry(template, "constraints", "shoulderSpace_00_L_CON", "armSpace_00_L_CON")
        self.assertEqual(template["constraints"][0]["name"], "armSpace_00_L_CON")
        with self.assertRaises(edit.EditError):
            edit.rename_entry(template, "constraints", "armSpace_00_L_CON", "arm_00_L_MOD")   # a module has the name
        with self.assertRaises(edit.EditError):
            edit.rename_entry(template, "constraints", "armSpace_00_L_CON", "")

    def test_the_choosers_offer_plugs_with_controls_and_every_socket(self):
        plugs, sockets = rig_graph.ref_choices(self.template())
        self.assertIn("arm_00_L_MOD.start", plugs)
        self.assertNotIn("arm_00_L_MOD.ikTarget", plugs)   # a plug with no control takes no constraint
        self.assertIn("layout_00_M_MOD.end", sockets)
        self.assertIn("spine_00_M_MOD.end", sockets)


ARM = {"moduleType": "TwoBoneIk", "name": "arm_00_L_MOD", "side": "Left",
       "moduleArgs": {"controlName": "arm", "joints": [["Left", "upperArm"], ["Left", "lowerArm"], ["Left", "hand"]]}}


class ControlChoiceTest(unittest.TestCase):
    def test_the_choices_list_each_control_with_its_kind_and_leave_out_derived_ones(self):
        choices = {choice.usage: choice for choice in rig_graph.control_choices({"rigModules": [ARM]}) if choice.side}
        self.assertEqual(choices["armPole"].kind, "slot")
        self.assertEqual(choices["armSettings"].kind, "slot")
        self.assertEqual(choices["armPole"].target, ["Left", "armPole"])
        self.assertEqual(choices["lowerArm"].kind, "slot")
        self.assertEqual(choices["armIK"].kind, "plug")
        self.assertEqual(choices["armIK"].target, "arm_00_L_MOD.ik")
        self.assertIn("arm_00_L_MOD · armPole  (slot)", [choice.label for choice in rig_graph.control_choices({"rigModules": [ARM]})])

    def test_the_kind_of_a_constraints_control_comes_from_the_schema(self):
        template = {"rigModules": [ARM]}
        self.assertEqual(rig_graph.control_kind(template, {"target": "arm_00_L_MOD.ik"}), "plug")
        self.assertEqual(rig_graph.control_kind(template, {"targetControl": ["Left", "armPole"]}), "slot")
        self.assertEqual(rig_graph.control_kind(template, {"targetControl": ["Left", "lowerArm"]}), "slot")
        self.assertEqual(rig_graph.control_kind(template, {"targetControl": ["Left", "typedByHand"]}), "")
        self.assertEqual(rig_graph.control_kind(template, {}), "")

    def test_the_weights_note_says_where_the_weights_live(self):
        one = [{"driver": "spine_00_M_MOD.end", "label": "Chest"}]
        two = one + [{"driver": "layout_00_M_MOD.end", "label": "World"}]
        self.assertEqual(rig_graph.weights_note([]), "")
        self.assertIn("rig data", rig_graph.weights_note(one))
        self.assertNotIn("space_", rig_graph.weights_note(one))
        several = rig_graph.weights_note(two)
        self.assertIn("keyable", several)
        self.assertIn("space_Chest, space_World", several)
        self.assertIn("space_spine_00_M_MOD.end", rig_graph.weights_note(["spine_00_M_MOD.end", "layout_00_M_MOD.end"]))   # the label defaults to the id

    def test_a_ribbons_tweakers_are_drivers_and_not_choices(self):
        ribbon = {"moduleType": "Ribbon", "name": "spine_00_M_MOD", "moduleArgs": {"controlName": "spine", "joints": [["Center", f"s_{n:02}"] for n in range(5)]}}
        usages = [choice.usage for choice in rig_graph.control_choices({"rigModules": [ribbon]})]
        self.assertNotIn("spineTweak_03", usages)
        self.assertIn("spine_00_M_MOD.spineTweak_03_M", rig_graph.driver_choices({"rigModules": [ribbon]}))

    def test_the_driver_choices_hold_the_catalog_names_and_the_sockets(self):
        drivers = rig_graph.driver_choices({"rigModules": [ARM]})
        self.assertIn("layout_00_M_MOD.end", drivers)
        self.assertIn("arm_00_L_MOD.armPole_00_L", drivers)   # a control, not a socket
        self.assertIn("arm_00_L_MOD.index_0", drivers)
        self.assertEqual(len(drivers), len(set(drivers)))

    def test_a_target_control_is_placed_on_the_module_the_schema_lists_it_on(self):
        self.assertEqual(rig_graph.control_module([ARM], ["Left", "armSettings"]), "arm_00_L_MOD")
        self.assertEqual(rig_graph.control_module([ARM], ["Left", "nothing"]), "")

    def test_an_fk_hierarchy_says_its_control_list_is_not_complete(self):
        hierarchy = {"moduleType": "FkHierarchy", "name": "tail_00_M_MOD", "moduleArgs": {"root": ["Center", "tail_00"]}}
        self.assertFalse(schema.controls_complete("FkHierarchy", hierarchy["moduleArgs"]))
        self.assertEqual(rig_graph.control_module([hierarchy], ["Center", "tail_00"]), "tail_00_M_MOD")
        self.assertEqual(rig_graph.control_module([hierarchy], ["Center", "tail_05"]), "")


class ConstraintGraphTest(unittest.TestCase):
    def build(self, **changes):
        template = copy.deepcopy(base.TEMPLATE)
        name = edit.add_constraint(template, "Orient")
        entry = constraint(template, name)
        entry.update(changes)
        return rig_graph.build_graph(template), name

    def test_a_constraint_with_no_target_sits_on_the_layout_and_says_what_it_lacks(self):
        graph, name = self.build()
        self.assertIn(name, [pill.id for pill in graph.pills_for(rig_graph.LAYOUT_ID)])
        self.assertIn("It has no target.", graph.nodes[name].errors)
        self.assertIn("It has no drivers.", graph.nodes[name].errors)

    def test_a_constraint_with_a_target_sits_on_its_module(self):
        graph, name = self.build(target="neck_00_M_MOD.start", drivers=[{"driver": "layout_00_M_MOD.end"}])
        self.assertEqual([pill.id for pill in graph.pills_for("neck_00_M_MOD")], [name])
        self.assertNotIn(name, [pill.id for pill in graph.pills_for(rig_graph.LAYOUT_ID)])
        self.assertEqual(graph.nodes[name].errors, [])

    def graph_of(self, modules, **changes):
        template = {"rigModules": modules, "constraints": [dict({"name": "space_00_M_CON", "drivers": [{"driver": "layout_00_M_MOD.end"}]}, **changes)]}
        return rig_graph.build_graph(template)

    def test_the_pole_and_settings_take_slot_drivers_and_are_not_offered_as_target_plugs(self):
        entry = next(module for module in base.TEMPLATE["rigModules"] if module["name"] == "arm_00_L_MOD")
        self.assertEqual(sorted(rig_graph.slot_only_plugs(entry)), ["pole", "settings"])
        plugs = rig_graph.ref_choices(base.TEMPLATE)[0]
        self.assertNotIn("arm_00_L_MOD.pole", plugs)
        self.assertNotIn("arm_00_L_MOD.settings", plugs)
        self.assertIn("arm_00_L_MOD.ik", plugs)   # the ik control takes a plug constraint

    def test_a_plug_target_on_a_slot_only_control_points_to_the_control_chooser(self):
        graph, name = self.build(target="arm_00_L_MOD.pole", drivers=[{"driver": "layout_00_M_MOD.end"}])
        self.assertTrue(any("takes no plug constraint" in error for error in graph.nodes[name].errors), graph.nodes[name].errors)

    def test_the_pole_follows_its_ik_control_through_a_driver_and_the_graph_has_no_error(self):
        graph, name = self.build(targetControl=["Left", "armPole"], drivers=[{"driver": "arm_00_L_MOD.armIK_00_L", "label": "Ik", "weight": 1.0}])
        self.assertEqual(graph.nodes[name].errors, [])

    def test_a_target_control_sits_on_the_module_that_lists_its_joint(self):
        modules = [{"moduleType": "FkChain", "name": "a_00_M_MOD", "moduleArgs": {"joints": [["Center", "a_00"], ["Center", "a_01"]]}},
                   {"moduleType": "FkChain", "name": "b_00_M_MOD", "moduleArgs": {"joints": [["Center", "b_00"]]}}]
        graph = self.graph_of(modules, targetControl=["Center", "b_00"])
        self.assertEqual([pill.id for pill in graph.pills_for("b_00_M_MOD")], ["space_00_M_CON"])
        self.assertEqual(graph.nodes["space_00_M_CON"].errors, [])   # it was an error, "names no module", from the list turned into text

    def test_a_slot_control_on_a_plug_is_found_by_the_modules_control_name(self):
        modules = [{"moduleType": "TwoBoneIk", "name": "arm_00_L_MOD", "side": "Left",
                    "moduleArgs": {"controlName": "arm", "joints": [["Left", "upperArm"], ["Left", "lowerArm"], ["Left", "hand"]]}}]
        graph = self.graph_of(modules, targetControl=["Left", "armPole"])
        self.assertEqual([pill.id for pill in graph.pills_for("arm_00_L_MOD")], ["space_00_M_CON"])
        self.assertEqual(graph.nodes["space_00_M_CON"].errors, [])

    def test_a_target_control_the_template_cannot_place_is_left_for_the_validator(self):
        graph, name = self.build(targetControl=["Center", "j_01"], drivers=[{"driver": "layout_00_M_MOD.end"}])   # several modules list it
        self.assertNotIn("It has no target.", graph.nodes[name].errors)
        self.assertFalse(any("names no module" in error for error in graph.nodes[name].errors))

    def test_a_module_cannot_drive_its_own_plug_but_a_target_control_may_follow_its_own_module(self):
        graph, name = self.build(target="neck_00_M_MOD.start", drivers=[{"driver": "neck_00_M_MOD.end"}])
        self.assertTrue(any("cannot drive its own child plug" in error for error in graph.nodes[name].errors))
        graph, name = self.build(targetControl=["Center", "j_01"], drivers=[{"driver": "neck_00_M_MOD.end"}])
        self.assertFalse(any("own child plug" in error for error in graph.nodes[name].errors))

    def test_two_constraints_on_one_target_control_are_reported_and_two_on_different_ones_are_not(self):
        template = copy.deepcopy(base.TEMPLATE)
        template["rigModules"] = [module for module in template["rigModules"] if module["name"] != "arm_00_L_MOD"] + [copy.deepcopy(ARM)]
        drivers = [{"driver": "layout_00_M_MOD.end"}]
        template["constraints"] = [{"name": "a_00_L_CON", "targetControl": ["Left", "armPole"], "drivers": drivers},
                                   {"name": "b_00_L_CON", "targetControl": ["Left", "armPole"], "drivers": drivers},
                                   {"name": "c_00_L_CON", "targetControl": ["Left", "armSettings"], "drivers": drivers}]
        graph = rig_graph.build_graph(template)
        self.assertTrue(any("already targets" in error for error in graph.nodes["b_00_L_CON"].errors), graph.nodes["b_00_L_CON"].errors)
        self.assertFalse(any("already targets" in error for error in graph.nodes["c_00_L_CON"].errors))
        self.assertEqual(graph.nodes["c_00_L_CON"].control, ("arm_00_L_MOD", "Left", "armSettings"))

    def test_two_drivers_with_one_label_are_reported(self):
        graph, name = self.build(target="neck_00_M_MOD.start",
                                 drivers=[{"driver": "layout_00_M_MOD.end", "label": "A"}, {"driver": "spine_00_M_MOD.end", "label": "A"}])
        self.assertTrue(any("'A'" in error for error in graph.nodes[name].errors))


@unittest.skipIf(QtWidgets is None, "PySide6 is not installed")
class ConstraintFormTest(unittest.TestCase):
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write
    shown_edges = base.EditorTest.shown_edges

    def template_constraint(self, name):
        return constraint(self.window.template, name)

    def test_add_constraint_selects_it_and_shows_its_form(self):
        self.window.add_constraint("Twist")
        self.assertEqual(self.window.inspector.shown_id, "space_00_M_CON")
        self.assertIn("space_00_M_CON", [item.node.id for item in self.scene.selectedItems()])
        self.assertEqual(self.window.undo_stack.count(), 1)
        self.window.undo_stack.undo()
        self.assertEqual([entry["name"] for entry in self.window.template["constraints"]], ["shoulderSpace_00_L_CON"])

    def test_picking_the_target_in_the_form_moves_the_pill_onto_that_module(self):
        from bmaya.maya_ui import templatefields
        self.window.add_constraint("Parent")
        chooser = self.window.inspector.widget().findChildren(templatefields.ControlField)[0]
        label = next(text for text in chooser.combo.items() if text.startswith("neck_00_M_MOD") and "(plug)" in text)
        chooser.combo.set_value(label)
        chooser.combo.committed.emit(label)
        self.assertEqual(self.template_constraint("space_00_M_CON")["target"], "neck_00_M_MOD.start")
        self.assertEqual([pill.node.id for pill in self.scene.nodes["neck_00_M_MOD"].pill_items], ["space_00_M_CON"])
        self.assertEqual(self.window.inspector.shown_id, "space_00_M_CON")

    def test_one_chooser_lists_plug_and_slot_controls_and_writes_each_the_way_it_is_reached(self):
        from bmaya.maya_ui import templatefields
        self.window.add_constraint("Parent")
        chooser = self.window.inspector.widget().findChildren(templatefields.ControlField)[0]
        labels = chooser.combo.items()
        slot = next(text for text in labels if text.startswith("clavicle_00_L_MOD") and "(slot)" in text)
        chooser.combo.set_value(slot)
        chooser.combo.committed.emit(slot)
        written = self.template_constraint("space_00_L_CON")   # the default name follows the Left module
        self.assertNotIn("target", written)
        self.assertEqual(written["targetControl"], ["Left", "j_01"])
        self.assertFalse(any(text.endswith("(derived)") for text in labels))

    def test_the_control_chooser_sends_a_target_once_and_nothing_for_half_typed_text(self):
        from bmaya.maya_ui import templatefields
        self.window.add_constraint("Parent")
        chooser = self.window.inspector.widget().findChildren(templatefields.ControlField)[0]
        sent = []
        chooser.changed.connect(sent.append)
        chooser.combo.set_value("arm")   # no module.plug and no side, usage
        self.assertEqual(chooser.value(), "")
        chooser._send()
        self.assertEqual(sent, [])
        label = next(text for text in chooser.combo.items() if "(plug)" in text)
        chooser.combo.set_value(label)
        chooser.combo.committed.emit(label)
        chooser.combo.lineEdit().editingFinished.emit()   # the focus loss after the pick
        self.assertEqual(len(sent), 1)

    def test_a_side_and_usage_that_several_controls_share_shows_as_the_raw_text(self):
        from bmaya.maya_ui import templatefields
        self.window.add_constraint("Parent")
        chooser = self.window.inspector.widget().findChildren(templatefields.ControlField)[0]
        chooser.set_value("", ["Center", "j_01"])   # several modules list it: the pair does not say which
        self.assertEqual(chooser.combo.value(), "Center, j_01")

    def test_the_control_chooser_fills_the_form_row_and_shows_the_whole_label(self):
        from bmaya.maya_ui import templatefields
        self.window.resize(1500, 800)
        self.window.add_constraint("Parent")
        page = self.window.inspector.widget()
        chooser = page.findChildren(templatefields.ControlField)[0]
        name_edit = page.findChildren(templatefields.NameEdit)[0]
        QtWidgets.QApplication.processEvents()
        self.assertEqual(chooser.combo.sizePolicy().horizontalPolicy(), QtWidgets.QSizePolicy.Policy.Expanding)
        self.assertEqual(chooser.width(), name_edit.width())   # as wide as the Name field above it
        longest = max(chooser._choices, key=len)
        chooser.set_value("", None)
        chooser.combo.set_value(longest)
        edit_widget = chooser.combo.lineEdit()
        self.assertEqual(edit_widget.cursorPosition(), 0)   # the label starts in view, not its end
        self.assertGreaterEqual(chooser.combo.view().minimumWidth(), chooser.combo.fontMetrics().horizontalAdvance(longest))
        edit_widget.setFixedWidth(40)   # a row narrower than the label: the tip has all of it
        chooser.combo.set_value("")
        chooser.combo.set_value(longest)
        self.assertEqual(chooser.combo.toolTip(), longest)

    def test_a_plug_control_stored_as_a_target_control_still_shows_its_choice(self):
        from bmaya.maya_ui import templatefields
        self.window.add_constraint("Parent")
        chooser = self.window.inspector.widget().findChildren(templatefields.ControlField)[0]
        pairs = [(choice.side, choice.usage) for choice in chooser._choices.values()]
        plug = next(choice for choice in chooser._choices.values() if choice.kind == "plug" and pairs.count((choice.side, choice.usage)) == 1)
        chooser.set_value("", [plug.side, plug.usage])
        self.assertEqual(chooser.combo.value(), plug.label)

    def test_the_form_says_where_the_weights_live_as_the_control_and_drivers_change(self):
        from PySide6 import QtWidgets as widgets
        from bmaya.maya_ui import templatefields
        self.window.template["rigModules"].append(copy.deepcopy(ARM))   # the editor's own template has no TwoBoneIk
        self.window.add_constraint("Parent")
        page = self.window.inspector.widget()
        note = page.findChild(widgets.QLabel, "weightsNote")
        chooser = page.findChildren(templatefields.ControlField)[0]
        driver_list = page.findChildren(templatefields.DriverList)[0]
        self.assertEqual(note.text(), "")   # no drivers yet
        for ref, label in (("spine_00_M_MOD.end", "Spine"), ("layout_00_M_MOD.end", "World")):
            driver_list.add_button.click()
            row = driver_list.findChildren(templatefields.DriverRow)[-1]
            row.ref.set_value(ref)
            row.ref.committed.emit(ref)
            row.label.set_value(label)
            row.label.changed.emit(label)
            if label == "Spine":
                self.assertIn("rig data", note.text())
        self.assertIn("space_Spine, space_World", note.text())
        pole = next(text for text in chooser.combo.items() if "armPole" in text)   # a slot control on a plug: no second space beside the drivers
        chooser.combo.set_value(pole)
        chooser.combo.committed.emit(pole)
        self.assertIn("space_Spine, space_World", note.text())

    def test_a_control_the_schema_does_not_list_can_be_typed(self):
        from bmaya.maya_ui import templatefields
        self.window.add_constraint("Parent")
        chooser = self.window.inspector.widget().findChildren(templatefields.ControlField)[0]
        chooser.combo.set_value("Left, hipTwist")
        chooser.combo.committed.emit("Left, hipTwist")
        self.assertEqual(self.template_constraint("space_00_L_CON")["targetControl"], ["Left", "hipTwist"])

    def test_adding_a_driver_row_and_choosing_its_socket_writes_the_driver(self):
        from bmaya.maya_ui import filtercombo, templatefields
        self.window.add_constraint("Parent")
        driver_list = self.window.inspector.widget().findChildren(templatefields.DriverList)[0]
        driver_list.add_button.click()
        self.assertEqual(self.template_constraint("space_00_M_CON")["drivers"], [])   # a blank row says nothing yet
        row = driver_list.findChildren(templatefields.DriverRow)[0]
        row.ref.set_value("spine_00_M_MOD.end")
        row.ref.committed.emit("spine_00_M_MOD.end")
        row.label.set_value("Spine")
        row.label.changed.emit("Spine")
        self.assertEqual(self.template_constraint("space_00_M_CON")["drivers"], [{"driver": "spine_00_M_MOD.end", "label": "Spine"}])
        self.assertIn("spine_00_M_MOD.end", [combo.currentText() for combo in driver_list.findChildren(filtercombo.FilterCombo)])
        edges = [edge for edge in self.scene.graph.edges if edge.target == "space_00_M_CON"]
        self.assertEqual([(edge.source, edge.source_port) for edge in edges], [("spine_00_M_MOD", "end")])

    def test_the_form_of_an_existing_constraint_shows_its_values(self):
        from bmaya.maya_ui import templatefields
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        inspector = self.window.inspector
        self.assertEqual(inspector.shown_id, "shoulderSpace_00_L_CON")
        rows = inspector.widget().findChildren(templatefields.DriverRow)
        self.assertEqual([row.value()["label"] for row in rows], ["Layout", "Spine"])
        self.assertEqual([row.value()["weight"] for row in rows], [None, None])

    def test_driver_rows_are_divided_by_a_line_and_the_first_has_none_above(self):
        from bmaya.maya_ui import templatefields
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        driver_list = self.window.inspector.widget().findChildren(templatefields.DriverList)[0]
        lines = [line.parentWidget() for line in driver_list.findChildren(QtWidgets.QFrame, "listSeparator")]   # the holder that gives the line its room
        self.assertEqual(len(lines), 2)
        self.assertEqual([not line.isHidden() for line in lines], [False, True])   # none above the first driver
        driver_list._remove_clicked(driver_list._rows[0][0])
        lines = [line for line in (line.parentWidget() for line in driver_list.findChildren(QtWidgets.QFrame, "listSeparator")) if not line.isHidden()]
        self.assertEqual(lines, [])   # the driver left is the first

    def test_driver_rows_keep_their_full_height_at_any_font_size_and_window_height(self):
        """The drivers list fills its minimum size: a row is never squeezed below what its fields need, so a short window scrolls."""
        from bmaya.maya_ui import templatefields, theme
        original = theme.FONT_SIZE_PT
        self.addCleanup(lambda: (setattr(theme, "FONT_SIZE_PT", original), theme.apply(self.window)))
        for points in (9, 18):
            theme.FONT_SIZE_PT = points
            theme.apply(self.window)
            for height in (900, 300):
                self.window.resize(1100, height)
                self.scene.clearSelection()
                self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
                self.window.inspector.widget().adjustSize()
                for _ in range(3):
                    QtWidgets.QApplication.processEvents()
                rows = self.window.inspector.widget().findChildren(templatefields.DriverRow)
                self.assertEqual(len(rows), 2)
                for row in rows:
                    for held in (row, row.parentWidget()):   # the row and its holder cannot be squeezed: a fixed height has the size hint as its minimum
                        self.assertEqual(held.sizePolicy().verticalPolicy(), QtWidgets.QSizePolicy.Policy.Fixed)
                    need = row.minimumSizeHint().height()
                    self.assertGreaterEqual(row.height(), need, f"{points} pt, window {height}: row {row.height()} < {need}")
                    for field in (row.ref, row.label, row.weight):
                        self.assertGreaterEqual(field.height(), field.minimumSizeHint().height(), f"{points} pt, window {height}: {field}")

    def test_changing_the_type_and_renaming_are_undoable_edits(self):
        self.scene.clearSelection()
        self.scene.pill_for["shoulderSpace_00_L_CON"].setSelected(True)
        combo = next(box for box in self.window.inspector.widget().findChildren(QtWidgets.QComboBox) if box.findText("Swing") >= 0)
        combo.setCurrentText("Point")
        combo.activated.emit(combo.currentIndex())
        self.assertEqual(self.template_constraint("shoulderSpace_00_L_CON")["type"], "Point")
        combo.setCurrentText("Parent")
        combo.activated.emit(combo.currentIndex())
        self.assertNotIn("type", self.template_constraint("shoulderSpace_00_L_CON"))
        self.window.undo_stack.undo()
        self.assertEqual(self.template_constraint("shoulderSpace_00_L_CON")["type"], "Point")

    def test_a_constraint_can_be_deleted_with_the_delete_key_path(self):
        self.window.add_constraint("Parent")
        self.window.delete_selected()
        self.assertEqual([entry["name"] for entry in self.window.template["constraints"]], ["shoulderSpace_00_L_CON"])


if __name__ == "__main__":
    unittest.main()
