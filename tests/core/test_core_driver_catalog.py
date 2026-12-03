"""The Add Driver picker's rules: building entries from candidates, the search, grouping, mirroring and suggestions
(RigModules design/control-constraints-mayadev-proposal.md). Plain Python.

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import dataclasses
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

import bmaya.core.driver_catalog as catalog  # noqa: E402


@dataclasses.dataclass
class Control:
    """The fields of rigmodules.query.RigControl that the catalog reads."""

    node: str
    module: str
    module_type: str
    side: str
    usage: str
    mirror: str | None = None


CONTROLS = [
    Control("hero:spine_00_M_CTRL", "hero:spine_00_M_MOD", "Ribbon", "Center", "spine", "hero:spine_00_M_CTRL"),
    Control("hero:head_00_M_CTRL", "hero:spine_00_M_MOD", "Ribbon", "Center", "head", "hero:head_00_M_CTRL"),
    Control("hero:wrist_00_L_CTRL", "hero:arm_00_L_MOD", "TwoBoneIk", "Left", "wrist", "hero:wrist_00_R_CTRL"),
    Control("hero:wrist_00_R_CTRL", "hero:arm_00_R_MOD", "TwoBoneIk", "Right", "wrist", "hero:wrist_00_L_CTRL"),
]
IDS = ["spine_00_M_MOD.spine_00_M", "spine_00_M_MOD.head_00_M", "spine_00_M_MOD.end", "spine_00_M_MOD.index_0",
       "arm_00_L_MOD.wrist_00_L", "arm_00_L_MOD.end", "arm_00_R_MOD.wrist_00_R", "arm_00_R_MOD.end", "prop_00_M_MOD.start"]


def entries(driven=()):
    colors = {"hero:wrist_00_L_CTRL": (0.1, 0.2, 1.0)}
    return catalog.build_entries("hero", IDS, CONTROLS, colors, driven)


def by_id(all_entries):
    return {entry.id: entry for entry in all_entries}


class Names(unittest.TestCase):

    def test_names_lose_their_namespace_and_suffix(self):
        self.assertEqual(catalog.leaf_name("|a|hero:b"), "b")
        self.assertEqual(catalog.strip_type_suffix("spine_00_M_CTRL"), "spine_00_M")
        self.assertEqual(catalog.strip_type_suffix("end"), "end")
        self.assertEqual(catalog.module_label("hero:arm_00_L_MOD"), "arm_00_L")
        self.assertEqual(catalog.split_id("hero:arm_00_L_MOD.end"), ("hero:arm_00_L_MOD", "end"))


class BuildEntries(unittest.TestCase):

    def test_a_control_id_is_a_control_entry_with_its_type_side_usage_and_colour(self):
        entry = by_id(entries())["arm_00_L_MOD.wrist_00_L"]
        self.assertEqual((entry.kind, entry.module, entry.module_type, entry.side, entry.usage, entry.node),
                         ("control", "arm_00_L_MOD", "TwoBoneIk", "Left", "wrist", "hero:wrist_00_L_CTRL"))
        self.assertEqual(entry.color, (0.1, 0.2, 1.0))

    def test_a_socket_takes_its_modules_side_and_type_and_has_no_colour(self):
        entry = by_id(entries())["arm_00_L_MOD.end"]
        self.assertEqual((entry.kind, entry.side, entry.module_type, entry.node, entry.color), ("socket", "Left", "TwoBoneIk", "", None))

    def test_a_module_with_no_controls_is_center_with_no_type(self):
        entry = by_id(entries())["prop_00_M_MOD.start"]
        self.assertEqual((entry.kind, entry.side, entry.module_type), ("socket", "Center", ""))

    def test_a_driven_id_is_marked(self):
        found = by_id(entries(driven=["spine_00_M_MOD.end"]))
        self.assertTrue(found["spine_00_M_MOD.end"].driven)
        self.assertFalse(found["spine_00_M_MOD.head_00_M"].driven)


class Search(unittest.TestCase):

    def ids(self, **query):
        return [entry.id for entry in entries() if catalog.matches(entry, catalog.Query(**query))]

    def test_every_word_must_match_somewhere_in_the_entry(self):
        self.assertEqual(self.ids(text="arm L wrist"), ["arm_00_L_MOD.wrist_00_L"])
        self.assertEqual(self.ids(text="ribbon head"), ["spine_00_M_MOD.head_00_M"])
        self.assertEqual(self.ids(text="HERO nothing"), [])

    def test_a_short_word_must_start_a_word_so_L_is_not_every_entry_with_an_l_in_it(self):
        self.assertEqual(self.ids(text="L"), ["arm_00_L_MOD.wrist_00_L", "arm_00_L_MOD.end"])
        self.assertEqual(self.ids(text="r wrist"), ["arm_00_R_MOD.wrist_00_R"])

    def test_a_module_name_shows_all_of_its_entries(self):
        self.assertEqual(self.ids(text="spine_00_M_MOD"), ["spine_00_M_MOD.spine_00_M", "spine_00_M_MOD.head_00_M", "spine_00_M_MOD.end"])

    def test_the_side_buttons_filter_sides(self):
        self.assertEqual(self.ids(text="wrist", sides=frozenset({"Right"})), ["arm_00_R_MOD.wrist_00_R"])
        self.assertEqual(self.ids(text="wrist", sides=frozenset()), [])

    def test_the_type_filter_takes_a_set_and_an_empty_set_is_every_type(self):
        self.assertEqual(self.ids(text="wrist", module_types=frozenset({"Ribbon"})), [])
        self.assertEqual(self.ids(text="wrist", module_types=frozenset({"TwoBoneIk", "Ribbon"})),
                         ["arm_00_L_MOD.wrist_00_L", "arm_00_R_MOD.wrist_00_R"])

    def test_noise_and_sockets_hide_by_their_boxes(self):
        self.assertNotIn("spine_00_M_MOD.index_0", self.ids())
        self.assertIn("spine_00_M_MOD.index_0", self.ids(hide_noise=False))
        self.assertFalse([i for i in self.ids(show_sockets=False) if i.endswith((".end", ".start"))])

    def test_searching_means_text_or_a_type_filter(self):
        self.assertFalse(catalog.Query().is_searching)
        self.assertTrue(catalog.Query(text="arm").is_searching)
        self.assertTrue(catalog.Query(module_types=frozenset({"Ribbon"})).is_searching)


class Grouping(unittest.TestCase):

    def test_groups_by_rig_then_side_then_module_with_controls_ahead_of_sockets(self):
        groups = catalog.group_entries(entries())
        self.assertEqual([group.rig for group in groups], ["hero"])
        hero = groups[0]
        self.assertEqual(list(hero.sides), ["Right", "Center", "Left"])
        center = hero.sides["Center"]
        self.assertEqual([module.module for module in center], ["spine_00_M_MOD", "prop_00_M_MOD"])
        self.assertEqual([entry.name for entry in center[0].entries], ["spine_00_M", "head_00_M", "end"])   # index_0 is hidden
        self.assertEqual((hero.shown, hero.total), (len(IDS) - 1, len(IDS)))

    def test_a_rig_with_no_match_is_listed_with_shown_zero(self):
        group = catalog.group_entries(entries(), catalog.Query(text="zzz"))[0]
        self.assertEqual((group.shown, group.total), (0, len(IDS)))
        self.assertTrue(all(not modules for modules in group.sides.values()))

    def test_several_rigs_keep_their_order(self):
        other = catalog.build_entries("sword", ["blade_00_M_MOD.end"], [])
        groups = catalog.group_entries(entries() + other, catalog.Query(text="end"))
        self.assertEqual([(group.rig, group.shown) for group in groups], [("hero", 3), ("sword", 1)])


class Mirror(unittest.TestCase):

    def test_a_control_driver_mirrors_to_its_controls_mirror(self):
        self.assertEqual(catalog.mirror_driver_id("arm_00_L_MOD.wrist_00_L", CONTROLS), "arm_00_R_MOD.wrist_00_R")

    def test_a_socket_mirrors_into_the_module_its_controls_mirror_into(self):
        self.assertEqual(catalog.mirror_driver_id("arm_00_L_MOD.end", CONTROLS), "arm_00_R_MOD.end")

    def test_a_center_driver_and_an_unknown_module_have_no_mirror(self):
        self.assertIsNone(catalog.mirror_driver_id("spine_00_M_MOD.head_00_M", CONTROLS))
        self.assertIsNone(catalog.mirror_driver_id("spine_00_M_MOD.end", CONTROLS))
        self.assertIsNone(catalog.mirror_driver_id("prop_00_M_MOD.start", CONTROLS))

    def test_a_namespace_in_the_id_is_kept(self):
        self.assertEqual(catalog.mirror_driver_id("hero:arm_00_L_MOD.wrist_00_L", CONTROLS), "hero:arm_00_R_MOD.wrist_00_R")


class Suggestions(unittest.TestCase):

    def test_mirrored_drivers_come_first_then_recents_then_head_by_usage(self):
        picked = catalog.suggest(entries(), mirrored_ids=["arm_00_R_MOD.wrist_00_R"], recents=["spine_00_M_MOD.end"])
        self.assertEqual([entry.id for entry in picked], ["arm_00_R_MOD.wrist_00_R", "spine_00_M_MOD.end", "spine_00_M_MOD.head_00_M"])

    def test_a_driven_entry_an_unknown_id_and_a_repeat_are_left_out(self):
        picked = catalog.suggest(entries(driven=["spine_00_M_MOD.head_00_M"]),
                                 mirrored_ids=["gone_MOD.x", "spine_00_M_MOD.end"], recents=["spine_00_M_MOD.end"])
        self.assertEqual([entry.id for entry in picked], ["spine_00_M_MOD.end"])

    def test_the_list_stops_at_the_limit(self):
        self.assertEqual(len(catalog.suggest(entries(), recents=IDS, limit=3)), 3)


class Selection(unittest.TestCase):

    def test_selected_controls_become_ids_in_order_and_other_nodes_are_left_out(self):
        ids = catalog.ids_for_nodes(entries(), ["hero:head_00_M_CTRL", "hero:wrist_00_L_CTRL", "|group1", "hero:wrist_00_L_CTRL"])
        self.assertEqual(ids, ["spine_00_M_MOD.head_00_M", "arm_00_L_MOD.wrist_00_L"])

    def test_a_driven_control_is_left_out(self):
        self.assertEqual(catalog.ids_for_nodes(entries(driven=["arm_00_L_MOD.wrist_00_L"]), ["hero:wrist_00_L_CTRL"]), [])


if __name__ == "__main__":
    unittest.main()
