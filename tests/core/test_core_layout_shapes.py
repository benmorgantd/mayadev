"""bmaya.core.rigtemplate.layout.read_state in plain Python: a sidecar of the wrong shape is a warning, never a crash.

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.rigtemplate import layout  # noqa: E402


class ReadState(unittest.TestCase):

    def test_a_table_that_is_a_list_or_a_number_is_a_warning(self):
        folder = tempfile.mkdtemp(prefix="bmaya_layout_")
        self.addCleanup(shutil.rmtree, folder, True)
        template = os.path.join(folder, "t.json")
        for sidecar in ({"positions": [1]}, {"modes": [1]}, {"modes": 5}, {"sizes": [1]}, {"portGroups": [1]}):
            with open(layout.sidecar_path(template), "w", encoding="utf-8") as handle:
                json.dump(sidecar, handle)
            state, warning = layout.read_state(template)
            self.assertIsNone(state, sidecar)
            self.assertIn("Could not read", warning)


if __name__ == "__main__":
    unittest.main()
