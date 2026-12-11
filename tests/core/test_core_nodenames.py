"""bmaya.core.nodenames in plain Python: the leaf, the namespace and the name of a node path.

Run with tests/core/run.bat, or: python -m unittest discover -s tests/core -p "test_core_*.py"
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

import bmaya.core.nodenames as nodenames  # noqa: E402


class Names(unittest.TestCase):

    def test_split_node(self):
        self.assertEqual(nodenames.split_node("a:b:c_CON"), ("a:b", "c_CON"))
        self.assertEqual(nodenames.split_node("|grp|hero:x_CON"), ("hero", "x_CON"))
        self.assertEqual(nodenames.split_node("x_CON"), ("", "x_CON"))
        self.assertEqual(nodenames.split_node("|g|:x_CON"), ("", "x_CON"))

    def test_the_leaf_and_the_namespace(self):
        self.assertEqual(nodenames.leaf_name("|a|hero:b"), "b")
        self.assertEqual(nodenames.namespace_of("|a|hero:b"), "hero")
        self.assertEqual(nodenames.namespace_of("|a|b"), "")
        self.assertEqual(nodenames.short_name("|a|hero:b"), "hero:b")


if __name__ == "__main__":
    unittest.main()
