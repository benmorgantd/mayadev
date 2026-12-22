"""bmaya.core.asset.guidefields in plain Python: what the Guides tab's properties panel shows for a selection (one value or
mixed, shown or hidden, editable or not), which RigModules command an edit calls, and the status line after a placement change.

Run with tests\\core\\run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.asset import guidefields  # noqa: E402


def chain(name, count=5, placement="pins", fit=None, shapes=None, side="Center"):
    guide = {"name": name, "kind": "chain", "side": side, "jointCount": count, "placement": placement, "warnings": []}
    if placement == "curve":
        guide.update({"fit": fit or "through", "shapeCount": shapes or 3})
    return guide


LIMB = {"name": "arm_00_L_GDE", "kind": "limb", "side": "Left", "jointCount": 3, "warnings": []}


def with_index(guide, index):
    guide["startIndex"] = index
    return guide


def report(guide, **changes):
    base = {"guide": guide, "placement": "curve", "fit": "cv", "jointCount": 5, "shapeCount": 3, "changed": True,
            "errors": [0.0, 0.01, 0.02, 0.01, 0.0], "averageError": 0.008, "maxError": 0.02, "chainLength": 20.0,
            "tolerance": 0.001, "exceedsTolerance": False, "movedChildren": [], "follower": None}
    base.update(changes)
    return base


class FieldViews(unittest.TestCase):

    def test_nothing_selected_hides_every_field(self):
        views = guidefields.field_views([])
        self.assertEqual(set(views), {spec.name for spec in guidefields.FIELDS})
        self.assertFalse(any(view.visible for view in views.values()))

    def test_one_chain_shows_its_values_and_can_be_renamed(self):
        views = guidefields.field_views([chain("tail_00_M_GDE", 7)])
        self.assertEqual((views["name"].state.value, views["name"].editable), ("tail_00_M_GDE", True))
        self.assertEqual((views["jointCount"].state.value, views["placement"].state.value), (7, "pins"))
        self.assertFalse(views["fit"].visible, "a pins chain has no curve fit")
        self.assertFalse(views["shapeCount"].visible)
        self.assertFalse(views["kind"].editable)
        self.assertFalse(views["side"].editable)

    def test_a_curve_chain_shows_its_fit_and_shape_pins(self):
        views = guidefields.field_views([chain("tail_00_M_GDE", 7, "curve", "cv", 4)])
        self.assertEqual((views["fit"].state.value, views["shapeCount"].state.value, views["fit"].visible), ("cv", 4, True))

    def test_several_chains_that_agree_show_one_value_and_that_disagree_say_mixed(self):
        views = guidefields.field_views([chain("a_00_M_GDE", 5), chain("b_00_M_GDE", 5), chain("c_00_M_GDE", 8)])
        self.assertEqual(views["placement"].state.value, "pins")
        self.assertTrue(views["jointCount"].state.mixed)
        self.assertTrue(views["name"].state.mixed)
        self.assertFalse(views["name"].editable, "only one guide is renamed at a time")

    def test_the_start_index_shows_for_a_chain_and_edits_for_one_guide_only(self):
        one = guidefields.field_views([with_index(chain("a_00_M_GDE"), 3)])["startIndex"]
        self.assertEqual((one.state.value, one.visible, one.editable), (3, True, True))
        two = guidefields.field_views([with_index(chain("a_00_M_GDE"), 0), with_index(chain("b_00_M_GDE"), 0)])["startIndex"]
        self.assertEqual((two.state.value, two.editable), (0, False))
        mixed = guidefields.field_views([with_index(chain("a_00_M_GDE"), 0), with_index(chain("b_00_M_GDE"), 3)])["startIndex"]
        self.assertTrue(mixed.state.mixed)
        self.assertFalse(guidefields.field_views([chain("a_00_M_GDE")])["startIndex"].visible, "an older plugin does not report it")
        self.assertFalse(guidefields.field_views([LIMB])["startIndex"].visible)

    def test_the_curve_fields_are_the_curve_chains_alone(self):
        guides = [chain("a_00_M_GDE", 6, "curve", "cv", 4), chain("b_00_M_GDE", 6), chain("c_00_M_GDE", 6, "curve", "cv", 4)]
        views = guidefields.field_views(guides)
        self.assertTrue(views["placement"].state.mixed)
        self.assertEqual((views["fit"].state.value, views["shapeCount"].state.value), ("cv", 4), "the pins chain does not make it mixed")
        guides[2].update({"fit": "through", "shapeCount": 5})
        views = guidefields.field_views(guides)
        self.assertTrue(views["fit"].state.mixed and views["shapeCount"].state.mixed)

    def test_a_limb_among_chains_leaves_the_chain_fields_to_the_chains(self):
        views = guidefields.field_views([LIMB, chain("a_00_M_GDE", 5)])
        self.assertEqual(views["jointCount"].state.value, 5)
        self.assertTrue(views["kind"].state.mixed)
        self.assertEqual(guidefields.field_views([LIMB])["jointCount"].visible, False)

    def test_the_note_says_which_guides_an_edit_leaves_alone(self):
        self.assertEqual(guidefields.selection_note([chain("a_00_M_GDE")]), "")
        self.assertEqual(guidefields.selection_note([chain("a_00_M_GDE"), chain("b_00_M_GDE")]), "")
        self.assertIn("2 chain(s) of the 3", guidefields.selection_note([LIMB, chain("a_00_M_GDE"), chain("b_00_M_GDE")]))
        note = guidefields.selection_note([chain("a_00_M_GDE", 5, "curve"), chain("b_00_M_GDE")])
        self.assertIn("1 curve chain(s) of the 2", note)


class PlanEdit(unittest.TestCase):

    def test_a_joint_count_is_one_call_per_chain_that_differs_and_skips_other_kinds(self):
        guides = [LIMB, chain("a_00_M_GDE", 5), chain("b_00_M_GDE", 8)]
        calls = guidefields.plan_edit(guides, "jointCount", 8)
        self.assertEqual(calls, [guidefields.Call("setRigGuideJointCount", "a_00_M_GDE", {"jointCount": 8})])

    def test_switching_chains_to_curve_calls_placement_on_each_pins_chain(self):
        guides = [chain("a_00_M_GDE"), chain("b_00_M_GDE", 5, "curve"), chain("c_00_M_GDE")]
        calls = guidefields.plan_edit(guides, "placement", "curve")
        self.assertEqual([(call.command, call.guide, call.flags) for call in calls],
                         [("setRigGuidePlacement", "a_00_M_GDE", {"placement": "curve"}),
                          ("setRigGuidePlacement", "c_00_M_GDE", {"placement": "curve"})])

    def test_back_to_pins_changes_only_the_curve_chains(self):
        calls = guidefields.plan_edit([chain("a_00_M_GDE"), chain("b_00_M_GDE", 5, "curve")], "placement", "pins")
        self.assertEqual([call.guide for call in calls], ["b_00_M_GDE"])

    def test_the_fit_and_the_shape_count_change_curve_chains_alone(self):
        guides = [chain("a_00_M_GDE"), chain("b_00_M_GDE", 8, "curve", "cv", 4), chain("c_00_M_GDE", 8, "curve", "through", 5)]
        self.assertEqual([(c.guide, c.flags) for c in guidefields.plan_edit(guides, "fit", "cv")],
                         [("c_00_M_GDE", {"curveFit": "cv"})])
        self.assertEqual([(c.guide, c.flags) for c in guidefields.plan_edit(guides, "shapeCount", 5)],
                         [("b_00_M_GDE", {"shapeCount": 5})])

    def test_a_rename_is_for_one_guide_and_a_same_name_is_nothing(self):
        self.assertEqual(guidefields.plan_edit([chain("a_00_M_GDE")], "name", "b_00_M_GDE"),
                         [guidefields.Call("renameRigGuide", "a_00_M_GDE", {"name": "b_00_M_GDE"})])
        self.assertEqual(guidefields.plan_edit([chain("a_00_M_GDE")], "name", "a_00_M_GDE"), [])
        self.assertEqual(guidefields.plan_edit([chain("a_00_M_GDE"), chain("b_00_M_GDE")], "name", "c_00_M_GDE"), [])

    def test_an_edit_that_changes_nothing_is_an_empty_plan_and_an_unknown_field_is_an_error(self):
        self.assertEqual(guidefields.plan_edit([chain("a_00_M_GDE", 5)], "jointCount", 5), [])
        self.assertEqual(guidefields.plan_edit([LIMB], "placement", "curve"), [])
        with self.assertRaises(ValueError):
            guidefields.plan_edit([LIMB], "side", "Right")


class StartIndexAndClashes(unittest.TestCase):

    def test_a_start_index_edit_calls_the_command_for_one_chain_only(self):
        calls = guidefields.plan_edit([with_index(chain("a_00_M_GDE"), 0)], "startIndex", 3)
        self.assertEqual([(c.command, c.guide, c.flags) for c in calls], [("setRigGuideStartIndex", "a_00_M_GDE", {"startIndex": 3})])
        self.assertEqual(guidefields.plan_edit([with_index(chain("a_00_M_GDE"), 3)], "startIndex", 3), [])
        self.assertEqual(guidefields.plan_edit([with_index(chain("a_00_M_GDE"), 0), with_index(chain("b_00_M_GDE"), 0)], "startIndex", 3), [])

    def test_only_the_new_clashes_are_reported_and_other_warnings_are_not_clashes(self):
        old = [dict(chain("a_00_M_GDE"), warnings=["pins 2 and 3 are in the same place", "makes the joint arm_01_M_JNT that b_03_M_GDE makes too"])]
        new = old + [dict(chain("b_03_M_GDE"), warnings=["makes the joint arm_04_M_JNT that a_00_M_GDE makes too"])]
        self.assertEqual(guidefields.new_clashes(old, new), ["b_03_M_GDE: makes the joint arm_04_M_JNT that a_00_M_GDE makes too"])
        self.assertEqual(guidefields.new_clashes(new, new), [])
        self.assertEqual(len(guidefields.clashes(old)), 1)

    def test_the_warning_text_lists_the_selected_guides_warnings_and_counts_the_rest(self):
        guides = [dict(chain("a_00_M_GDE"), warnings=["w%d" % i for i in range(6)])]
        text = guidefields.warning_text(guides)
        self.assertEqual(text.splitlines()[0], "a_00_M_GDE: w0")
        self.assertEqual(text.splitlines()[-1], "and 2 more (see the Guides list)")
        self.assertEqual(guidefields.warning_text([chain("b_00_M_GDE")]), "")


class Summary(unittest.TestCase):

    def test_the_summary_gives_each_guides_average_error_and_flags_one_over_the_tolerance(self):
        import json
        text = guidefields.placement_summary([json.dumps(report("a_00_M_GDE")), json.dumps(report("b_00_M_GDE", exceedsTolerance=True, averageError=0.5))])
        self.assertEqual(text, "Changed 2 guide(s). Average joint error: a_00_M_GDE 0.008 (0.04%), !! b_00_M_GDE 0.5 (2.5%)")

    def test_a_result_that_changed_nothing_or_is_not_a_report_says_nothing_changed(self):
        import json
        self.assertEqual(guidefields.placement_summary([json.dumps(report("a_00_M_GDE", changed=False)), "a_00_M_GDE", None]), "Nothing changed.")
        self.assertEqual(guidefields.placement_summary([]), "Nothing changed.")

    def test_the_flag_is_worked_out_when_the_report_has_none(self):
        self.assertTrue(guidefields.exceeds_tolerance({"averageError": 0.05, "chainLength": 10.0}))
        self.assertFalse(guidefields.exceeds_tolerance({"averageError": 0.005, "chainLength": 10.0}))
        self.assertFalse(guidefields.exceeds_tolerance({"averageError": 0.5, "chainLength": 10.0, "exceedsTolerance": False}))


if __name__ == "__main__":
    unittest.main()
