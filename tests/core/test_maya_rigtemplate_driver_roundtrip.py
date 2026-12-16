"""A driver set in the Rig Template Editor's sidebar survives Save Template and a reload of the file, offscreen in mayapy.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_rigtemplate_driver_roundtrip.py"
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_maya_rigtemplate_editor_view as base
from test_maya_rigtemplate_editor_view import setUpModule  # noqa: F401  (unittest runs it)
from test_maya_rigtemplate_inspector import fields

from bmaya.core.rigtemplate import edit
from bmaya.maya_ui import templatefields

try:
    from PySide6 import QtWidgets
except ImportError:
    QtWidgets = None


class DriverRoundTripTest(unittest.TestCase):
    setUp = base.EditorTest.setUp
    discard = base.EditorTest.discard
    write = base.EditorTest.write
    shown_edges = base.EditorTest.shown_edges

    def saved_constraints(self):
        with open(self.path, encoding="utf-8") as stream:
            return {entry["name"]: entry for entry in json.load(stream)["constraints"]}

    def test_a_driver_typed_in_the_sidebar_is_saved_and_read_back(self):
        name = "shoulderSpace_00_L_CON"
        self.window.apply_edit("Empty the drivers", lambda t: edit.set_constraint_drivers(t, name, []))
        self.scene.clearSelection()
        self.scene.nodes[name].setSelected(True) if name in self.scene.nodes else self.scene.pill_for[name].setSelected(True)
        driver_list = fields(self.window.inspector, templatefields.DriverList)[0]
        driver_list._add_clicked()
        row = driver_list._rows[0][1]
        row.ref.set_value("spine_00_M_MOD.end")
        row.ref.committed.emit("spine_00_M_MOD.end")
        in_memory = next(e for e in self.window.template["constraints"] if e["name"] == name)
        self.assertEqual(in_memory["drivers"], [{"driver": "spine_00_M_MOD.end"}])
        self.assertTrue(self.window.save_template())
        self.assertEqual(self.saved_constraints()[name]["drivers"], [{"driver": "spine_00_M_MOD.end"}])
        self.assertTrue(self.window.load_path(self.path))
        self.assertEqual([d.ref for d in self.window.scene.graph.nodes[name].drivers], ["spine_00_M_MOD.end"])

    def test_the_old_socket_key_is_read_as_driver_and_written_as_driver(self):
        name = "shoulderSpace_00_L_CON"
        with open(self.path, encoding="utf-8") as stream:
            data = json.load(stream)
        entry = next(e for e in data["constraints"] if e["name"] == name)
        entry["drivers"] = [{"socket": "spine_00_M_MOD.end", "label": "Spine", "weight": 1.0}]
        with open(self.path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        self.assertTrue(self.window.load_path(self.path))
        self.assertEqual([d.ref for d in self.window.scene.graph.nodes[name].drivers], ["spine_00_M_MOD.end"])
        self.assertFalse(self.window.undo_stack.isClean())   # the file still says socket
        self.assertTrue(self.window.save_template())
        self.assertEqual(self.saved_constraints()[name]["drivers"], [{"driver": "spine_00_M_MOD.end", "label": "Spine", "weight": 1.0}])

    def test_migrating_keeps_key_order_and_counts(self):
        template = {"constraints": [{"name": "a", "drivers": [{"socket": "x.y", "label": "L"}, {"driver": "p.q"}, {"driver": "m.n", "socket": "old.old"}]}]}
        self.assertEqual(edit.migrate_legacy_keys(template), 2)
        self.assertEqual(template["constraints"][0]["drivers"], [{"driver": "x.y", "label": "L"}, {"driver": "p.q"}, {"driver": "m.n"}])
        self.assertEqual(list(template["constraints"][0]["drivers"][0]), ["driver", "label"])

    def test_ctrl_s_saves_the_template_and_its_layout_together(self):
        from PySide6 import QtGui
        self.assertEqual(self.window.save_template_action.shortcut(), QtGui.QKeySequence("Ctrl+S"))
        self.assertFalse(hasattr(self.window, "save_layout"))   # one save: the layout is never written without the template
        name = "shoulderSpace_00_L_CON"
        self.window.apply_edit("Set a driver", lambda t: edit.set_constraint_drivers(t, name, ["spine_00_M_MOD.end"]))
        self.assertFalse(self.window.undo_stack.isClean())
        self.window.save_template_action.trigger()
        self.assertTrue(os.path.isfile(self.layout.sidecar_path(self.path)))
        self.assertTrue(self.window.undo_stack.isClean())
        self.assertEqual(self.saved_constraints()[name]["drivers"], [{"driver": "spine_00_M_MOD.end"}])


if __name__ == "__main__":
    unittest.main()
