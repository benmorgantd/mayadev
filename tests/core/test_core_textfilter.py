"""bmaya.core.textfilter, plain Python: the filter of the searchable combo."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

import bmaya.core.textfilter as textfilter

ITEMS = ["armFk_00_L_MOD.start", "armFk_00_R_MOD.start", "spine_00_M_MOD.end", "legIk_00_L_MOD.ik"]


class Filtering(unittest.TestCase):
    def test_a_blank_filter_keeps_everything_in_order(self):
        self.assertEqual(textfilter.filter_items(ITEMS, "  "), ITEMS)

    def test_every_word_must_be_found_in_any_order_ignoring_case(self):
        self.assertEqual(textfilter.filter_items(ITEMS, "START arm"), ITEMS[:2])
        self.assertEqual(textfilter.filter_items(ITEMS, "arm _L_"), [ITEMS[0]])
        self.assertEqual(textfilter.filter_items(ITEMS, "nothing"), [])

    def test_a_prefix_ranks_before_a_part_before_scattered_words(self):
        items = ["x_arm_start", "arm_start_x", "start x arm"]
        self.assertEqual(textfilter.filter_items(items, "arm_start"), ["arm_start_x", "x_arm_start"])
        self.assertEqual(textfilter.rank("start x arm", "arm start"), 2)

    def test_first_exact_ignores_case_and_edges(self):
        self.assertEqual(textfilter.first_exact(ITEMS, " SPINE_00_m_mod.end "), 2)
        self.assertEqual(textfilter.first_exact(ITEMS, "spine"), -1)


if __name__ == "__main__":
    unittest.main()
