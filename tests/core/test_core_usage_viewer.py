"""What the usage viewer shows (bmaya.core.usage_report's overview, detail, session, pain point and log queries) and the
log warnings and errors the recorder keeps. Plain Python: events are written straight into a temporary file."""

import contextlib
import datetime
import io
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

import bmaya.core.log
import bmaya.core.usage as usage
import bmaya.core.usage_report as report
from test_core_usage import UsageCase


class ViewerCase(UsageCase):
    def setUp(self):
        super().setUp()
        usage.disable()   # the events here are written by hand, not recorded
        self.now = time.time()

    def add(self, session, steps, start=None, gap=10.0):
        """Writes a session. A step is (action, duration_ms) or (action, duration_ms, ok). Each runs `gap` seconds
        after the one before (the time is when it finished, as the recorder stores it)."""
        start = self.now - 3600.0 if start is None else start
        rows = [(start, session, 0, "usage", usage.SESSION_ACTION, usage.KIND_SESSION, 0.0, 1, "", "")]
        for number, step in enumerate(steps, 1):
            action, duration = step[0], step[1]
            ok = step[2] if len(step) > 2 else True
            rows.append((start + number * gap, session, number, action.split(".", 1)[0], action, usage.KIND_CLICK,
                         duration, 1 if ok else 0, "" if ok else "RuntimeError", "" if ok else "no rig"))
        connection = usage.connect()
        try:
            with connection:
                connection.executemany("INSERT INTO events (ts, session, seq, editor, action, kind, duration_ms, ok, "
                                       "error_type, error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        finally:
            connection.close()

    def connection(self):
        return usage.connect()


class LogRecording(UsageCase):
    def log(self, method, message, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            getattr(bmaya.core.log, method)(message, *args)

    def logged(self):
        return [row for row in self.rows() if row[2] == usage.KIND_LOG]

    def test_warnings_and_errors_are_kept_with_the_file_that_logged_them(self):
        self.log("warning", "no rig at %s", "C:\\work\\rigs\\a.rig")
        self.log("error", "build failed")
        self.log("info", "not kept")
        self.log("debug", "not kept either")
        rows = self.logged()
        self.assertEqual([(row[1], row[4], row[5], row[6]) for row in rows],
                         [("log.test_core_usage_viewer", "WARNING", "no rig at <path>", 0),
                          ("log.test_core_usage_viewer", "ERROR", "build failed", 0)])

    def test_a_log_line_takes_no_place_in_the_session_order(self):
        self.log("warning", "before anything")
        usage.call("library.refresh", lambda: None)
        actions = [row for row in self.rows() if row[2] == usage.KIND_CLICK]
        self.assertEqual(actions[0][6], 1)
        connection = usage.connect()
        try:
            self.assertEqual(report.first_actions(connection, 1, aliases={}), [("library.refresh", 1)])
            self.assertEqual([item.action for item in report.top_actions(connection, aliases={})], ["library.refresh"])
            self.assertEqual(report.stored_actions(connection, {}), {"library.refresh"})
        finally:
            connection.close()

    def test_a_repeated_message_is_kept_only_a_few_times_a_session(self):
        for _ in range(usage.MAX_LOG_REPEATS + 10):
            self.log("warning", "same again")
        self.log("warning", "something else")
        self.assertEqual(len(self.logged()), usage.MAX_LOG_REPEATS + 1)
        usage.flush()
        usage.reset()   # a new session keeps it again
        self.log("warning", "same again")
        self.assertEqual(len(self.logged()), usage.MAX_LOG_REPEATS + 2)

    def test_setting_the_logger_up_again_keeps_the_recorder_and_disable_removes_it(self):
        bmaya.core.log.init_logger()
        self.log("warning", "after init")
        self.assertEqual(len(self.logged()), 1)
        usage.disable()
        self.log("warning", "after disable")
        usage.enable()
        self.assertEqual(len(self.logged()), 1)

    def test_nothing_is_kept_before_enable(self):
        usage.disable()
        usage.reset()
        self.log("warning", "nobody is recording")
        self.assertEqual(self.logged(), [])


class Summaries(ViewerCase):
    def test_overview_counts_sessions_actions_and_errors(self):
        self.add("a", [("library.refresh", 5), ("library.apply.button", 5, False)], gap=30.0)
        self.add("b", [("asset_editor.save.rig", 5)], start=self.now - 1800.0, gap=60.0)
        connection = self.connection()
        try:
            overview = report.overview(connection, aliases={})
            self.assertEqual((overview.sessions, overview.actions, overview.errors), (2, 3, 1))
            self.assertEqual(overview.median_session_s, 60.0)   # both end 60 s after they began
        finally:
            connection.close()

    def test_editor_shares_are_by_the_first_part_of_the_id(self):
        self.add("a", [("library.refresh", 1), ("library.apply.button", 1), ("asset_editor.save.rig", 1)])
        connection = self.connection()
        try:
            self.assertEqual(report.editor_shares(connection, aliases={}), [("library", 2), ("asset_editor", 1)])
        finally:
            connection.close()

    def test_daily_counts_fill_the_days_with_nothing(self):
        self.add("a", [("library.refresh", 1)], start=self.now - 3 * 86400.0)
        self.add("b", [("library.refresh", 1), ("library.refresh", 1, False)], start=self.now - 2.0, gap=0.5)
        connection = self.connection()
        try:
            days = report.daily_counts(connection, "library.refresh", days=5, aliases={})
            self.assertEqual(len(days), 6)
            self.assertEqual(days[-1].day, datetime.date.today().isoformat())
            self.assertEqual((days[-1].count, days[-1].errors), (2, 1))
            self.assertEqual(sum(day.count for day in days), 3)
            self.assertEqual(sum(1 for day in days if day.count == 0), 4)
        finally:
            connection.close()

    def test_action_detail_has_neighbours_first_share_and_errors(self):
        self.add("a", [("library.refresh", 10), ("asset_editor.build_rig", 40), ("asset_editor.publish_rig", 2)])
        self.add("b", [("asset_editor.build_rig", 20, False), ("asset_editor.publish_rig", 2)], start=self.now - 100)
        connection = self.connection()
        try:
            detail = report.action_detail(connection, "asset_editor.build_rig", aliases={})
            self.assertEqual((detail.stats.count, detail.stats.errors), (2, 1))
            self.assertEqual(detail.total_ms, 60.0)
            self.assertEqual(detail.first_share, 0.5)
            self.assertEqual(detail.before, [("library.refresh", 0.5)])
            self.assertEqual(detail.after, [("asset_editor.publish_rig", 1.0)])
            self.assertEqual(detail.errors, [("RuntimeError", "no rig", 1)])
            self.assertIsNone(report.action_detail(connection, "library.nothing", aliases={}))
        finally:
            connection.close()

    def test_a_renamed_action_has_one_detail(self):
        self.add("a", [("library.apply", 1), ("library.apply.button", 1)])
        connection = self.connection()
        try:
            detail = report.action_detail(connection, "library.apply.button", aliases={"library.apply": "library.apply.button"})
            self.assertEqual(detail.stats.count, 2)
        finally:
            connection.close()

    def test_sessions_are_newest_first_with_offsets(self):
        self.add("old", [("library.refresh", 1)], start=self.now - 7200.0)
        self.add("new", [("library.refresh", 1), ("library.apply.button", 1, False)], gap=5.0)
        connection = self.connection()
        try:
            lanes = report.sessions(connection, aliases={})
            self.assertEqual([lane.session for lane in lanes], ["new", "old"])
            self.assertEqual([(event.offset_s, event.ok) for event in lanes[0].events], [(5.0, True), (10.0, False)])
            self.assertEqual(lanes[0].length_s, 10.0)
            self.assertEqual(len(report.sessions(connection, limit=1, aliases={})), 1)
        finally:
            connection.close()

    def test_log_issues_group_by_where_level_and_message(self):
        usage.enable()
        with contextlib.redirect_stdout(io.StringIO()):
            bmaya.core.log.warning("no rig")
            bmaya.core.log.warning("no rig")
            bmaya.core.log.error("boom")
        usage.flush()
        connection = self.connection()
        try:
            issues = report.log_issues(connection)
            self.assertEqual([(item.level, item.message, item.count) for item in issues],
                             [("WARNING", "no rig", 2), ("ERROR", "boom", 1)])
        finally:
            connection.close()


class PainPoints(ViewerCase):
    def points(self, days=None):
        connection = self.connection()
        try:
            return report.pain_points(connection, days, {})
        finally:
            connection.close()

    def test_a_slow_action_is_found_with_its_minutes_a_week(self):
        for number in range(3):
            self.add(f"s{number}", [("asset_editor.import.rig", 30000.0)], start=self.now - 3600.0 * (number + 1))
        found = self.points(7)
        self.assertEqual([(item.actions, item.tags) for item in found], [(("asset_editor.import.rig",), ("slow",))])
        self.assertEqual(found[0].median_ms, 30000.0)
        # 3 x 30 s in under a day of data, which counts as a day: a week of it is 7 times that
        self.assertAlmostEqual(found[0].minutes_per_week, 1.5 * 7, places=3)

    def test_a_fast_action_run_a_few_times_is_not_a_pain_point(self):
        for number in range(3):
            self.add(f"s{number}", [("library.refresh", 20.0)] * 2, start=self.now - 3600.0 * (number + 1))
        self.assertEqual(self.points(), [])

    def test_an_action_run_over_and_over_in_a_session_is_repeated(self):
        for number in range(3):
            self.add(f"s{number}", [("asset_editor.import.rig", 800.0)] * 6, start=self.now - 3600.0 * (number + 1))
        found = self.points(7)
        self.assertEqual(found[0].tags, ("repeated",))
        self.assertEqual((found[0].count, found[0].sessions, found[0].per_session), (18, 3, 6))

    def test_one_session_of_repeats_is_not_a_habit(self):
        self.add("only", [("asset_editor.import.rig", 800.0)] * 9)
        self.assertEqual(self.points(), [])

    def test_a_failure_run_again_at_once_is_retried(self):
        for number in range(3):
            self.add(f"s{number}", [("library.apply.button", 50.0, False), ("library.apply.button", 50.0)],
                     start=self.now - 3600.0 * (number + 1))
        found = self.points(7)
        self.assertEqual((found[0].tags, found[0].retries), (("retried",), 3))
        self.assertEqual(found[0].last_error, "RuntimeError: no rig")

    def test_a_recurring_sequence_is_found_once_not_as_every_part_of_it(self):
        for number in range(6):
            self.add(f"s{number}", [("asset_editor.save.rig", 100.0), ("asset_editor.build_rig", 100.0),
                                    ("asset_editor.publish_rig", 100.0)], start=self.now - 3600.0 * (number + 1),
                     gap=20.0)
        found = [item for item in self.points(7) if "sequence" in item.tags]
        self.assertEqual([item.actions for item in found],
                         [("asset_editor.save.rig", "asset_editor.build_rig", "asset_editor.publish_rig")])
        self.assertEqual((found[0].count, found[0].sessions), (6, 6))
        # 6 times: 0.1 s for the first step and two pauses of 20 s; under a day of data counts as a day
        self.assertAlmostEqual(found[0].minutes_per_week, 6 * 40.1 / 60.0 * 7, places=2)

    def test_a_loop_is_one_sequence_not_each_of_its_rotations(self):
        for number in range(4):
            self.add(f"s{number}", [("a.one", 1.0), ("a.two", 1.0), ("a.three", 1.0)] * 3,
                     start=self.now - 3600.0 * (number + 1))
        found = [item.actions for item in self.points(7) if "sequence" in item.tags]
        self.assertEqual(found, [("a.one", "a.two", "a.three")])

    def test_a_habit_plus_one_more_step_is_not_a_second_habit(self):
        for number in range(6):
            self.add(f"s{number}", [("a.one", 1.0), ("a.two", 1.0), ("a.three", 1.0)]
                     + ([("a.extra", 1.0)] if number == 0 else []), start=self.now - 3600.0 * (number + 1))
        found = [item.actions for item in self.points(7) if "sequence" in item.tags]
        self.assertEqual(found, [("a.one", "a.two", "a.three")])

    def test_a_rare_sequence_is_left_out(self):
        for number in range(2):
            self.add(f"s{number}", [("a.one", 1.0), ("a.two", 1.0)], start=self.now - 3600.0 * (number + 1))
        self.assertEqual(self.points(), [])

    def test_the_worst_comes_first_and_nothing_gives_nothing(self):
        self.assertEqual(self.points(), [])
        for number in range(3):
            self.add(f"s{number}", [("a.slow", 10000.0), ("b.slower", 60000.0)], start=self.now - 3600.0 * (number + 1))
        self.assertEqual([item.actions for item in self.points(7)], [("b.slower",), ("a.slow",)])


if __name__ == "__main__":
    unittest.main()
