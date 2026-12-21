"""bmaya.core.asset.guidefields in plain Python: what the Guides tab's properties panel shows for a selection (one value or
mixed, shown or hidden, editable or not), which RigModules command an edit calls, and the text of a placement preview.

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


class Describe(unittest.TestCase):

    def test_a_report_lists_each_joints_error_and_flags_an_average_over_the_tolerance(self):
        previews = [guidefields.Preview("a_00_M_GDE", report("a_00_M_GDE")),
                    guidefields.Preview("b_00_M_GDE", report("b_00_M_GDE", exceedsTolerance=True, averageError=0.5,
                                                             movedChildren=["tip_00_M_GDE"], follower="b_00_R_GDE"))]
        text = guidefields.describe_placement(previews)
        self.assertIn("Change 2 chain(s), 1 with an average error over the tolerance.", text)
        self.assertIn("\na_00_M_GDE: curve (cv, 3 shape pins), 5 joints", text)
        self.assertIn("!! b_00_M_GDE: curve (cv, 3 shape pins), 5 joints", text)
        self.assertNotIn("!! a_00_M_GDE", text)
        self.assertIn("0: 0", text)
        self.assertIn("2: 0.02", text)
        self.assertIn("moves with it: tip_00_M_GDE", text)
        self.assertIn("also changes: b_00_R_GDE", text)
        self.assertIn("Applying is still allowed", text)

    def test_the_flag_is_worked_out_when_the_report_has_none(self):
        self.assertTrue(guidefields.exceeds_tolerance({"averageError": 0.05, "chainLength": 10.0}))
        self.assertFalse(guidefields.exceeds_tolerance({"averageError": 0.005, "chainLength": 10.0}))
        self.assertFalse(guidefields.exceeds_tolerance({"averageError": 0.5, "chainLength": 10.0, "exceedsTolerance": False}))

    def test_a_refused_guide_and_an_unchanged_one_are_named_and_skipped_when_applying(self):
        previews = [guidefields.Preview("a_00_M_GDE", report("a_00_M_GDE")),
                    guidefields.Preview("b_00_R_GDE", error="Change the Left guide."),
                    guidefields.Preview("c_00_M_GDE", report("c_00_M_GDE", changed=False))]
        text = guidefields.describe_placement(previews)
        self.assertIn("Skipped b_00_R_GDE: Change the Left guide.", text)
        self.assertIn("Already as asked: c_00_M_GDE", text)
        calls = [guidefields.Call("setRigGuidePlacement", name, {"placement": "curve"}) for name in ("a_00_M_GDE", "b_00_R_GDE", "c_00_M_GDE")]
        self.assertEqual([call.guide for call in guidefields.applicable(calls, previews)], ["a_00_M_GDE"])

    def test_a_curve_to_pins_report_says_pins_and_nothing_to_change_says_so(self):
        text = guidefields.describe_placement([guidefields.Preview("a_00_M_GDE", report("a_00_M_GDE", placement="pins", fit=None,
                                                                                       errors=[], averageError=0.0))])
        self.assertIn("a_00_M_GDE: pins, 5 joints", text)
        self.assertEqual(guidefields.describe_placement([]), "Nothing would change.")


if __name__ == "__main__":
    unittest.main()
