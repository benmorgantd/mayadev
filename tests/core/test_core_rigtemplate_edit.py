"""The Rig Template Editor's template edits, the module argument table and the writer: Maya-free.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_core_rigtemplate_edit.py"
"""

import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.rigtemplate import args, edit, graph, jsonfmt


def template():
    return {
        "rigName": "hero",
        "rigModules": [
            {"moduleType": "SingleJoint", "name": "pelvis_00_M_MOD", "side": "Center", "moduleArgs": {"joint": ["Center", "pelvis"]}},
            {"moduleType": "TwoBoneIk", "name": "leg_00_L_MOD", "side": "Left", "mirror": True,
             "moduleArgs": {"joints": [["Left", "thigh"], ["Left", "calf"], ["Left", "foot"]], "ikFkBlend": 1.0},
             "parentStructure": {"start": "pelvis_00_M_MOD.end", "ik": "layout_00_M_MOD.end"}},
            {"moduleType": "ReverseFoot", "name": "foot_00_L_MOD", "side": "Left", "mirror": True,
             "moduleArgs": {"joints": [["Left", "ankle"], ["Left", "ball"], ["Left", "toe"]], "ikFkDriver": "leg_00_L_MOD"},
             "parentStructure": {"ik": "leg_00_L_MOD.ik", "ankle": "leg_00_L_MOD.end"}},
        ],
        "constraints": [{"name": "kneeSpace_00_L_CON", "type": "Orient", "target": "leg_00_L_MOD.start", "mirror": True,
                         "drivers": [{"driver": "pelvis_00_M_MOD.end", "label": "Pelvis"}, "leg_00_R_MOD.end"]}],
        "poseSolvers": [{"name": "legPose_00_L_CON", "targets": ["leg_00_L_MOD.start"], "drivers": ["pelvis_00_M_MOD.end"]}],
    }


class RenameTest(unittest.TestCase):

    def test_a_rename_rewrites_every_reference(self):
        data = template()
        changed = edit.rename_module(data, "leg_00_L_MOD", "thigh_00_L_MOD")
        self.assertEqual(data["rigModules"][1]["name"], "thigh_00_L_MOD")
        self.assertEqual(data["rigModules"][2]["parentStructure"], {"ik": "thigh_00_L_MOD.ik", "ankle": "thigh_00_L_MOD.end"})
        self.assertEqual(data["rigModules"][2]["moduleArgs"]["ikFkDriver"], "thigh_00_L_MOD")
        self.assertEqual(data["constraints"][0]["target"], "thigh_00_L_MOD.start")
        self.assertEqual(data["poseSolvers"][0]["targets"], ["thigh_00_L_MOD.start"])
        self.assertEqual(changed, 6)   # two parents, the foot's driver, the constraint's target, its mirrored driver, the solver's target

    def test_the_mirrored_name_follows_a_mirrored_module(self):
        data = template()
        edit.rename_module(data, "leg_00_L_MOD", "thigh_00_L_MOD")
        self.assertEqual(data["constraints"][0]["drivers"][1], "thigh_00_R_MOD.end")

    def test_a_graph_has_no_dangling_reference_after_a_rename(self):
        data = template()
        edit.rename_module(data, "pelvis_00_M_MOD", "hips_00_M_MOD")
        self.assertEqual(graph.build_graph(data).problems, [])

    def test_a_name_in_use_or_empty_is_refused(self):
        data = template()
        before = copy.deepcopy(data)
        for bad in ("foot_00_L_MOD", "kneeSpace_00_L_CON", "layout_00_M_MOD", "  "):
            with self.assertRaises(edit.EditError):
                edit.rename_module(data, "leg_00_L_MOD", bad)
        self.assertEqual(data, before)

    def test_name_changes_pairs_old_with_new(self):
        before, after = template(), template()
        edit.rename_module(after, "leg_00_L_MOD", "thigh_00_L_MOD")
        self.assertEqual(edit.name_changes(before, after), {"leg_00_L_MOD": "thigh_00_L_MOD"})


class SideTest(unittest.TestCase):

    def test_the_side_letter_of_the_name_follows_the_side(self):
        data = template()
        name = edit.set_side(data, "leg_00_L_MOD", "Right")
        self.assertEqual(name, "leg_00_R_MOD")
        self.assertEqual(data["rigModules"][1]["side"], "Right")
        self.assertEqual(data["rigModules"][2]["parentStructure"]["ik"], "leg_00_R_MOD.ik")

    def test_a_name_that_breaks_the_convention_keeps_its_name(self):
        data = template()
        data["rigModules"][0]["name"] = "pelvis"
        self.assertEqual(edit.set_side(data, "pelvis", "Left"), "pelvis")
        self.assertEqual(data["rigModules"][0]["side"], "Left")


class FieldTest(unittest.TestCase):

    def test_setting_an_arg_to_none_removes_it(self):
        data = template()
        edit.set_arg(data, "leg_00_L_MOD", "ikFkBlend", None)
        self.assertNotIn("ikFkBlend", data["rigModules"][1]["moduleArgs"])
        edit.set_arg(data, "leg_00_L_MOD", "controlName", "leg")
        self.assertEqual(data["rigModules"][1]["moduleArgs"]["controlName"], "leg")

    def test_removing_the_last_parent_removes_the_structure(self):
        data = template()
        edit.set_parent(data, "foot_00_L_MOD", "parentStructure", "ik", None)
        edit.set_parent(data, "foot_00_L_MOD", "parentStructure", "ankle", None)
        self.assertNotIn("parentStructure", data["rigModules"][2])

    def test_a_parent_can_be_added_to_either_structure(self):
        data = template()
        edit.set_parent(data, "pelvis_00_M_MOD", "matrixParentStructure", "start", "leg_00_L_MOD.end")
        self.assertEqual(data["rigModules"][0]["matrixParentStructure"], {"start": "leg_00_L_MOD.end"})
        with self.assertRaises(edit.EditError):
            edit.set_parent(data, "pelvis_00_M_MOD", "moduleArgs", "start", "x.y")

    def test_an_unknown_module_is_an_error(self):
        with self.assertRaises(edit.EditError):
            edit.set_field(template(), "nope_00_M_MOD", "mirror", True)

    def test_an_empty_rig_field_removes_the_key(self):
        data = template()
        edit.set_rig_field(data, "rigName", "")
        self.assertNotIn("rigName", data)


class AddRemoveTest(unittest.TestCase):

    def test_a_new_module_gets_the_next_free_name(self):
        data = template()
        first = edit.add_module(data, "FkChain")
        second = edit.add_module(data, "FkChain")
        self.assertEqual((first, second), ("fkChain_00_M_MOD", "fkChain_01_M_MOD"))
        entry = data["rigModules"][-1]
        self.assertEqual((entry["moduleType"], entry["side"], entry["moduleArgs"]), ("FkChain", "Center", {}))
        self.assertEqual(edit.add_module(data, "Ribbon"), "ribbon_00_M_MOD")
        self.assertEqual(data["rigModules"][-1]["moduleVersion"], 2)
        self.assertEqual(graph.build_graph(data).problems, [])

    def test_an_unknown_module_type_is_refused(self):
        with self.assertRaises(edit.EditError):
            edit.add_module(template(), "Limb")

    def test_removing_a_module_leaves_no_reference_to_it(self):
        data = template()
        plan = edit.removal_plan(data, "leg_00_L_MOD")
        self.assertEqual(data, template())   # a plan changes nothing
        lines = edit.remove_module(data, "leg_00_L_MOD")
        self.assertEqual(lines, plan)
        self.assertEqual([entry["name"] for entry in data["rigModules"]], ["pelvis_00_M_MOD", "foot_00_L_MOD"])
        foot = data["rigModules"][1]
        self.assertNotIn("parentStructure", foot)
        self.assertNotIn("ikFkDriver", foot["moduleArgs"])
        self.assertEqual(data["constraints"], [])           # its target was on the leg
        self.assertEqual(data["poseSolvers"], [])           # all its targets were on the leg
        self.assertNotIn("leg_00_L_MOD", json.dumps(data))
        self.assertNotIn("leg_00_R_MOD", json.dumps(data))

    def test_removing_a_driver_keeps_the_constraint(self):
        data = template()
        data["rigModules"].append({"moduleType": "SingleJoint", "name": "head_00_M_MOD", "side": "Center", "moduleArgs": {"joint": ["Center", "head"]}})
        data["constraints"].append({"name": "headSpace_00_M_CON", "type": "Orient", "target": "head_00_M_MOD.start",
                                    "drivers": [{"driver": "pelvis_00_M_MOD.end"}, "layout_00_M_MOD.end"]})
        lines = edit.remove_module(data, "pelvis_00_M_MOD")
        self.assertIn("headSpace_00_M_CON loses 1 driver(s).", lines)
        self.assertEqual(data["constraints"][-1]["drivers"], ["layout_00_M_MOD.end"])
        self.assertEqual(graph.build_graph(data).problems, [])

    def test_a_collision_that_names_the_module_goes_with_it(self):
        data = template()
        data["collisions"] = [{"name": "kneePush_00_L_COL", "type": "PushOut", "module": "leg_00_L_MOD", "capsule": [0, 1]}]
        self.assertTrue(any("kneePush_00_L_COL" in line for line in edit.remove_module(data, "leg_00_L_MOD")))
        self.assertEqual(data["collisions"], [])

    def test_removing_a_constraint_touches_nothing_else(self):
        data = template()
        edit.remove_entry(data, "kneeSpace_00_L_CON")
        self.assertEqual(data["constraints"], [])
        self.assertEqual(len(data["rigModules"]), 3)
        with self.assertRaises(edit.EditError):
            edit.remove_entry(data, "kneeSpace_00_L_CON")


class ConnectTest(unittest.TestCase):

    def test_connecting_replaces_the_plugs_parent(self):
        data = template()
        self.assertEqual(edit.connect(data, "leg_00_L_MOD", "start", "foot_00_L_MOD", "ankle"), "parentStructure")
        self.assertEqual(data["rigModules"][1]["parentStructure"]["start"], "foot_00_L_MOD.ankle")

    def test_a_plug_with_no_control_or_shift_uses_the_matrix_structure(self):
        data = template()
        self.assertEqual(edit.connect(data, "leg_00_L_MOD", "ikTarget", "foot_00_L_MOD", "ankle"), "matrixParentStructure")
        self.assertEqual(edit.connect(data, "leg_00_L_MOD", "pole", "pelvis_00_M_MOD", "end", matrix=True), "matrixParentStructure")
        self.assertNotIn("pole", data["rigModules"][1]["parentStructure"])
        self.assertEqual(edit.connect(data, "leg_00_L_MOD", "pole", "pelvis_00_M_MOD", "end"), "parentStructure")
        self.assertNotIn("pole", data["rigModules"][1]["matrixParentStructure"])

    def test_a_module_cannot_be_its_own_parent(self):
        with self.assertRaises(edit.EditError):
            edit.connect(template(), "leg_00_L_MOD", "start", "leg_00_L_MOD", "end")

    def test_disconnecting_clears_both_structures(self):
        data = template()
        edit.disconnect(data, "leg_00_L_MOD", "start")
        self.assertNotIn("start", data["rigModules"][1]["parentStructure"])


class PortsTest(unittest.TestCase):

    def test_a_module_offers_its_ports_before_the_template_uses_them(self):
        node = graph.build_graph({"rigModules": [{"moduleType": "TwoBoneIk", "name": "arm_00_L_MOD", "side": "Left"}]}).nodes["arm_00_L_MOD"]
        self.assertEqual(node.plugs, [])   # nothing is connected: partial mode draws nothing
        self.assertEqual(node.plug_choices[:4], ["start", "ik", "pole", "ikTarget"])
        self.assertIn("settings", node.socket_choices)

    def test_a_ribbon_s_plugs_follow_its_form(self):
        self.assertEqual(args.ports_of("Ribbon", {"anchorJoints": []})[0], ["start", "mid", "end", "settings"])
        self.assertEqual(args.ports_of("Ribbon", {"fkStyle": True})[0], ["start"])
        self.assertEqual(args.ports_of("Ribbon", {})[0], ["start", "end"])

    def test_the_layout_always_offers_its_end(self):
        self.assertEqual(graph.build_graph({}).nodes[graph.LAYOUT_ID].sockets, ["end"])


class ArgTableTest(unittest.TestCase):

    def test_every_module_type_the_editor_adds_has_a_table(self):
        for module_type in graph.MODULE_TYPES:
            if module_type != "Layout":
                self.assertIn(module_type, args.MODULE_ARGS, module_type)

    def test_required_args_are_reported_missing(self):
        self.assertEqual(args.missing_required("Aim", {"aim": ["Left", "eye"]}), ["target", "up"])
        self.assertEqual(args.missing_required("Unknown", {}), [])

    def test_the_table_knows_every_arg_of_the_reference_templates(self):
        path = os.environ.get("RIG_TEMPLATE_REFERENCE", "")
        if not path or not os.path.isfile(path):
            self.skipTest("set RIG_TEMPLATE_REFERENCE to a template.json (viking, solomon) to check the table against it")
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        unknown = sorted({(entry["moduleType"], key) for entry in data.get("rigModules", []) for key in entry.get("moduleArgs", {})
                          if key not in {spec.key for spec in args.spec_for(entry["moduleType"])}})
        self.assertEqual(unknown, [])


class WriterTest(unittest.TestCase):

    def test_the_writer_round_trips_and_keeps_key_order(self):
        data = template()
        self.assertEqual(json.loads(jsonfmt.dumps(data)), data)
        self.assertEqual(list(json.loads(jsonfmt.dumps(data))["rigModules"][1]), list(data["rigModules"][1]))

    def test_value_lists_stay_on_one_line_and_objects_do_not(self):
        text = jsonfmt.dumps({"moduleArgs": {"joints": [["Left", "a"], ["Left", "b"]]}, "list": [{"a": 1}]})
        self.assertIn('"joints": [["Left", "a"], ["Left", "b"]]', text)
        self.assertIn('[\n    {\n', text.split('"list": ')[1].replace('"list": ', ""))

    def test_writing_twice_gives_the_same_text(self):
        once = jsonfmt.dumps(template())
        self.assertEqual(jsonfmt.dumps(json.loads(once)), once)
        self.assertTrue(once.endswith("}\n"))


if __name__ == "__main__":
    unittest.main()
