"""FilterCombo and the shared menu helpers offscreen in mayapy: the popup's list follows the typed words, an item is taken
by activation or Enter, free text on and off, the Help menu opening files (a replaced opener) and a missing file's link off.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    from PySide6 import QtWidgets
except ImportError:
    QtWidgets = None

ITEMS = ["armFk_00_L_MOD.start", "armFk_00_R_MOD.start", "spine_00_M_MOD.end"]


def setUpModule():
    if QtWidgets is None:
        raise unittest.SkipTest("needs PySide6 (mayapy)")
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class Combo(unittest.TestCase):
    def make(self, **kwargs):
        import bmaya.maya_ui.filtercombo as filtercombo
        combo = filtercombo.FilterCombo(ITEMS, **kwargs)
        self.addCleanup(combo.deleteLater)
        return combo

    def type(self, combo, text):
        combo.lineEdit().setText(text)
        combo.lineEdit().textEdited.emit(text)

    def test_starts_with_no_text_and_every_item(self):
        combo = self.make()
        self.assertEqual(combo.currentText(), "")
        self.assertEqual(combo.matching_items(), ITEMS)

    def test_typing_filters_the_popup_list(self):
        combo = self.make()
        self.type(combo, "_R_ start")
        self.assertEqual(combo.matching_items(), [ITEMS[1]])
        self.type(combo, "")
        self.assertEqual(combo.matching_items(), ITEMS)

    def test_taking_an_item_sets_the_text_and_commits_it(self):
        combo = self.make()
        got = []
        combo.committed.connect(got.append)
        combo._on_activated(ITEMS[2])
        self.assertEqual((combo.value(), got), (ITEMS[2], [ITEMS[2]]))
        self.assertEqual(combo.matching_items(), ITEMS)   # the filter is reset

    def test_enter_commits_typed_text(self):
        combo = self.make()
        got = []
        combo.committed.connect(got.append)
        self.type(combo, "typed.id")
        combo.lineEdit().returnPressed.emit()
        self.assertEqual(got, ["typed.id"])

    def tab_setup(self):
        """The combo and a button after it in a shown window, the combo's line edit focused."""
        from PySide6 import QtCore, QtTest
        combo = self.make()
        window = QtWidgets.QWidget()
        self.addCleanup(window.deleteLater)
        layout = QtWidgets.QVBoxLayout(window)
        button = QtWidgets.QPushButton("Add")
        layout.addWidget(combo)
        layout.addWidget(button)
        window.show()
        window.activateWindow()
        combo.lineEdit().setFocus()
        QtWidgets.QApplication.processEvents()
        return combo, button, QtTest, QtCore

    def test_tab_takes_the_first_match_and_moves_on(self):
        combo, button, QtTest, QtCore = self.tab_setup()
        got, changes = [], []
        combo.committed.connect(got.append)
        combo.currentIndexChanged.connect(changes.append)
        QtTest.QTest.keyClicks(combo.lineEdit(), "_R_ start")
        self.assertEqual(combo.matching_items(), [ITEMS[1]])
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Tab)
        self.assertEqual((combo.currentText(), combo.currentIndex(), got, changes), (ITEMS[1], 1, [ITEMS[1]], [1]))
        self.assertFalse(combo.completer().popup().isVisible())
        self.assertEqual(combo.matching_items(), ITEMS)
        self.assertTrue(combo.lineEdit().hasFocus())
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Tab)   # nothing typed now: moves on
        self.assertTrue(button.hasFocus())

    def test_enter_after_tab_adds_and_does_not_press_the_default_button(self):
        combo, button, QtTest, QtCore = self.tab_setup()
        added = []
        combo.lineEdit().returnPressed.connect(lambda: added.append(combo.value()))
        QtTest.QTest.keyClicks(combo.lineEdit(), "_R_ start")
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Tab)
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Return)
        self.assertEqual(added, [ITEMS[1]])

    def test_tab_in_the_open_popup_takes_the_first_match_and_keeps_focus(self):
        # While the popup is open it holds the keyboard: the key goes to the popup, not the line edit.
        combo, button, QtTest, QtCore = self.tab_setup()
        QtTest.QTest.keyClicks(combo.lineEdit(), "_R_ start")
        popup = combo.completer().popup()
        self.assertTrue(popup.isVisible())
        QtTest.QTest.keyClick(popup, QtCore.Qt.Key.Key_Tab)
        self.assertEqual((combo.currentText(), combo.currentIndex()), (ITEMS[1], 1))
        self.assertFalse(popup.isVisible())
        self.assertTrue(combo.lineEdit().hasFocus())

    def test_tab_takes_the_best_of_several_matches(self):
        combo, button, QtTest, QtCore = self.tab_setup()
        QtTest.QTest.keyClicks(combo.lineEdit(), "armfk")
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Tab)
        self.assertEqual(combo.currentText(), ITEMS[0])

    def test_tab_with_no_match_or_no_filter_only_moves_focus(self):
        combo, button, QtTest, QtCore = self.tab_setup()
        got = []
        combo.committed.connect(got.append)
        QtTest.QTest.keyClicks(combo.lineEdit(), "zzz")
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Tab)
        self.assertEqual((combo.currentText(), combo.currentIndex(), got, button.hasFocus()), ("zzz", -1, [], True))
        combo.clear_value()
        combo.lineEdit().setFocus()
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Tab)
        self.assertEqual((combo.currentText(), combo.currentIndex(), got, button.hasFocus()), ("", -1, [], True))

    def test_shift_tab_changes_nothing(self):
        combo, button, QtTest, QtCore = self.tab_setup()
        QtTest.QTest.keyClicks(combo.lineEdit(), "_R_ start")
        QtTest.QTest.keyClick(combo.lineEdit(), QtCore.Qt.Key.Key_Backtab, QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual((combo.currentIndex(), combo.currentText()), (-1, "_R_ start"))

    def test_free_text_off_takes_only_an_item_in_its_spelling(self):
        combo = self.make(allow_free_text=False)
        self.type(combo, "typed.id")
        self.assertEqual(combo.value(), "")
        self.type(combo, "SPINE_00_m_mod.END")
        self.assertEqual(combo.value(), ITEMS[2])

    def test_set_items_and_clear_value(self):
        combo = self.make()
        combo.set_value("x")
        combo.set_items(["a", "b"])
        self.assertEqual((combo.items(), combo.currentText()), (["a", "b"], ""))
        combo.set_value("b")
        combo.clear_value()
        self.assertEqual(combo.value(), "")


class HelpMenu(unittest.TestCase):
    def setUp(self):
        import bmaya.maya_ui.helpmenu as helpmenu
        self.helpmenu = helpmenu
        self.opened = []
        self.addCleanup(setattr, helpmenu, "opener", helpmenu.opener)
        helpmenu.opener = self.opened.append
        self.bar = QtWidgets.QMenuBar()
        self.addCleanup(self.bar.deleteLater)

    def test_one_action_per_link_opens_its_file(self):
        with tempfile.TemporaryDirectory() as folder:
            page = os.path.join(folder, "page.md")
            open(page, "w").close()
            menu = self.helpmenu.add_help_menu(self.bar, [self.helpmenu.HelpLink("Page", page), self.helpmenu.HelpLink("Gone", "")])
            first, second = menu.actions()
            self.assertEqual((menu.title(), first.text(), first.isEnabled(), second.isEnabled()), ("Help", "Page", True, False))
            first.trigger()
            self.assertEqual(self.opened, [page])
            second.trigger()
            self.assertEqual(self.opened, [page])

    def test_the_mayadev_pages_are_found(self):
        self.assertTrue(self.helpmenu.mayadev_doc("pose-solvers.md").endswith("pose-solvers.md"))
        self.assertEqual(self.helpmenu.mayadev_doc("no-such-page.md"), "")

    def test_add_menu_and_action_are_owned_by_their_parent(self):
        menu = self.helpmenu.add_menu(self.bar, "Tools")
        calls = []
        action = self.helpmenu.add_action(menu, "Do", lambda: calls.append(1), tip="tip")
        action.trigger()
        self.assertEqual((calls, action.parent(), menu.parent(), action.toolTip()), ([1], menu, self.bar, "tip"))


if __name__ == "__main__":
    unittest.main()
