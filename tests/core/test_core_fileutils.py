"""bmaya.core.util.fileUtils.version_file in plain Python.

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.util import fileUtils  # noqa: E402


class VersionFile(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="bmaya_versionfile_")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "mesh.json")

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def copies(self):
        folder = os.path.join(self.folder, "mesh.Versions")
        return {name: open(os.path.join(folder, name), encoding="utf-8").read() for name in sorted(os.listdir(folder))}

    def test_each_call_keeps_its_own_copy(self):
        for text in ("one", "two", "three"):
            self.write(text)
            fileUtils.version_file(self.path)
        self.assertEqual(list(self.copies().values()), ["one", "two", "three"])

    def test_deleting_an_old_copy_never_overwrites_a_newer_one(self):
        for text in ("one", "two", "three"):
            self.write(text)
            fileUtils.version_file(self.path)
        os.remove(os.path.join(self.folder, "mesh.Versions", "mesh_0001.json"))
        self.write("four")
        fileUtils.version_file(self.path)
        self.assertEqual(sorted(self.copies().values()), ["four", "three", "two"])


if __name__ == "__main__":
    unittest.main()
