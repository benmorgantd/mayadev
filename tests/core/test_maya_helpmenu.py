"""The shared menu helpers (bmaya.maya_ui.helpmenu) offscreen in mayapy: the Help menu opening files (a replaced opener), a
missing file's link off, and a menu or action owned by its parent.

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


def setUpModule():
    if QtWidgets is None:
        raise unittest.SkipTest("needs PySide6 (mayapy)")
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class HelpMenu(unittest.TestCase):
    def setUp(self):
        import bmaya.maya_ui.helpmenu as helpmenu
        self.helpmenu = helpmenu
        import bmaya.maya_ui.menuactions
        self.menuactions = bmaya.maya_ui.menuactions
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
        menu = self.menuactions.add_menu(self.bar, "Tools")
        calls = []
        action = self.menuactions.add_action(menu, "Do", lambda: calls.append(1), tip="tip")
        action.trigger()
        self.assertEqual((calls, action.parent(), menu.parent(), action.toolTip()), ([1], menu, self.bar, "tip"))

    def test_add_submenu_is_owned_by_its_menu_and_listed_in_it(self):
        menu = self.menuactions.add_menu(self.bar, "Tools")
        submenu = self.menuactions.add_submenu(menu, "Load")
        self.assertEqual((submenu.parent(), submenu.title(), submenu.menuAction() in menu.actions()), (menu, "Load", True))


if __name__ == "__main__":
    unittest.main()
