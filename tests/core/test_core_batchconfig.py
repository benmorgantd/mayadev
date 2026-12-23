"""bmaya.core.batch.base_batch_framework.BaseBatchPackage.from_json in plain Python: a configuration of the wrong shape.

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.batch.base_batch_framework import BaseBatchPackage  # noqa: E402


class FromJson(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="bmaya_batchconfig_")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "batch.json")

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_a_list_of_files_loads(self):
        self.write({"file_list": ["a.ma", "b.ma"]})
        self.assertEqual(BaseBatchPackage.from_json(self.path).file_list, ["a.ma", "b.ma"])

    def test_a_single_path_is_not_taken_as_a_list_of_characters(self):
        self.write({"file_list": "a.ma"})
        with self.assertRaisesRegex(ValueError, "file_list"):
            BaseBatchPackage.from_json(self.path)

    def test_a_file_that_is_not_an_object_is_a_value_error_naming_it(self):
        self.write(["a.ma"])
        with self.assertRaisesRegex(ValueError, "batch.json"):
            BaseBatchPackage.from_json(self.path)

    def test_a_list_with_something_that_is_not_a_path_is_a_value_error(self):
        self.write({"file_list": ["a.ma", 5]})
        with self.assertRaisesRegex(ValueError, "file_list"):
            BaseBatchPackage.from_json(self.path)


if __name__ == "__main__":
    unittest.main()
