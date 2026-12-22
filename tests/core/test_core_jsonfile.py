"""bmaya.core.util.jsonfile in plain Python: the bytes each layout writes, and a failed write leaving the file alone."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.util import jsonfile  # noqa: E402


class JsonFile(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "file.json")

    def bytes(self):
        with open(self.path, "rb") as handle:
            return handle.read()

    def test_sorted_keys_unix_line_ends_and_a_final_newline(self):
        jsonfile.write(self.path, {"b": 1, "a": "é"}, indent=2, sort_keys=True, newline="\n")
        self.assertEqual(self.bytes(), b'{\n  "a": "\\u00e9",\n  "b": 1\n}\n')

    def test_keys_in_order_text_as_is_and_the_platform_line_ends(self):
        jsonfile.write(self.path, {"b": 1, "a": "é"}, indent=4, ensure_ascii=False, sync=True)
        expected = '{\n    "b": 1,\n    "a": "é"\n}\n'.replace("\n", os.linesep)
        self.assertEqual(self.bytes(), expected.encode("utf-8"))

    def test_no_final_newline(self):
        jsonfile.write(self.path, [1], indent=4, final_newline=False, newline="\n")
        self.assertEqual(self.bytes(), b"[\n    1\n]")

    def test_read_gives_the_data_back(self):
        jsonfile.write(self.path, {"a": [1.5, None, True]}, indent=2)
        self.assertEqual(jsonfile.read(self.path), {"a": [1.5, None, True]})

    def test_a_value_that_cannot_be_written_leaves_the_file_and_no_temporary_one(self):
        jsonfile.write(self.path, [1], indent=2, newline="\n")
        with self.assertRaises(TypeError):
            jsonfile.write(self.path, [object()], indent=2)
        self.assertEqual(self.bytes(), b"[\n  1\n]\n")
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["file.json"])


if __name__ == "__main__":
    unittest.main()
