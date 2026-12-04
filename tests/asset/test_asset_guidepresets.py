"""bmaya.core.asset.guidepresets in plain Python: the shipped and user guide preset folders, their names, and the rules
that keep a shipped preset read-only (RigModules D93).

Run with tests/asset/run.bat, or: python -m unittest discover -s tests/asset -p "test_asset_*.py"
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.asset import guidepresets  # noqa: E402


class GuidePresets(unittest.TestCase):

    def setUp(self):
        temp = tempfile.mkdtemp(prefix="bmaya_guide_presets_")
        self.addCleanup(shutil.rmtree, temp, True)
        self.project = os.path.join(temp, "project")
        self.shipped = os.path.join(temp, "shipped")
        self.shipped_two = os.path.join(temp, "shipped_two")
        for folder in (self.project, self.shipped, self.shipped_two):
            os.makedirs(folder)
        patcher = mock.patch.dict(os.environ, {guidepresets.SHIPPED_ENV: os.pathsep.join((self.shipped, self.shipped_two))})
        patcher.start()
        self.addCleanup(patcher.stop)

    def touch(self, folder, name):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{}")
        return path

    def test_the_user_folder_is_in_the_project_outside_any_code_repository(self):
        self.assertEqual(guidepresets.user_folder(self.project), os.path.join(self.project, "presets", "rigging", "guides"))
        self.assertEqual(guidepresets.user_path(self.project, "wing"), os.path.join(self.project, "presets", "rigging", "guides", "wing.json"))

    def test_presets_list_the_shipped_folders_then_the_users_and_a_name_in_both_shows_twice(self):
        self.touch(self.shipped, "finger.json")
        self.touch(self.shipped_two, "tail.json")
        self.touch(self.shipped, "notes.txt")
        self.touch(guidepresets.user_folder(self.project), "finger.json")
        self.touch(guidepresets.user_folder(self.project), "wing.json")
        listed = [(preset.name, preset.source) for preset in guidepresets.list_presets(self.project)]
        self.assertEqual(listed, [("finger", "shipped"), ("tail", "shipped"), ("finger", "user"), ("wing", "user")])

    def test_no_project_or_no_shipped_folder_lists_what_there_is(self):
        self.assertEqual(guidepresets.list_presets(self.project), [])
        self.assertEqual(guidepresets.list_presets(None), [])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(guidepresets.SHIPPED_ENV)
            self.touch(guidepresets.user_folder(self.project), "wing.json")
            self.assertEqual([preset.name for preset in guidepresets.list_presets(self.project)], ["wing"])

    def test_a_name_starts_with_a_letter_and_has_no_path_in_it(self):
        for name in ("wing", "Wing 2", "wing_left-01"):
            self.assertEqual(guidepresets.require_name(name), name)
        for name in ("", "1wing", "../wing", "a/b", "a\\b", "wing.json", None):
            with self.assertRaises(guidepresets.PresetError, msg=repr(name)):
                guidepresets.require_name(name)

    def test_a_shipped_preset_cannot_be_deleted_or_renamed_and_a_user_one_can(self):
        shipped = guidepresets.Preset("finger", guidepresets.SHIPPED, self.touch(self.shipped, "finger.json"))
        with self.assertRaisesRegex(guidepresets.PresetError, "shipped"):
            guidepresets.delete_user_preset(shipped)
        with self.assertRaisesRegex(guidepresets.PresetError, "shipped"):
            guidepresets.rename_user_preset(self.project, shipped, "claw")
        self.assertTrue(os.path.isfile(shipped.path))

        user = guidepresets.Preset("wing", guidepresets.USER, self.touch(guidepresets.user_folder(self.project), "wing.json"))
        renamed = guidepresets.rename_user_preset(self.project, user, "pinion")
        self.assertEqual((renamed.name, os.path.isfile(renamed.path), os.path.exists(user.path)), ("pinion", True, False))
        self.touch(guidepresets.user_folder(self.project), "claw.json")
        with self.assertRaisesRegex(guidepresets.PresetError, "already"):
            guidepresets.rename_user_preset(self.project, renamed, "claw")
        guidepresets.delete_user_preset(renamed)
        self.assertFalse(os.path.exists(renamed.path))


if __name__ == "__main__":
    unittest.main()
