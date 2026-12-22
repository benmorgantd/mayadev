"""ScrubSpinBox, the whole-number ticker of MixedFieldForm, offscreen in mayapy: real clicks, keys, wheel and drags on a
themed form. No plugin is needed.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    import maya.standalone
except ImportError:
    maya = None


def setUpModule():
    if maya is None:
        raise unittest.SkipTest("needs mayapy")
    from PySide6 import QtWidgets
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])   # before standalone, or widgets can't be made


class IntField(unittest.TestCase):

    def setUp(self):
        from PySide6 import QtTest, QtWidgets
        from bmaya.core.fieldset import FieldSpec, FieldState
        import bmaya.maya_ui.assetwidgets
        import bmaya.maya_ui.theme
        self.state = FieldState
        self.form = bmaya.maya_ui.assetwidgets.MixedFieldForm((FieldSpec("count", "Count", "int"),))
        self.addCleanup(self.form.deleteLater)
        bmaya.maya_ui.theme.apply(self.form)
        self.edits, self.nudges, self.scrubs = [], [], []
        self.form.field_edited.connect(lambda name, value: self.edits.append(value))
        self.form.field_nudged.connect(lambda name, amount: self.nudges.append(amount))
        self.form.scrub_started.connect(lambda: self.scrubs.append("start"))
        self.form.scrub_finished.connect(lambda: self.scrubs.append("end"))
        self.spin = self.form.editors["count"]
        self.assertIsInstance(self.spin, QtWidgets.QSpinBox)
        self.form.resize(300, 60)
        self.form.show()
        self.form.activateWindow()
        QtTest.QTest.qWait(10)
        self.show_value(5)

    def show_value(self, value, mixed=False):
        self.form.set_state("count", self.state(value, mixed, 2 if mixed else 1))

    def click(self, up, modifier=None):
        from PySide6 import QtCore, QtTest
        point = QtCore.QPoint(self.spin.width() - 8, 6 if up else self.spin.height() - 6)
        QtTest.QTest.mouseClick(self.spin, QtCore.Qt.MouseButton.LeftButton,
                                modifier or QtCore.Qt.KeyboardModifier.NoModifier, point)

    def wheel(self, widget):
        from PySide6 import QtCore, QtGui, QtWidgets
        point = QtCore.QPointF(5, 5)
        event = QtGui.QWheelEvent(point, point, QtCore.QPoint(), QtCore.QPoint(0, 120), QtCore.Qt.MouseButton.NoButton,
                                  QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
        QtWidgets.QApplication.sendEvent(widget, event)
        return event

    def type_over(self, text):
        from PySide6 import QtCore, QtTest
        self.spin.setFocus()
        self.spin.selectAll()
        QtTest.QTest.keyClicks(self.spin, text)
        QtTest.QTest.keyClick(self.spin, QtCore.Qt.Key.Key_Return)

    def test_showing_a_value_emits_nothing(self):
        self.assertEqual((self.spin.text(), self.form.values(), self.edits), ("5", {"count": 5}, []))

    def test_each_arrow_click_is_one_step_and_one_edit_even_with_ctrl(self):
        from PySide6 import QtCore
        self.click(up=True)
        self.click(up=True, modifier=QtCore.Qt.KeyboardModifier.ControlModifier)
        self.click(up=False)
        self.assertEqual(self.edits, [6, 7, 6])

    def test_a_held_arrow_steps_once(self):
        from PySide6 import QtCore, QtTest
        point = QtCore.QPoint(self.spin.width() - 8, 6)
        QtTest.QTest.mousePress(self.spin, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, point)
        QtTest.QTest.qWait(1200)
        QtTest.QTest.mouseRelease(self.spin, QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, point)
        self.assertEqual(self.edits, [6])

    def test_a_typed_number_is_one_edit_on_return(self):
        self.type_over("12")
        self.assertEqual(self.edits, [12])

    def test_the_wheel_changes_nothing_and_is_left_for_the_panel_to_scroll(self):
        self.spin.setFocus()
        for widget in (self.spin, self.spin.lineEdit()):
            self.wheel(widget)
        self.assertEqual((self.spin.value(), self.edits), (5, []))

    def test_the_wheel_leaves_the_forms_drop_downs_alone(self):
        from bmaya.core.fieldset import FieldSpec
        import bmaya.maya_ui.assetwidgets
        form = bmaya.maya_ui.assetwidgets.MixedFieldForm((FieldSpec("side", "Side", "choice", options=("a", "b", "c")),
                                                          FieldSpec("name", "Name", "text", options=("a", "b", "c"))))
        self.addCleanup(form.deleteLater)
        for name, combo in form.editors.items():
            form.set_state(name, self.state("b", False, 1))
            self.wheel(combo)
            self.assertEqual(combo.currentText(), "b", name)

    def test_a_mixed_box_stays_mixed_under_the_arrows_keys_wheel_and_leaving_it(self):
        from PySide6 import QtCore, QtTest
        self.show_value(None, mixed=True)
        self.spin.setFocus()
        self.click(up=True)
        self.click(up=False)
        for key in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Down, QtCore.Qt.Key.Key_PageUp, QtCore.Qt.Key.Key_Return):
            QtTest.QTest.keyClick(self.spin, key)
        self.wheel(self.spin)
        self.spin.clearFocus()
        self.assertEqual((self.spin.text(), self.spin.lineEdit().placeholderText(), self.form.values(), self.edits),
                         ("", "Mixed", {"count": None}, []))

    def test_typing_over_mixed_sets_the_number_even_zero(self):
        for text, value in (("7", 7), ("0", 0)):
            self.show_value(None, mixed=True)
            self.type_over(text)
            self.assertEqual((self.edits[-1], self.spin.text()), (value, text))

    def test_typing_then_erasing_in_a_mixed_box_leaves_it_mixed(self):
        from PySide6 import QtCore, QtTest
        self.show_value(None, mixed=True)
        self.spin.setFocus()
        QtTest.QTest.keyClicks(self.spin, "3")
        QtTest.QTest.keyClick(self.spin, QtCore.Qt.Key.Key_Backspace)
        self.spin.clearFocus()
        self.assertEqual((self.spin.text(), self.edits), ("", []))

    def test_a_refill_puts_the_old_value_back(self):
        """What a refused edit does: the owner shows the scene's state again."""
        self.type_over("1")
        self.show_value(5)
        self.assertEqual((self.spin.text(), self.edits), ("5", [1]))

    def test_a_middle_drag_nudges_inside_one_scrub(self):
        from PySide6 import QtCore, QtGui, QtWidgets
        edit = self.spin.lineEdit()
        middle, none = QtCore.Qt.MouseButton.MiddleButton, QtCore.Qt.MouseButton.NoButton
        for kind, x, button, buttons in ((QtCore.QEvent.Type.MouseButtonPress, 20, middle, middle),
                                         (QtCore.QEvent.Type.MouseMove, 36, none, middle),
                                         (QtCore.QEvent.Type.MouseButtonRelease, 36, middle, none)):
            point = QtCore.QPointF(x, 5)
            QtWidgets.QApplication.sendEvent(edit, QtGui.QMouseEvent(kind, point, QtCore.QPointF(edit.mapToGlobal(point.toPoint())),
                                                                     button, buttons, QtCore.Qt.KeyboardModifier.NoModifier))
        self.assertEqual((self.nudges, self.scrubs, self.edits), ([2.0], ["start", "end"], []))

    def test_a_disabled_box_takes_no_click(self):
        self.form.set_field_enabled("count", False)
        self.click(up=True)
        self.assertEqual(self.edits, [])


if __name__ == "__main__":
    unittest.main()
