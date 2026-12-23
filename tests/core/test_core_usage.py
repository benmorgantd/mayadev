"""bmaya.core.usage and usage_report, plain Python: what is recorded, what is not, how a rename keeps its history."""

import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

import bmaya.core.usage as usage
import bmaya.core.usage_report as report

BMAYA = pathlib.Path(__file__).resolve().parents[2] / "py" / "scripts" / "bmaya"


class UsageCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="bmaya_usage_test_")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.saved_env = {name: os.environ.get(name) for name in (usage.USAGE_DIR_ENV, usage.USAGE_TRACKING_ENV)}
        os.environ[usage.USAGE_DIR_ENV] = self.folder
        os.environ.pop(usage.USAGE_TRACKING_ENV, None)
        usage.reset()
        usage.enable()
        self.addCleanup(self.restore)

    def restore(self):
        usage.disable()
        usage.reset()
        for name, value in self.saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def rows(self):
        usage.flush()
        connection = usage.connect()
        try:
            return connection.execute(
                "SELECT editor, action, kind, ok, error_type, error_message, seq, session FROM events ORDER BY id"
            ).fetchall()
        finally:
            connection.close()


class Recording(UsageCase):
    def test_nothing_is_recorded_until_enabled(self):
        usage.disable()
        usage.call("asset_editor.save", lambda: None)
        usage.flush()
        self.assertFalse(os.path.exists(usage.db_path()))

    def test_the_tracking_variable_set_to_zero_keeps_it_disabled(self):
        usage.disable()
        for value in ("0", "false", " OFF "):
            os.environ[usage.USAGE_TRACKING_ENV] = value
            usage.enable()
            self.assertFalse(usage.is_enabled(), value)
        for value in ("1", "true", ""):
            os.environ[usage.USAGE_TRACKING_ENV] = value
            usage.enable()
            self.assertTrue(usage.is_enabled(), value)

    def test_a_call_returns_its_result_and_is_recorded_with_its_editor_and_order(self):
        self.assertEqual(usage.call("asset_editor.save.rig", lambda: 7), 7)
        usage.call("library.apply.button", lambda: None)
        rows = self.rows()
        self.assertEqual([row[:3] for row in rows],
                         [("usage", "usage.session", "session"), ("asset_editor", "asset_editor.save.rig", "click"),
                          ("library", "library.apply.button", "click")])
        self.assertEqual([row[6] for row in rows], [0, 1, 2])
        self.assertEqual(len({row[7] for row in rows}), 1)

    def test_an_empty_action_is_not_recorded_but_still_runs(self):
        ran = []
        usage.call("", lambda: ran.append(1))
        self.assertEqual(ran, [1])
        self.assertEqual(self.rows(), [])

    def test_an_error_is_recorded_scrubbed_and_raised_again(self):
        def fail():
            raise ValueError("cannot read C:\\projects\\hero\\rig.json\nsecond line")

        with self.assertRaises(ValueError):
            usage.call("asset_editor.load.rig", fail)
        row = self.rows()[-1]
        self.assertEqual(row[3], 0)
        self.assertEqual(row[4], "ValueError")
        self.assertEqual(row[5], "cannot read <path>")

    def test_a_long_error_is_cut(self):
        _type, message = usage.scrub_error(RuntimeError("x" * 1000))
        self.assertEqual(len(message), usage.MAX_ERROR_LENGTH)

    def test_track_decorator_and_menu_kind(self):
        @usage.track("rig_template_editor.save_layout", usage.KIND_MENU)
        def save(value):
            """Doc."""
            return value * 2

        self.assertEqual(save(4), 8)
        self.assertEqual(save.__doc__, "Doc.")
        self.assertEqual(self.rows()[-1][:3], ("rig_template_editor", "rig_template_editor.save_layout", "menu"))

    def test_events_are_buffered_until_the_batch_size(self):
        for _ in range(usage.FLUSH_COUNT - 3):
            usage.call("library.refresh", lambda: None)
        self.assertFalse(os.path.exists(usage.db_path()))
        for _ in range(3):
            usage.call("library.refresh", lambda: None)
        self.assertTrue(os.path.exists(usage.db_path()))

    def test_an_unwritable_folder_drops_the_events_and_raises_nothing(self):
        blocker = os.path.join(self.folder, "blocker")
        with open(blocker, "w") as handle:
            handle.write("a file where the folder should be")
        os.environ[usage.USAGE_DIR_ENV] = os.path.join(blocker, "sub")
        self.assertEqual(usage.call("library.refresh", lambda: 3), 3)
        usage.flush()


class Aliases(UsageCase):
    def test_resolve_follows_a_chain_and_stops_at_a_loop(self):
        aliases = {"a.one": "a.two", "a.two": "a.three", "b.x": "b.y", "b.y": "b.x"}
        self.assertEqual(usage.resolve("a.one", aliases), "a.three")
        self.assertEqual(usage.resolve("a.three", aliases), "a.three")
        self.assertIn(usage.resolve("b.x", aliases), ("b.x", "b.y"))

    def test_a_missing_or_broken_file_means_no_aliases(self):
        self.assertEqual(usage.load_aliases(os.path.join(self.folder, "none.json")), {})
        broken = os.path.join(self.folder, "broken.json")
        with open(broken, "w") as handle:
            handle.write("{")
        self.assertEqual(usage.load_aliases(broken), {})

    def test_aliases_that_are_not_an_object_mean_no_aliases(self):
        wrong = os.path.join(self.folder, "wrong.json")
        for text in ('{"aliases": ["a", "b"]}', '{"aliases": 5}', '[]'):
            with open(wrong, "w") as handle:
                handle.write(text)
            self.assertEqual(usage.load_aliases(wrong), {}, text)

    def test_the_shipped_alias_file_is_valid_and_points_at_live_ids(self):
        with open(usage.ALIASES_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["version"], 1)
        live = report.source_actions(BMAYA)
        prefixes = tuple(item for item in live if item.endswith("."))
        for old, new in data["aliases"].items():
            self.assertNotIn(old, live, f"{old} is still in the code: remove its alias")
            self.assertTrue(new in live or new.startswith(prefixes) or new.startswith(usage.TOOL_PREFIX),
                            f"{old} points at {new}, which no code uses")

    def test_queries_merge_a_renamed_action_without_rewriting_rows(self):
        usage.call("asset_editor.save_all", lambda: None)
        usage.call("asset_editor.save_everything", lambda: None)
        usage.flush()
        connection = usage.connect()
        try:
            aliases = {"asset_editor.save_all": "asset_editor.save_everything"}
            stats = report.top_actions(connection, aliases=aliases)
            self.assertEqual([(item.action, item.count) for item in stats], [("asset_editor.save_everything", 2)])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM events WHERE action = ?",
                                                ("asset_editor.save_all",)).fetchone()[0], 1)
        finally:
            connection.close()


class Reports(UsageCase):
    def connection(self):
        usage.flush()
        return usage.connect()

    def test_top_actions_count_errors_and_durations(self):
        for _ in range(3):
            usage.call("library.apply.button", lambda: None)
        with self.assertRaises(RuntimeError):
            usage.call("library.apply.button", lambda: (_ for _ in ()).throw(RuntimeError("no rig")))
        usage.call("library.refresh", lambda: None)
        connection = self.connection()
        try:
            stats = report.top_actions(connection, aliases={})
            self.assertEqual((stats[0].action, stats[0].count, stats[0].errors), ("library.apply.button", 4, 1))
            self.assertEqual(stats[1].action, "library.refresh")
            self.assertEqual(report.top_actions(connection, editor="library", aliases={})[0].count, 4)
            self.assertEqual(report.top_actions(connection, editor="asset_editor", aliases={}), [])
            failing = report.error_rates(connection, aliases={})
            self.assertEqual(failing[0][:3], ("library.apply.button", 4, 1))
            self.assertIn("RuntimeError: no rig", failing[0][3])
        finally:
            connection.close()

    def test_first_actions_and_time_to_the_first(self):
        usage.call("asset_editor.use_active_rig", lambda: None)
        usage.call("library.refresh", lambda: None)
        usage.flush()
        usage.reset()   # a new session
        usage.call("asset_editor.use_active_rig", lambda: None)
        usage.call("asset_editor.build_rig", lambda: None)
        connection = self.connection()
        try:
            self.assertEqual(report.first_actions(connection, 1, aliases={}), [("asset_editor.use_active_rig", 2)])
            self.assertEqual(report.first_actions(connection, 2, aliases={}),
                             [("asset_editor.build_rig", 1), ("library.refresh", 1)])
            delays = report.session_delays(connection)
            self.assertEqual(len(delays), 2)
            self.assertTrue(all(delay >= 0 for delay in delays))
        finally:
            connection.close()

    def test_orphans_ignore_tool_ids_and_f_string_prefixes(self):
        usage.call("asset_editor.save.rig", lambda: None)
        usage.call("asset_editor.old_name", lambda: None)
        usage.call("tool.some_registry_tool", lambda: None, usage.KIND_MENU)
        connection = self.connection()
        try:
            self.assertEqual(report.orphans(connection, {"asset_editor.save."}, {}), ["asset_editor.old_name"])
            self.assertEqual(report.orphans(connection, {"asset_editor.save.", "asset_editor.old_name"}, {}), [])
            self.assertEqual(report.orphans(connection, {"asset_editor.save."},
                                            {"asset_editor.old_name": "asset_editor.save.rig"}), [])
        finally:
            connection.close()

    def test_the_source_scan_finds_the_ids_the_editors_use(self):
        live = report.source_actions(BMAYA)
        for expected in ("asset_editor.build_rig", "asset_editor.save.", "library.apply.button", "rig_panel.set_space",
                         "rig_template_editor.load_template", "skin_brush.activate"):
            self.assertIn(expected, live)

    def test_the_summary_prints(self):
        usage.call("library.refresh", lambda: None)
        usage.flush()
        text = report.summary(30, path=usage.db_path())
        self.assertIn("library.refresh", text)


class RunTool(UsageCase):
    def test_a_menu_run_is_recorded_as_a_tool(self):
        import bmaya.core.tool_registry as tool_registry

        tool = tool_registry.Tool(id="sample_tool", name="Sample", short_name="Sample", call=tool_registry.ToolCall(
            module="json", function="dumps", kwargs={"obj": 1}))
        self.assertEqual(tool_registry.run_tool(tool), "1")
        row = self.rows()[-1]
        self.assertEqual((row[1], row[2]), ("tool.sample_tool", "menu"))


if __name__ == "__main__":
    unittest.main()
