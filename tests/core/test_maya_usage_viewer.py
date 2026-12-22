"""The Data Metrics Viewer (bmaya.maya_ui.usageviewer, usagecharts) offscreen in mayapy: the sidebar and its search, the tabs
filled from a usage file, the empty state, the charts' arithmetic, and the menu entry. How it looks is checked by hand.

Run with tests/core/run.bat, or: mayapy -m unittest discover -s tests/core -p "test_maya_usage_viewer.py"
"""

import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    QtCore = QtGui = QtWidgets = None

REPO = pathlib.Path(__file__).resolve().parents[2]


def setUpModule():
    if QtWidgets is None:
        raise unittest.SkipTest("needs PySide6 (mayapy)")
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class ViewerCase(unittest.TestCase):
    def setUp(self):
        import bmaya.core.usage as usage
        self.usage = usage
        self.folder = tempfile.mkdtemp(prefix="bmaya_viewer_test_")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "usage", "usage.sqlite")
        self.now = time.time()
        self.windows = []
        self.addCleanup(self.close_windows)

    def close_windows(self):
        for window in self.windows:
            window.close()
            window.deleteLater()

    def write(self, sessions):
        """sessions: {name: [(action, duration_ms, ok)]}. Each action runs 10 s after the one before."""
        rows = []
        for number, (name, steps) in enumerate(sessions.items()):
            start = self.now - 3600.0 * (number + 1)
            rows.append((start, name, 0, "usage", self.usage.SESSION_ACTION, self.usage.KIND_SESSION, 0.0, 1, "", ""))
            for index, (action, duration, ok) in enumerate(steps, 1):
                rows.append((start + index * 10.0, name, index, action.split(".", 1)[0], action, self.usage.KIND_CLICK,
                             duration, 1 if ok else 0, "" if ok else "RuntimeError", "" if ok else "no rig"))
        connection = self.usage.connect(self.path)
        try:
            with connection:
                connection.executemany("INSERT INTO events (ts, session, seq, editor, action, kind, duration_ms, ok, "
                                       "error_type, error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        finally:
            connection.close()

    def window(self, **arguments):
        import bmaya.maya_ui.usageviewer as usageviewer
        window = usageviewer.UsageViewerWindow(self.path, **arguments)
        self.windows.append(window)
        return window


SAMPLE = {
    "one": [("asset_editor.use_active_rig", 20.0, True), ("asset_editor.save.rig", 100.0, True),
            ("library.refresh", 30.0, True), ("library.apply.button", 50.0, False)],
    "two": [("library.refresh", 30.0, True), ("asset_editor.save.rig", 100.0, True),
            ("asset_editor.save.look", 90.0, True)],
}


class Window(ViewerCase):
    def test_without_a_file_it_says_so_and_makes_none(self):
        window = self.window()
        self.assertIn("No usage has been recorded yet", window.status.text())
        self.assertEqual(window.list.count(), 0)
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(os.path.dirname(self.path)))

    def test_the_sidebar_lists_every_tool_with_its_count(self):
        self.write(SAMPLE)
        window = self.window()
        self.assertEqual(window.visible_actions()[0], "asset_editor.save.rig")   # run twice
        self.assertEqual(window.list.count(), 5)
        self.assertEqual(window.count_label.text(), "5 of 5 tools")
        first = window.list.item(0)
        self.assertEqual((first.data(window_roles()[0]), first.data(window_roles()[1])), ("asset_editor.save.rig", 2))

    def test_the_sidebar_is_resized_by_dragging_the_splitter(self):
        self.write(SAMPLE)
        window = self.window()
        self.assertIs(window.splitter.widget(0), window.sidebar)
        self.assertGreaterEqual(window.sidebar.minimumWidth(), window.sidebar_minimum())
        self.assertNotEqual(window.sidebar.minimumWidth(), window.sidebar.maximumWidth())   # no longer fixed
        window.resize(1800, 700)
        window.show()
        wide = window.sidebar_width() + 100
        window.splitter.setSizes([wide, 1800 - wide])
        self.assertEqual(window.sidebar.width(), wide)
        window.splitter.setSizes([10, 1790])
        self.assertEqual(window.sidebar.width(), window.sidebar.minimumWidth())

    def test_a_sidebar_row_is_at_least_as_tall_as_its_text_and_bar(self):
        import bmaya.maya_ui.usageviewer as usageviewer
        delegate = usageviewer.ActionDelegate()
        option = QtWidgets.QStyleOptionViewItem()
        text = QtGui.QFontMetricsF(delegate._font(option.font)).height()
        self.assertGreaterEqual(delegate.sizeHint(option, QtCore.QModelIndex()).height(), text + 18.0)


    def test_the_search_bar_filters_the_sidebar_by_every_word(self):
        self.write(SAMPLE)
        window = self.window()
        window.search.setText("save")
        self.assertEqual(sorted(window.visible_actions()), ["asset_editor.save.look", "asset_editor.save.rig"])
        window.search.setText("lib ref")
        self.assertEqual(window.visible_actions(), ["library.refresh"])
        self.assertEqual(window.count_label.text(), "1 of 5 tools")
        window.search.setText("nothing here")
        self.assertEqual(window.list.count(), 0)
        window.search.clear()
        self.assertEqual(window.list.count(), 5)

    def test_an_editor_chip_narrows_the_sidebar(self):
        self.write(SAMPLE)
        window = self.window()
        window._editor_clicked("library")
        self.assertEqual(sorted(window.visible_actions()), ["library.apply.button", "library.refresh"])

    def test_picking_a_tool_shows_its_detail_and_brings_the_tab_forward(self):
        self.write(SAMPLE)
        window = self.window()
        window.list.setCurrentRow(0)
        self.assertIs(window.tabs.currentWidget(), window.detail_tab)
        self.assertEqual(window.detail_tab.title.text(), "asset_editor.save.rig")
        self.assertEqual(window.detail_tab.tiles[0].value.text(), "2")
        self.assertTrue(window.detail_tab.graph.days())

    def test_the_overview_has_totals_shares_and_what_sessions_start_with(self):
        self.write(SAMPLE)
        window = self.window()
        tiles = [tile.value.text() for tile in window.overview_tab.tiles]
        self.assertEqual(tiles[:2], ["2", "7"])
        self.assertEqual([editor for editor, _ in window.overview_tab.treemap._shares], ["asset_editor", "library"])
        self.assertEqual(len(window.overview_tab.starts._items), 2)   # asset_editor.use_active_rig and library.refresh

    def test_the_range_buttons_change_what_is_shown(self):
        self.write(SAMPLE)
        window = self.window(days=30)
        self.assertEqual(window.list.count(), 5)
        connection = self.usage.connect(self.path)
        try:
            with connection:
                connection.execute("UPDATE events SET ts = ts - 20 * 86400 WHERE session = 'two'")
        finally:
            connection.close()
        window._range_clicked(7)
        self.assertEqual(window.days, 7)
        self.assertEqual(window.list.count(), 4)   # session two is older than a week
        window._range_clicked(None)
        self.assertEqual(window.list.count(), 5)

    def test_the_pain_tab_lists_a_slow_action_and_its_chips_filter(self):
        slow = [("asset_editor.import.rig", 30000.0, True)]
        self.write({f"s{number}": slow for number in range(3)})
        window = self.window()
        self.assertEqual([point.actions for point in window.pain_tab.shown_points()], [("asset_editor.import.rig",)])
        chips = {button.property("tag"): button for button in window.pain_tab.chips.buttons()}
        window.pain_tab._chosen(chips["retried"])
        self.assertEqual(window.pain_tab.shown_points(), [])
        window.pain_tab._chosen(chips[""])
        self.assertEqual(len(window.pain_tab.shown_points()), 1)

    def test_the_sessions_tab_has_a_lane_for_each_session(self):
        self.write(SAMPLE)
        window = self.window()
        self.assertEqual(len(window.sessions_tab.lanes.lanes()), 2)

    def test_a_file_that_is_not_a_usage_file_is_reported_not_raised(self):
        os.makedirs(os.path.dirname(self.path))
        import sqlite3
        connection = sqlite3.connect(self.path)
        connection.execute("CREATE TABLE other (x)")
        connection.close()
        window = self.window()
        self.assertIn("could not be read", window.status.text())

    def test_show_window_opens_and_closes_outside_maya(self):
        import bmaya.maya_ui.usageviewer as usageviewer
        saved = os.environ.get(self.usage.USAGE_DIR_ENV)
        os.environ[self.usage.USAGE_DIR_ENV] = os.path.dirname(self.path)
        try:
            window = usageviewer.show_window()
        finally:
            if saved is None:
                os.environ.pop(self.usage.USAGE_DIR_ENV, None)
            else:
                os.environ[self.usage.USAGE_DIR_ENV] = saved
        self.windows.append(window)
        self.assertTrue(window.isVisible())
        self.assertEqual(window.objectName(), usageviewer.OBJECT_NAME)
        self.assertFalse(os.path.exists(self.path))


def window_roles():
    import bmaya.maya_ui.usageviewer as usageviewer
    return usageviewer.ROLE_ACTION, usageviewer.ROLE_COUNT


class Helpers(unittest.TestCase):
    def test_highlight_ranges_merge_overlapping_words(self):
        import bmaya.maya_ui.usageviewer as usageviewer
        self.assertEqual(usageviewer.highlight_ranges("asset_editor.save.rig", "sa"), [(13, 15)])
        self.assertEqual(usageviewer.highlight_ranges("asset_editor.save.rig", "save sav"), [(13, 17)])
        self.assertEqual(usageviewer.highlight_ranges("abc", ""), [])
        self.assertEqual(usageviewer.highlight_ranges("abcdef", "cd bc"), [(1, 4)])

    def test_durations_and_minutes_read_plainly(self):
        import bmaya.maya_ui.usagecharts as charts
        self.assertEqual(charts.format_duration_ms(230), "230 ms")
        self.assertEqual(charts.format_duration_ms(1400), "1.4 s")
        self.assertEqual(charts.format_duration_ms(31000), "31 s")
        self.assertEqual(charts.format_duration_ms(252000), "4 m 12 s")
        self.assertEqual(charts.format_minutes(0.4), "under 1 min")
        self.assertEqual(charts.format_minutes(42), "42 min")
        self.assertEqual(charts.format_minutes(180), "3.0 h")

    def test_the_graph_tops_at_a_round_number_and_ticks_follow_the_session_length(self):
        import bmaya.maya_ui.usagecharts as charts
        self.assertEqual([charts.nice_maximum(value) for value in (0, 1, 7, 34, 51, 120, 999)], [1, 1, 10, 50, 100, 200, 1000])
        self.assertEqual([label for _, label in charts.axis_ticks(2400.0)][:3], ["0 min", "10 min", "20 min"])
        self.assertEqual(charts.axis_ticks(40.0)[1][1], "10 s")

    def test_editor_colours_are_stable(self):
        import bmaya.maya_ui.theme as theme
        import bmaya.maya_ui.usagecharts as charts
        self.assertEqual(charts.editor_color("asset_editor"), theme.USAGE_EDITOR_COLORS["asset_editor"])
        self.assertEqual(charts.editor_color("something_new"), charts.editor_color("something_new"))
        self.assertEqual(charts.editor_label("rig_template_editor"), "Rig Template Editor")
        self.assertEqual(charts.editor_label("tool"), "Menu tools")


class Charts(unittest.TestCase):
    def test_line_graph_finds_the_day_under_the_pointer(self):
        import bmaya.core.usage_report as report
        import bmaya.maya_ui.usagecharts as charts
        graph = charts.LineGraph()
        graph.resize(480, 200)
        self.assertEqual(graph.index_at(100.0), -1)
        graph.set_days([report.DayCount(f"2026-12-{day:02d}", day, 0) for day in range(1, 11)])
        plot = graph._plot()
        self.assertEqual(graph.index_at(plot.left()), 0)
        self.assertEqual(graph.index_at(plot.right()), 9)
        self.assertIn(graph.index_at(plot.left() + plot.width() / 2.0), (4, 5))   # the middle is between the two
        graph.deleteLater()

    def test_treemap_tiles_share_the_area_in_proportion_and_do_not_overlap(self):
        import bmaya.maya_ui.usagecharts as charts
        treemap = charts.Treemap()
        treemap.resize(400, 300)
        treemap.set_shares([("a", 600), ("b", 250), ("c", 100), ("d", 50)])
        tiles = treemap.tiles()
        self.assertEqual([name for name, _ in tiles], ["a", "b", "c", "d"])
        area = {name: rect.width() * rect.height() for name, rect in tiles}
        self.assertGreater(area["a"], area["b"])
        self.assertGreater(area["b"], area["c"])
        self.assertGreater(area["c"], area["d"])
        for index, (_, rect) in enumerate(tiles):
            self.assertTrue(treemap.rect().adjusted(-1, -1, 1, 1).contains(rect.toRect()))
            for _, other in tiles[index + 1:]:
                self.assertFalse(rect.intersects(other), (rect, other))
        treemap.deleteLater()

    def test_session_lanes_find_the_dot_under_the_pointer(self):
        import bmaya.core.usage_report as report
        import bmaya.maya_ui.usagecharts as charts
        lanes = charts.SessionLanes()
        lanes.resize(500, 200)
        lanes.set_lanes([report.SessionLane("a", 0.0, 100.0, [report.LaneEvent(10.0, "library.refresh", True, 5.0),
                                                              report.LaneEvent(100.0, "library.apply.button", False, 5.0)])])
        self.assertEqual(lanes.hit(lanes._x_of(10.0), lanes._y_of(0)), (0, 0))
        self.assertEqual(lanes.hit(lanes._x_of(100.0) + 3.0, lanes._y_of(0) + 2.0), (0, 1))
        self.assertEqual(lanes.hit(lanes._x_of(50.0), lanes._y_of(0)), (0, -1))
        self.assertEqual(lanes.hit(lanes._x_of(50.0), 190.0), (-1, -1))
        lanes.deleteLater()


class MenuEntry(unittest.TestCase):
    def load(self, name):
        with open(REPO / "toolsets" / name, encoding="utf-8") as stream:
            return json.load(stream)

    def test_the_tool_is_registered_and_sits_under_rigmodules_debug(self):
        tools = {tool["id"]: tool for tool in self.load("master_tool_registry.json")["tools"]}
        tool = tools["rigmodules.debug.data_metrics_viewer"]
        self.assertEqual(tool["name"], "Data Metrics Viewer")
        self.assertEqual((tool["call"]["module"], tool["call"]["function"]), ("bmaya.maya_ui.usageviewer", "show_window"))
        menu = self.load("rigmodules_menu.json")
        debug = [item for item in menu["items"] if item.get("label") == "debug"]
        self.assertEqual(len(debug), 1)
        self.assertEqual([item["tool"] for item in debug[0]["items"]], ["rigmodules.debug.data_metrics_viewer"])
        self.assertEqual(menu["label"], "RigModules")

    def test_the_viewer_imports_no_maya_module(self):
        for name in ("usageviewer.py", "usagecharts.py"):
            text = (REPO / "py" / "scripts" / "bmaya" / "maya_ui" / name).read_text(encoding="utf-8")
            self.assertNotIn("import maya", text, name)
            self.assertNotIn("from maya", text, name)


if __name__ == "__main__":
    unittest.main()
