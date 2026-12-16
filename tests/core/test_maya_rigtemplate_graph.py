"""The rig template graph (bmaya.core.rigtemplate): edges from parentStructure and matrixParentStructure, constraints as pills,
mirror names, the problems found from the file alone, the auto layout, and the sidecar state. No Qt, no Maya.

Run with: mayapy -m unittest discover -s tests/core -p "test_core_rigtemplate*.py"
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rigmodules_plugin
from bmaya.core.rigtemplate import graph as rig_graph
from bmaya.core.rigtemplate import layout


def setUpModule():
    rigmodules_plugin.load()

VIKING = r"C:\Users\bmorgan\Documents\Art\Maya\Projects\test\character\viking\rigs\default\template.json"
SOLOMON = r"C:\Users\bmorgan\Documents\Art\Maya\Projects\test\character\solomon\rigs\default\template.json"


def module(name, module_type="FkChain", side="Center", mirror=False, parents=None, matrix=None, args=None):
    entry = {"moduleType": module_type, "name": name, "side": side, "moduleArgs": args or {}}
    if mirror:
        entry["mirror"] = True
    if parents:
        entry["parentStructure"] = parents
    if matrix:
        entry["matrixParentStructure"] = matrix
    return entry


def template(modules, constraints=()):
    return {"rigName": "default", "rigVersion": 1, "rigTemplateName": "t", "rigAuthor": "a", "rigModules": list(modules),
            "constraints": list(constraints)}


def small():
    return template([
        module("root_00_M_MOD", "SingleJoint", args={"joint": ["Center", "pelvis_00"]}),
        module("spine_00_M_MOD", "Ribbon", parents={"start": "root_00_M_MOD.end"},
               args={"joints": [["Center", "spine_00"], ["Center", "spine_01"], ["Center", "spine_02"]]}),
        module("clavicle_00_L_MOD", side="Left", mirror=True, parents={"start": "spine_00_M_MOD.end"}),
        module("arm_00_L_MOD", "TwoBoneIk", side="Left", mirror=True, parents={"start": "clavicle_00_L_MOD.end"},
               matrix={"ik": "spine_00_M_MOD.bind_0"}),
        module("tail_00_M_MOD"),
    ], [
        {"name": "shoulderSpace_00_L_CON", "type": "Orient", "target": "arm_00_L_MOD.start", "mirror": True,
         "drivers": [{"driver": "layout_00_M_MOD.end", "label": "Layout", "weight": 1.0}, {"driver": "spine_00_M_MOD.end", "label": "Spine"}]},
        {"name": "daggerSpace_00_M_CON", "target": "tail_00_M_MOD.start",
         "drivers": [{"driver": "arm_00_R_MOD.end", "label": "R Hand"}]},
    ])


class GraphTest(unittest.TestCase):

    def edges(self, graph, kind):
        return {(e.source, e.source_port, e.target, e.target_port) for e in graph.edges if e.kind == kind and not e.implicit}

    def test_parent_structure_makes_dag_edges(self):
        graph = rig_graph.build_graph(small())
        self.assertIn(("root_00_M_MOD", "end", "spine_00_M_MOD", "start"), self.edges(graph, rig_graph.DAG))
        self.assertEqual(graph.nodes["spine_00_M_MOD"].plugs[0], "start")   # a Ribbon also offers its end plug
        self.assertIn("end", graph.nodes["root_00_M_MOD"].sockets)

    def test_matrix_parent_is_its_own_edge(self):
        graph = rig_graph.build_graph(small())
        self.assertEqual(self.edges(graph, rig_graph.MATRIX), {("spine_00_M_MOD", "bind_0", "arm_00_L_MOD", "ik")})

    def test_unlisted_plugs_default_to_the_layout_as_implicit_edges(self):
        graph = rig_graph.build_graph(small())
        implicit = {(e.target) for e in graph.edges if e.implicit}
        self.assertEqual(implicit, {"root_00_M_MOD", "tail_00_M_MOD"})

    def test_constraint_is_a_pill_on_its_target_module(self):
        graph = rig_graph.build_graph(small())
        self.assertEqual([node.id for node in graph.pills_for("arm_00_L_MOD")], ["shoulderSpace_00_L_CON"])
        self.assertNotIn("shoulderSpace_00_L_CON", [node.id for node in graph.placed_nodes()])
        drivers = [e for e in graph.edges if e.kind == rig_graph.DRIVER and e.target == "shoulderSpace_00_L_CON"]
        self.assertEqual({(e.source, e.source_port) for e in drivers}, {(rig_graph.LAYOUT_ID, "end"), ("spine_00_M_MOD", "end")})

    def test_a_driver_named_through_the_mirror_goes_to_the_authored_module(self):
        graph = rig_graph.build_graph(small())
        edge = next(e for e in graph.edges if e.kind == rig_graph.DRIVER and e.target == "daggerSpace_00_M_CON")
        self.assertEqual((edge.source, edge.via_mirror), ("arm_00_L_MOD", True))
        self.assertEqual(graph.problems, [])

    def test_a_clean_template_has_no_problems(self):
        self.assertEqual(rig_graph.build_graph(small()).problems, [])

    def test_problems_found_from_the_file(self):
        bad = template([
            module("a_00_M_MOD", parents={"start": "b_00_M_MOD.end"}),
            module("b_00_M_MOD", parents={"start": "a_00_M_MOD.end"}),
            module("c_00_L_MOD", side="Right"),
            module("d_00_M_MOD", parents={"start": "end"}),
            module("e_00_M_MOD", parents={"start": "ghost_00_M_MOD.end"}),
            module("e_00_M_MOD"),
            module("f_00_M_MOD", mirror=True),
            module("layout_00_M_MOD"),
            module("BadName"),
        ], [{"name": "x_00_M_CON", "target": "nope_00_M_MOD.start", "drivers": [{"driver": "ghost_00_M_MOD.end"}]}])
        graph = rig_graph.build_graph(bad)
        text = [f"{p.node_id}: {p.message}" for p in graph.problems]
        joined = "\n".join(text)
        for expected in ("own DAG parent", "does not match side", "module.socket", "no module 'ghost_00_M_MOD'", "Two modules have this name",
                         "Only a Left or Right module can mirror", "reserved", "must follow", "names no module"):
            self.assertIn(expected, joined)
        self.assertTrue(graph.nodes["a_00_M_MOD"].errors)

    def test_summary_lines(self):
        summary = rig_graph.build_graph(small()).nodes["spine_00_M_MOD"].summary
        self.assertEqual(summary, ["joints: spine_00 .. spine_02 (3)"])

    def test_swap_side(self):
        self.assertEqual(rig_graph.swap_side("arm_00_L_MOD"), "arm_00_R_MOD")
        self.assertEqual(rig_graph.swap_side("spine_00_M_MOD"), "spine_00_M_MOD")
        self.assertEqual(rig_graph.base_name("shoulderSpace_00_L_CON"), "shoulderSpace")

    def test_real_templates_have_no_problems_when_present(self):
        for path in (VIKING, SOLOMON):
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as stream:
                graph = rig_graph.build_graph(json.load(stream))
            self.assertEqual(graph.problems, [], path)
            self.assertGreater(len(graph.of_kind(rig_graph.MODULE)), 10)


class LayoutTest(unittest.TestCase):

    def test_columns_follow_parent_depth(self):
        graph = rig_graph.build_graph(small())
        positions = layout.auto_layout(graph, lambda node_id: (172.0, 60.0))
        x = {node_id: position[0] for node_id, position in positions.items()}
        step = 172.0 + layout.COLUMN_GAP
        self.assertEqual(x["root_00_M_MOD"], 0.0)
        self.assertEqual(x["spine_00_M_MOD"], step)
        self.assertEqual(x["clavicle_00_L_MOD"], 2 * step)
        self.assertEqual(x["arm_00_L_MOD"], 3 * step)

    def test_a_wide_node_pushes_the_next_column_right(self):
        graph = rig_graph.build_graph(small())
        wide = {"spine_00_M_MOD": 400.0}
        positions = layout.auto_layout(graph, lambda node_id: (wide.get(node_id, 172.0), 60.0))
        self.assertEqual(positions["clavicle_00_L_MOD"][0], positions["spine_00_M_MOD"][0] + 400.0 + layout.COLUMN_GAP)

    def test_a_loop_does_not_hang(self):
        loop = template([module("a_00_M_MOD", parents={"start": "b_00_M_MOD.end"}), module("b_00_M_MOD", parents={"start": "a_00_M_MOD.end"})])
        positions = layout.auto_layout(rig_graph.build_graph(loop), lambda node_id: (172.0, 60.0))
        self.assertEqual(set(positions), {"a_00_M_MOD", "b_00_M_MOD", rig_graph.LAYOUT_ID})

    def columns(self, modules):
        return layout.depths(rig_graph.build_graph(template(modules)))

    def test_a_loop_is_cut_so_the_module_with_an_outside_parent_comes_first(self):
        """A leg takes its foot's ankle as its IK target and the foot hangs from the leg: the leg (parented to the root) is first."""
        columns = self.columns([
            module("root_00_M_MOD", "SingleJoint"),
            module("foot_00_L_MOD", parents={"start": "leg_00_L_MOD.end"}),
            module("leg_00_L_MOD", parents={"start": "root_00_M_MOD.end", "end": "foot_00_L_MOD.end"})])
        self.assertEqual((columns["root_00_M_MOD"], columns["leg_00_L_MOD"], columns["foot_00_L_MOD"]), (0, 1, 2))
        self.assertEqual(self.columns([module("a_00_M_MOD", parents={"start": "b_00_M_MOD.end"}),
                                       module("b_00_M_MOD", parents={"start": "a_00_M_MOD.end"})]), {"a_00_M_MOD": 0, "b_00_M_MOD": 1})   # no outside parent: the first in the file comes first

    def test_a_matrix_only_child_sits_right_of_its_source_unless_that_makes_a_loop(self):
        columns = self.columns([
            module("root_00_M_MOD", "SingleJoint"),
            module("limb_00_L_MOD", parents={"start": "root_00_M_MOD.end"}),
            module("ribbon_00_L_MOD", "Ribbon", matrix={"start": "limb_00_L_MOD.start", "end": "limb_00_L_MOD.end"}),
            module("head_00_M_MOD", parents={"start": "neck_00_M_MOD.end"}),
            module("neck_00_M_MOD", "Ribbon", parents={"start": "root_00_M_MOD.end"}, matrix={"endFollow": "head_00_M_MOD.start"})])
        self.assertEqual(columns["ribbon_00_L_MOD"], columns["limb_00_L_MOD"] + 1)
        self.assertEqual((columns["neck_00_M_MOD"], columns["head_00_M_MOD"]), (1, 2))   # the head hangs from the neck: its matrix edge back to the neck is not a parent

    def test_viking_limbs_come_first_and_their_ribbons_and_feet_to_the_right(self):
        if not os.path.isfile(VIKING):
            self.skipTest("the viking template is not on this machine")
        with open(VIKING, encoding="utf-8") as stream:
            columns = layout.depths(rig_graph.build_graph(json.load(stream)))
        for limb, follower in (("leg_00_L_MOD", "foot_00_L_MOD"), ("leg_00_L_MOD", "legRibbon_00_L_MOD"), ("arm_00_L_MOD", "armRibbon_00_L_MOD")):
            self.assertLess(columns[limb], columns[follower], f"{follower} is left of {limb}")
        self.assertLess(columns["neck_00_M_MOD"], columns["head_00_M_MOD"])

    def test_nodes_in_a_column_do_not_overlap(self):
        graph = rig_graph.build_graph(small())
        positions = layout.auto_layout(graph, lambda node_id: (172.0, 80.0))
        by_column = {}
        for node_id, (x, y) in positions.items():
            by_column.setdefault(x, []).append(y)
        for ys in by_column.values():
            ys.sort()
            for upper, lower in zip(ys, ys[1:]):
                self.assertGreaterEqual(lower - upper, 80.0)

    def test_state_round_trips_through_the_sidecar(self):
        state = layout.LayoutState({"a": (1.5, 2.5)}, {"a": layout.FULL}, layout.MINIMAL, [layout.Group("Fingers", ["a", "b"], True)], {"a": (300.0, 90.0)})
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "template.json")
            self.assertIsNone(layout.load_state(path))
            saved = layout.save_state(path, state)
            self.assertTrue(saved.endswith("template.layout.json"))
            loaded = layout.load_state(path)
        self.assertEqual(loaded.positions, {"a": (1.5, 2.5)})
        self.assertEqual(loaded.sizes, {"a": (300.0, 90.0)})
        self.assertEqual((loaded.modes, loaded.default_mode), ({"a": layout.FULL}, layout.MINIMAL))
        self.assertEqual([(g.name, g.members, g.collapsed) for g in loaded.groups], [("Fingers", ["a", "b"], True)])

    def test_a_broken_sidecar_is_no_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "template.json")
            with open(layout.sidecar_path(path), "w") as stream:
                stream.write("{not json")
            self.assertIsNone(layout.load_state(path))
            state, warning = layout.read_state(path)
            self.assertIsNone(state)
            self.assertIn("Could not read", warning)   # said, so the next save does not replace it unnoticed
            self.assertEqual(layout.read_state(os.path.join(folder, "none.json")), (None, ""))   # no sidecar is not a problem

    def test_comments_round_trip_and_a_group_can_hold_one(self):
        comment = layout.Comment("#2", "Leg [IK] \"x\"\nline two", (10.04, -3.0), (200.0, 80.0), "blue", True)
        state = layout.LayoutState({"a": (1.0, 2.0)}, groups=[layout.Group("G", ["a", "#2"])], comments=[comment, layout.Comment("#1")])
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "template.json")
            layout.save_state(path, state)
            loaded = layout.load_state(path)
            with open(layout.sidecar_path(path), encoding="utf-8") as stream:
                text = stream.read()
        self.assertEqual([c.id for c in loaded.comments], ["#1", "#2"])   # by id, whatever the order they were made in
        self.assertEqual(loaded.comment("#2"), layout.Comment("#2", "Leg [IK] \"x\"\nline two", (10.0, -3.0), (200.0, 80.0), "blue", True))
        self.assertEqual(loaded.groups[0].members, ["a", "#2"])
        self.assertIn('"a": [1.0, 2.0]', text)   # a position is one line: a moved node is a one-line diff
        loaded.remove_comments({"#2"})
        self.assertEqual(loaded.groups, [])   # the group had two members, one of them the comment

    def test_a_version_1_file_is_taken_forward_and_a_newer_one_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "template.json")
            with open(layout.sidecar_path(path), "w", encoding="utf-8") as stream:
                json.dump({"formatVersion": 1, "positions": {"a": [1, 2]}, "groups": []}, stream)
            state, warning = layout.read_state(path)
            self.assertEqual((state.positions, state.comments, warning), ({"a": (1.0, 2.0)}, [], ""))
            with open(layout.sidecar_path(path), "w", encoding="utf-8") as stream:
                json.dump({"formatVersion": layout.FORMAT_VERSION + 1, "positions": {"a": [5, 6]}, "future": [1]}, stream)
            state, warning = layout.read_state(path)
            self.assertEqual(state.positions, {"a": (5.0, 6.0)})
            self.assertIn("newer", warning)
            self.assertEqual(layout.save_state(path, state), "")
            with open(layout.sidecar_path(path), encoding="utf-8") as stream:
                self.assertIn("future", json.load(stream))   # not overwritten


if __name__ == "__main__":
    unittest.main()
