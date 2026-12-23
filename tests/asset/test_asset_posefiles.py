"""bmaya.core.asset.posefiles in plain Python: which file a pose solver uses and how that file stands.

Run with tests/asset/run.bat, or: python -m unittest discover -s tests/asset -p "test_asset_*.py"
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.asset import posefiles  # noqa: E402
from bmaya.core.asset.posefiles import SolverData, TemplateSolver  # noqa: E402

RAISE = {"name": "raise90", "drivers": {"armFk_00_L_MOD.start": {"rotate": [0, 0, 90]}},
         "fixups": {"deltoid_00_L_MOD.start": {"translate": [0, 0.4, 0]}}, "controlPose": {"armFk_00_L_CTRL": {"rotateZ": 90}}}


def solver(name="shoulderFix_00_L_CON", poses=(RAISE,), drivers=("armFk_00_L_MOD.start",), targets=("deltoid_00_L_MOD.start",)):
    return SolverData(f"hero_body:{name}", name, tuple(drivers), tuple(targets), tuple(poses))


class PoseFilesTests(unittest.TestCase):
    def setUp(self):
        self.asset = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.asset, True)

    @staticmethod
    def read_bytes(path):
        with open(path, "rb") as handle:
            return handle.read()

    def write(self, relative, poses=(RAISE,), raw=None):
        path = os.path.join(self.asset, *relative.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(raw if raw is not None else json.dumps({"version": 1, "poses": list(poses)}))
        return path

    def file(self, entries=None, **kwargs):
        return posefiles.solver_file(self.asset, "poses", solver(**kwargs), entries or {})

    def test_a_pose_whose_drivers_are_not_an_object_is_an_unreadable_file_not_a_crash(self):
        for bad in ({"name": "a", "drivers": 5}, {"name": "a", "fixups": ["x"]}, {"name": "a", "combo": "ab"}):
            path = self.write("poses/shoulderFix_00_L_CON.rigposes.json", poses=[bad])
            found = self.file()
            self.assertEqual(found.state, posefiles.UNREADABLE, bad)
            os.remove(path)

    def test_a_solver_with_no_template_entry_uses_its_name_in_the_poses_folder(self):
        found = self.file()
        self.assertEqual((found.relative, found.source, found.state), ("poses/shoulderFix_00_L_CON.rigposes.json", "default", posefiles.NO_FILE))
        self.assertEqual(found.path, os.path.normpath(os.path.join(self.asset, "poses", "shoulderFix_00_L_CON.rigposes.json")))

    def test_the_template_poseFile_wins_and_a_named_file_that_is_missing_is_a_problem(self):
        entries = {"shoulderFix_00_L_CON": TemplateSolver("shoulderFix_00_L_CON", "poses/shoulder.rigposes.json")}
        found = self.file(entries)
        self.assertEqual((found.relative, found.source, found.state), ("poses/shoulder.rigposes.json", "template", posefiles.MISSING))
        self.assertIn("build fails", found.detail)
        self.write("poses/shoulder.rigposes.json")
        self.assertEqual(self.file(entries).state, posefiles.MATCHES)

    def test_a_template_entry_with_no_poseFile_uses_the_default_name(self):
        found = self.file({"shoulderFix_00_L_CON": TemplateSolver("shoulderFix_00_L_CON")})
        self.assertEqual((found.source, found.state), ("default", posefiles.NO_FILE))

    def test_a_file_the_scene_has_edited_since_differs_within_a_tolerance(self):
        self.write("poses/shoulderFix_00_L_CON.rigposes.json")
        near = dict(RAISE, fixups={"deltoid_00_L_MOD.start": {"translate": [0, 0.4 + 1e-9, 0]}})
        self.assertEqual(self.file(poses=(near,)).state, posefiles.MATCHES)
        moved = dict(RAISE, fixups={"deltoid_00_L_MOD.start": {"translate": [0, 0.5, 0]}})
        found = self.file(poses=(moved,))
        self.assertEqual((found.state, found.poses), (posefiles.DIFFERS, 1))
        self.assertEqual(self.file(poses=(RAISE, {"name": "empty"})).state, posefiles.DIFFERS, "a pose added in the scene")

    def test_a_pose_left_out_of_a_file_key_set_compares_as_empty(self):
        bare = {"name": "slot"}
        self.write("poses/shoulderFix_00_L_CON.rigposes.json", poses=(bare,))
        self.assertEqual(self.file(poses=({"name": "slot", "drivers": {}, "fixups": {}, "combo": []},)).state, posefiles.MATCHES)

    def test_a_file_that_names_ids_the_solver_lacks_is_stale(self):
        self.write("poses/shoulderFix_00_L_CON.rigposes.json")
        found = self.file(drivers=("legFk_00_L_MOD.start",), poses=())
        self.assertEqual(found.state, posefiles.STALE)
        self.assertIn("armFk_00_L_MOD.start", found.detail)
        self.assertTrue(found.loads, "a stale file still loads: the command drops the ids and reports idMismatch")
        # ids the file does not name are at rest, so a solver with more ids than the file is not stale
        self.assertEqual(self.file(drivers=("armFk_00_L_MOD.start", "spine_00_M_MOD.end")).state, posefiles.MATCHES)

    def test_a_file_that_is_not_a_pose_file_is_unreadable(self):
        for raw in ("{not json", "[]", json.dumps({"poses": [1]}), json.dumps({"version": 1})):
            self.write("poses/shoulderFix_00_L_CON.rigposes.json", raw=raw)
            found = self.file()
            self.assertEqual(found.state, posefiles.UNREADABLE, raw)
            self.assertFalse(found.loads)
            self.assertTrue(found.writes, "Save can replace it")

    def test_a_template_mirror_uses_its_sources_file_and_is_not_written(self):
        entries = {"shoulderFix_00_L_CON": TemplateSolver("shoulderFix_00_L_CON", "poses/shoulder.rigposes.json", mirror=True)}
        twin = posefiles.solver_file(self.asset, "poses", solver("shoulderFix_00_R_CON"), entries)
        self.assertEqual((twin.state, twin.relative, twin.source), (posefiles.MIRRORED, "poses/shoulder.rigposes.json", "mirror"))
        self.assertFalse(twin.writes)
        self.assertFalse(twin.loads)
        self.assertEqual(posefiles.twin_name("noSide_00_M_CON"), None)
        self.assertEqual(posefiles.twin_name("a_00_R_CON"), "a_00_L_CON")

    def test_a_report_counts_each_state_and_says_what_the_template_lists_that_the_scene_lacks(self):
        self.write("poses/a_00_L_CON.rigposes.json")
        report = posefiles.assess(self.asset, "poses", [solver("a_00_L_CON"), solver("b_00_L_CON")],
                                  {"c_00_L_CON": TemplateSolver("c_00_L_CON")})
        self.assertEqual(report.summary, "2 solvers: 1 saved, 1 not saved")
        self.assertFalse(report.has_problem)
        self.assertEqual(report.not_in_scene, ("c_00_L_CON",))
        self.assertIn("In the template, not in the scene: c_00_L_CON", report.detail)
        self.assertEqual(posefiles.assess(self.asset, "poses", [], {}).summary, "no pose solvers in the scene")
        entries = {"b_00_L_CON": TemplateSolver("b_00_L_CON", "poses/b.rigposes.json")}
        self.assertTrue(posefiles.assess(self.asset, "poses", [solver("b_00_L_CON")], entries).has_problem, "a missing named file")

    def test_the_template_is_read_and_never_written(self):
        path = self.write("rigs/body/template.json", raw=json.dumps({"poseSolvers": [
            {"name": "a_00_L_CON", "poseFile": "poses/a.rigposes.json", "mirror": True}, {"name": "b_00_M_CON"}, {"poseFile": "x"}, 5]}))
        before = self.read_bytes(path)
        entries = posefiles.template_solvers(path)
        self.assertEqual(entries, {"a_00_L_CON": TemplateSolver("a_00_L_CON", "poses/a.rigposes.json", True),
                                   "b_00_M_CON": TemplateSolver("b_00_M_CON")})
        self.assertEqual(self.read_bytes(path), before)
        self.assertEqual(posefiles.template_solvers(os.path.join(self.asset, "nope.json")), {})
        self.assertEqual(posefiles.template_solvers(self.write("rigs/body/bad.json", raw="{")), {})

    def test_paths_are_written_as_a_template_writes_them(self):
        path = os.path.join(self.asset, "poses", "a.rigposes.json")
        self.assertEqual(posefiles.relative_to(self.asset, path), "poses/a.rigposes.json")
        self.assertEqual(posefiles.resolve(self.asset, "poses/a.rigposes.json"), os.path.normpath(path))
        self.assertEqual(posefiles.poses_folder_files(os.path.join(self.asset, "poses")), [])
        self.write("poses/b.rigposes.json")
        self.write("poses/readme.txt", raw="x")
        self.assertEqual(posefiles.poses_folder_files(os.path.join(self.asset, "poses")), ["b.rigposes.json"])


if __name__ == "__main__":
    unittest.main()
