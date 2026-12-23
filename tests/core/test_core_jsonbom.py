"""Every JSON file bmaya.core reads is read with or without a byte order mark, which Notepad adds when a person
edits a file by hand. Plain Python.

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core import posesolvers, tool_registry  # noqa: E402
from bmaya.core.asset import animproperties, posefiles  # noqa: E402
from bmaya.core.rigtemplate import layout  # noqa: E402


class ByteOrderMark(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="bmaya_bom_")
        self.addCleanup(shutil.rmtree, self.folder, True)

    def write(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as handle:
            handle.write(b"\xef\xbb\xbf" + json.dumps(data).encode("utf-8"))
        return path

    def test_anim_properties(self):
        path = self.write("clip.animproperties.json", animproperties.AnimProperties().to_json())
        self.assertEqual(animproperties.read(path), animproperties.AnimProperties())

    def test_pose_file(self):
        path = self.write("a.rigposes.json", {"poses": [{"name": "wave"}]})
        self.assertEqual(posefiles.read(path)["poses"][0]["name"], "wave")

    def test_pose_file_template_solvers(self):
        path = self.write("template.json", {"poseSolvers": [{"name": "shoulderFix_00_L_CON"}]})
        self.assertIn("shoulderFix_00_L_CON", posefiles.template_solvers(path))

    def test_pose_solver_json(self):
        path = self.write("a.json", [{"name": "x"}])
        self.assertEqual(posesolvers.read_json(path), [{"name": "x"}])

    def test_tool_registry(self):
        path = self.write("registry.json", {"version": tool_registry.REGISTRY_VERSION, "tools": []})
        self.assertEqual(tool_registry._read_json(path, tool_registry.REGISTRY_VERSION, tool_registry.REGISTRY_UPDATES)["tools"], [])

    def test_layout_sidecar(self):
        template = os.path.join(self.folder, "t.json")
        self.write(os.path.basename(layout.sidecar_path(template)), layout.LayoutState().to_json())
        self.assertEqual(layout.read_state(template)[1], "")


if __name__ == "__main__":
    unittest.main()
