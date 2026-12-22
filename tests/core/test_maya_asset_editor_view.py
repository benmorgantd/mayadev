"""The Asset Editor's window offscreen in mayapy, over a fake session (RigModules D61). The session and the file rows are
tested against real rigs in tests/asset/test_maya_asset_editor.py, so no plugin is needed here: this checks the wiring.

Run with tests/core/run.bat (the Maya half), or: mayapy -m unittest discover -s tests/core -p "test_maya_*.py"
"""

import dataclasses
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    import maya.standalone
except ImportError:
    maya = None

HERO = "shooter\\main\\characters\\hero"
VILLAIN = "shooter\\main\\characters\\villain"


def setUpModule():
    if maya is None:
        raise unittest.SkipTest("needs mayapy")
    from PySide6 import QtWidgets
    global _APP
    _APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    import maya.cmds as cmds
    if not hasattr(cmds, "about"):
        maya.standalone.initialize(name="python")
    try:
        import rigmodules.query  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")


def row(key, label, owner_kind, owner, exists=True, saves=True, loads=True, save_blocked="", load_blocked=""):
    import bmaya.maya.assetfiles
    return bmaya.maya.assetfiles.FileRow(
        key=key, label=label, owner_kind=owner_kind, owner=owner, path=f"C:/projects/{key}", exists=exists,
        modified=1_700_000_000.0 if exists else None, versions=2 if exists else 0, saves=saves, loads=loads,
        save_blocked=save_blocked, load_blocked=load_blocked)


def tile_of(file_row, current=True):
    """The tile of a row, as the files model makes one for the owner you work on."""
    import bmaya.maya.assetfiles
    return bmaya.maya.assetfiles.FileTile(file_row.key, file_row.label, file_row.owner_kind, file_row.owner, file_row.path, file_row.exists,
                                          file_row.modified, file_row.versions, current, file_row)


def window_row_tool(name, label, blocked=""):
    import bmaya.maya.assetfiles
    return bmaya.maya.assetfiles.RowTool(name, label, "", blocked)


class FakeFiles:

    def __init__(self):
        self.rows = [row("skeleton", "Skeleton", "skeleton", "default"),
                     row("model", "Model", "look", "default", exists=False, save_blocked="There are no meshes.",
                         load_blocked="The model is not saved yet."),
                     row("template", "Template", "rig", "game", saves=False, loads=False),
                     row("rig", "Rig scene", "rig", "game")]
        self.message = ""
        self.calls = []
        self.error = None
        self.look_status = None
        self.breaking = {}

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)

    def save(self, key, prompter=None):
        self._record("save", key)
        return f"C:/projects/{key}"

    def load(self, key):
        self._record("load", key)

    def restore(self, key, prompter=None):
        self._record("restore", key)
        return f"C:/projects/{key}"

    def load_by_name(self, key):
        self._record("load_by_name", key)

    def import_textures(self, key, prompter=None):
        self._record("import_textures", key)
        return f"C:/projects/{key}"

    def open_folder(self, key):
        self._record("open_folder", key)
        return f"C:/projects/{key}"

    def run_tool(self, key, name):
        self._record("run_tool", key, name)

    def reveal(self, key):
        self._record("reveal", key)
        return f"C:/projects/{key}"

    def reveal_path(self, path):
        self._record("reveal_path", path)
        return path

    def tile_sections(self):
        """A skeleton section of two skeletons (the chosen one first), the model and the rig scene, a template section of two rigs,
        and a problem tile."""
        import bmaya.maya.assetfiles as assetfiles
        if not self.rows:
            return []
        skeleton, model, template, rig = self.rows[0], self.rows[1], self.rows[2], self.rows[3]
        problem = dataclasses.replace(skeleton, key="weights", label="Skin weights", summary="stale", problem=True, more="Why it is stale.")
        tile = assetfiles.FileTile
        return [assetfiles.TileSection("skeleton", "Skeleton", "skeleton", (
                    tile("skeleton", "Skeleton", "skeleton", "default", skeleton.path, True, skeleton.modified, 2, True, skeleton),
                    tile("skeleton", "Skeleton", "skeleton", "alt", "C:/projects/alt", True, 1_700_000_100.0, 1, False))),
                assetfiles.TileSection("model", "Model", "look", (
                    tile("model", "Model", "look", "default", model.path, False, None, 0, True, model),)),
                assetfiles.TileSection("rig", "Rig scene", "rig", (
                    tile("rig", "Rig scene", "rig", "game", rig.path, True, rig.modified, 2, True, rig),)),
                assetfiles.TileSection("template", "Template", "rig", (
                    tile("template", "Template", "rig", "game", template.path, True, 1_700_000_200.0, 0, True, template),
                    tile("template", "Template", "rig", "face", "C:/projects/face", False, None, 0, False))),
                assetfiles.TileSection("weights", "Skin weights", "look", (
                    tile("weights", "Skin weights", "look", "default", problem.path, True, problem.modified, 2, True, problem),))]

    def publish_rig(self, prompter=None):
        self._record("publish_rig")
        return "C:/projects/publish/rig"

    def publish_look(self):
        self._record("publish_look")
        return "C:/projects/publish/look"

    def build_rig(self):
        self._record("build_rig")
        return "hero_game:rigRootModule1"

    def refresh(self):
        self.calls.append(("refresh",))


class FakeMarkup:
    """The MarkupModel surface the Markup tab reads and calls. Every command is recorded."""

    def __init__(self):
        import bmaya.core.observable
        from bmaya.core.fieldset import FieldState
        self.changed = bmaya.core.observable.Event()
        self.summary = "3 joint(s): 2 marked, 1 not"
        self.joints = ["|a", "|b", "|c"]
        self.marked = {"|a": {}, "|b": {}}
        self.unmarked = ["|c"]
        self.fields = {"usage": FieldState(None, True, 2), "side": FieldState("Left", False, 2),
                       "export": FieldState(None, True, 2), "skin": FieldState(True, False, 2)}
        self.usages = ["arm", "spine"]
        self.warnings = []
        self.controls = []
        self.active = []
        self.calls = []
        self.error = None

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)

    def set_active(self, active): self.active.append(active)
    def set_field(self, name, value): self._record("set_field", name, value)
    def add_markup(self, usage, side="Center", export=True, skin=True, numbered=False):
        self._record("add_markup", usage, side, export, skin, numbered)
    def remove(self): self._record("remove")
    def mirror_joints(self): self._record("mirror_joints")
    def add_twist_joints(self, prompter=None): self._record("add_twist_joints")


class FakeShapes:
    """The ShapeModel surface the Shapes tab reads and calls. Every command is recorded."""

    def __init__(self):
        import bmaya.core.observable
        from bmaya.core.fieldset import FieldState
        self.changed = bmaya.core.observable.Event()
        self.summary = "2 rig control(s)"
        self.controls = ["|a", "|b"]
        self.enum_names = ["Box", "Sphere", "Circle"]
        self.fields = {"shapeType": FieldState("Sphere", False, 2), "xray": FieldState(False, False, 2),
                       "wireframeAlpha": FieldState(None, True, 2), "scale": FieldState(2.0, False, 2),
                       "scaleX": FieldState(2.0, False, 2), "scaleY": FieldState(2.0, False, 2),
                       "scaleZ": FieldState(2.0, False, 2), "translateX": FieldState(None, True, 2),
                       "translateY": FieldState(0.0, False, 2), "translateZ": FieldState(0.0, False, 2),
                       "rotateX": FieldState(0.0, False, 2), "rotateY": FieldState(0.0, False, 2),
                       "rotateZ": FieldState(90.0, False, 2)}
        self.active = []
        self.calls = []
        self.error = None

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)

    def set_active(self, active): self.active.append(active)
    def set_field(self, name, value, mode="set"): self._record("set_field", name, value, mode)
    def nudge_field(self, name, amount, mode="set"): self._record("nudge_field", name, amount, mode)
    def begin_scrub(self): self._record("begin_scrub")
    def end_scrub(self): self._record("end_scrub")
    def copy_shape(self):
        self._record("copy_shape")
        return {"shapeType": "Sphere", "control": "|a"}
    def paste_shape(self):
        self._record("paste_shape")
        return list(self.controls)
    def mirror(self, left_to_right, fallback_rig_root=None): self._record("mirror", left_to_right, fallback_rig_root)
    def select_module_controls(self): self._record("select_module_controls")


class FakeNaming:
    """The NamingModel surface the Naming tab reads and calls. Every command is recorded."""

    def __init__(self):
        import bmaya.core.observable
        self.changed = bmaya.core.observable.Event()
        self.summary = "3 node(s): finger_00_L_JNT and 2 more"
        self.nodes = ["|a", "|b", "|c"]
        self.base, self.side, self.start_index = "finger", "Left", 4
        self.active = []
        self.calls = []
        self.error = None

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)
        return ["x"] * len(self.nodes)

    def set_active(self, active): self.active.append(active)
    def rename(self, base, side, start_index): return self._record("rename", base, side, start_index)
    def mirror(self): return self._record("mirror")


class FakeGuides:
    """The GuidesModel surface the Guides tab reads and calls. Every command is recorded."""

    def __init__(self):
        import bmaya.core.asset.guidepresets
        import bmaya.core.observable
        self.changed = bmaya.core.observable.Event()
        self.summary = "3 guide(s), 1 selected, 1 with warnings"
        self.display_size = 2.0
        self.guides = [
            {"name": "arm_00_L_GDE", "kind": "limb", "side": "Left", "jointCount": 3, "parent": None, "warnings": []},
            {"name": "hand_00_L_GDE", "kind": "chain", "side": "Left", "jointCount": 2, "parent": ["arm_00_L_GDE", 2],
             "warnings": ["pins 2 and 3 are in the same place"], "placement": "pins", "startIndex": 0},
            {"name": "spine_00_M_GDE", "kind": "chain", "side": "Center", "jointCount": 4, "parent": None, "warnings": [],
             "placement": "pins"},
        ]
        self.selected = ["hand_00_L_GDE"]
        presets = bmaya.core.asset.guidepresets
        self.presets = [presets.Preset("finger", presets.SHIPPED, "C:/shipped/finger.json"),
                        presets.Preset("wing", presets.USER, "C:/project/presets/rigging/guides/wing.json")]
        self.root = "C:/project"
        self.report = {"created": ["a", "b"], "moved": [], "changed": ["c"], "unguided": ["d"]}
        self.placement_reports = {name: {"guide": name, "placement": "curve", "fit": "cv", "jointCount": 4, "shapeCount": 3,
                                         "changed": True, "errors": [0.0, 0.02, 0.01, 0.0], "averageError": 0.0075,
                                         "maxError": 0.02, "chainLength": 30.0, "tolerance": 0.001, "exceedsTolerance": True,
                                         "movedChildren": [], "follower": None}
                                  for name in ("hand_00_L_GDE", "spine_00_M_GDE")}
        self.skeleton = True
        self.active = False
        self.active_calls = []
        self.refreshes = 0
        self.calls = []
        self.error = None

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)
        return []

    def project_root(self): return self.root
    def refresh(self): self.refreshes += 1

    def selected_guides(self): return [guide for guide in self.guides if guide["name"] in self.selected]

    def plan_edit(self, field, value):
        import bmaya.core.asset.guidefields
        return bmaya.core.asset.guidefields.plan_edit(self.selected_guides(), field, value)

    def apply_calls(self, calls):
        import json
        self._record("apply", tuple((call.command, call.guide, tuple(call.flags.items())) for call in calls))
        return [json.dumps(self.placement_reports[call.guide]) if call.command == "setRigGuidePlacement" else call.guide for call in calls]

    def set_active(self, active):
        self.active = active
        self.active_calls.append(active)

    def begin_scrub(self): self._record("scrub", True)
    def end_scrub(self): self._record("scrub", False)

    def select(self, names): self._record("select", tuple(names))
    def duplicate_selected(self): return self._record("duplicate")
    def delete_selected(self): return self._record("delete")

    def rename_selected(self, name):
        self._record("rename", name)
        return name

    def set_mirror(self, mirror): return self._record("mirror", mirror)
    def fit_lengths(self): return self._record("fit")
    def set_display_size(self, size): return self._record("display_size", size)
    def preview_skeleton(self, remove_unguided=False):
        self._record("preview", remove_unguided)
        return self.report
    def make_skeleton(self, remove_unguided=False): return self._record("make_skeleton", remove_unguided)
    def make_markers(self): return self._record("make_markers")
    def has_skeleton(self): return self.skeleton

    def make_guides_from_skeleton(self):
        self._record("from_skeleton")
        return ["arm_00_L_GDE"]
    def create_preset(self, name):
        self._record("create_preset", name)
        return "C:/project/presets/rigging/guides/%s.json" % name
    def load_preset(self, preset, parent=None): return self._record("load_preset", preset.name, parent)
    def delete_preset(self, preset): self._record("delete_preset", preset.name)
    def rename_preset(self, preset, new_name): self._record("rename_preset", preset.name, new_name)

    def add_guide(self, kind, name, side, joint_count=None, joint_names=None, parent=None, placement=None, curve_fit=None):
        self._record("add_guide", kind, name, side, joint_count, joint_names, parent, placement, curve_fit)
        return "%s_00_L_GDE" % name


class FakeSession:
    """The AssetEditorSession surface the window reads and calls. Every command is recorded."""

    def __init__(self, root, asset_id=HERO):
        import bmaya.core.asset.context
        import bmaya.core.observable
        self.changed = bmaya.core.observable.Event()
        self.selection_changed = bmaya.core.observable.Event()
        self.context = bmaya.core.asset.context.AssetContext(root)
        self.context.set_asset(asset_id)
        self.asset_ids = [HERO, VILLAIN]
        self.files = FakeFiles()
        self.markup = FakeMarkup()
        self.shapes = FakeShapes()
        self.naming = FakeNaming()
        self.guides = FakeGuides()
        import bmaya.maya.publishedload
        self.published = bmaya.maya.publishedload.PublishedLoadModel()   # the real model: it reads only files
        self.mismatch = ""
        self.rig = object()
        self.watching = []
        self.calls = []
        self.error = None

    def _record(self, *call):
        if self.error:
            raise RuntimeError(self.error)
        self.calls.append(call)

    def close(self): self.calls.append(("close",))
    def watch_selection(self, watch): self.watching.append(watch)
    def rig_mismatch(self): return self.mismatch
    def active_rig(self): return self.rig
    def refresh(self): self._record("refresh")
    def set_asset(self, asset_id): self._record("set_asset", asset_id)
    def use_active_rig(self): self._record("use_active_rig")
    def create_project(self, prompter=None): self._record("create_project")
    def create_asset(self, prompter=None): self._record("create_asset")
    def create_rig(self, prompter=None): self._record("create_rig")
    def create_look(self, prompter=None): self._record("create_look")


class EditorView(unittest.TestCase):

    def setUp(self):
        import bmaya.core.asset
        temp = tempfile.mkdtemp(prefix="bmaya_asset_editor_view_")
        self.addCleanup(shutil.rmtree, temp, True)
        self.root = os.path.join(temp, "projects")
        patcher = mock.patch.dict(os.environ, {"RIGGING_PROJECT_DIR": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)
        bmaya.core.asset.Project.create(os.path.join(self.root, "shooter", "main"))
        hero = bmaya.core.asset.Asset.create(HERO, "Character")
        hero.add_rig("game", bmaya.core.asset.SkeletonRef("default"))
        hero.add_rig("face", bmaya.core.asset.SkeletonRef("default"))
        hero.add_look("default", [bmaya.core.asset.SkeletonRef("default")])
        patcher = mock.patch("PySide6.QtWidgets.QMessageBox.critical", side_effect=AssertionError("unexpected dialog"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_files_tab_holds_the_published_loader_and_the_load_window_lists_assets_and_rigs(self):
        import bmaya.maya.publishedload
        import bmaya.maya_ui.publishedload
        window = self.window()
        self.assertIs(window.published_loader.model, window.session.published)
        picker = bmaya.maya_ui.publishedload.LoadPublishedWindow(bmaya.maya.publishedload.LoadPublishedSession())
        self.addCleanup(picker.deleteLater)
        picker.session.set_asset(HERO)
        self.assertEqual(sorted(picker.rig_picker.itemText(i) for i in range(picker.rig_picker.count())), ["face", "game"])
        self.assertEqual(picker.session.model.rig, picker.session.rig)
        self.assertFalse(picker.loader.load_button.isEnabled(), "the rig has no publish")
        self.assertRegex(picker.loader.message_label.text(), "has no publish")

    def window(self, session=None):
        import bmaya.maya_ui.asseteditor
        session = session or FakeSession(self.root)
        window = bmaya.maya_ui.asseteditor.AssetEditor(session)
        self.addCleanup(window.deleteLater)
        return window

    # ---- the header ----

    def test_the_header_shows_the_asset_and_its_owners(self):
        window = self.window()
        self.assertEqual(window.picker.currentText(), HERO)
        self.assertEqual([window.picker.itemText(i) for i in range(window.picker.count())], [HERO, VILLAIN])
        self.assertEqual([window.rig_combo.itemText(i) for i in range(window.rig_combo.count())], ["face", "game"])
        self.assertEqual((window.rig_combo.currentText(), window.look_combo.currentText()), ("face", "default"))

    def test_an_asset_with_no_skeleton_says_none_saved_and_disables_the_combo(self):
        window = self.window()
        self.assertEqual((window.skeleton_combo.isEnabled(), window.skeleton_combo.currentText()), (False, "none saved"))

    def test_picking_an_asset_in_the_list_sets_it(self):
        window = self.window()
        window.picker.activated.emit(1)
        self.assertEqual(window.session.calls, [("set_asset", VILLAIN)])

    def test_returning_a_typed_id_sets_it_and_programmatic_changes_do_not(self):
        window = self.window()
        window.picker.set_current(VILLAIN)
        window.picker.set_ids([HERO], HERO)
        self.assertEqual(window.session.calls, [])
        window.picker.setEditText("shooter\\main\\props\\crate")
        window.picker.lineEdit().returnPressed.emit()
        self.assertEqual(window.session.calls, [("set_asset", "shooter\\main\\props\\crate")])

    def test_picking_a_rig_sets_it_in_the_context(self):
        window = self.window()
        window.rig_combo.activated.emit(1)
        self.assertEqual(window.session.context.rig, "game")

    def test_use_active_rig_is_disabled_with_no_active_rig(self):
        session = FakeSession(self.root)
        session.rig = None
        window = self.window(session)
        self.assertFalse(window.use_rig_button.isEnabled())
        window.use_rig_button.click()
        self.assertEqual(session.calls, [])

    def test_use_active_rig_calls_the_session(self):
        window = self.window()
        window.use_rig_button.click()
        self.assertEqual(window.session.calls, [("use_active_rig",)])

    def test_the_refresh_button_reads_again(self):
        window = self.window()
        window.refresh_button.click()
        self.assertEqual(window.session.calls, [("refresh",)])

    def test_the_new_menu_has_four_actions_and_each_calls_the_session(self):
        window = self.window()
        self.assertEqual([action.text() for action in window.new_menu.actions()],
                         ["Project...", "Asset...", "Rig...", "Look..."])
        for key in ("project", "asset", "rig", "look"):
            window.new_actions[key].trigger()
        self.assertEqual([call[0] for call in window.session.calls],
                         ["create_project", "create_asset", "create_rig", "create_look"])

    # ---- the mismatch strip ----

    def test_the_mismatch_strip_shows_only_with_text_and_switch_uses_the_active_rig(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        self.assertFalse(window.mismatch_bar.isVisible())
        session.mismatch = "The active rig 'game' belongs to villain."
        session.changed.emit()
        self.assertTrue(window.mismatch_bar.isVisible())
        self.assertIn("villain", window.mismatch_label.text())
        window.switch_button.click()
        self.assertEqual(session.calls, [("use_active_rig",)])

    # ---- the Files tab ----

    def select(self, window, key, owner="default"):
        widget = window.tiles_view.tiles[(key, owner)]
        widget.clicked.emit(widget.tile)
        return widget

    def press(self, window, button, key="skeleton", owner="default"):
        """Selects a tile and clicks a button of the selection bar."""
        self.select(window, key, owner)
        window.selection_bar.buttons[button].click()

    def menu_texts(self, window, row):
        return [action.text() for action in window.tile_menu_for(tile_of(row)).actions()]

    def test_the_files_tab_is_a_tile_per_owner_of_each_file_type(self):
        window = self.window()
        view = window.tiles_view
        self.assertEqual(sorted(view.tiles), [("model", "default"), ("rig", "game"), ("skeleton", "alt"), ("skeleton", "default"),
                                              ("template", "face"), ("template", "game"), ("weights", "default")])
        self.assertTrue(view.tiles[("skeleton", "default")].tile.current)
        self.assertFalse(view.tiles[("skeleton", "alt")].tile.current)
        self.assertEqual(view.tiles[("template", "face")].lines(), ("face", "Not saved"))
        self.assertEqual(view.tiles[("skeleton", "default")].title(), "Skeleton")
        self.assertFalse(hasattr(window, "files_table"), "the table is gone: the tiles are the Files tab")

    def test_the_tiles_wrap_to_the_width_and_share_it(self):
        window = self.window()
        flow = window.tiles_view.flow
        cell = flow.tiles[0].cell.width() + flow.spacing   # the tiles' least width, whatever the font of this machine
        window.resize(2 * cell + 80, 700)   # room for two tiles and the window's margins
        window.show()
        _APP.processEvents()
        _APP.processEvents()
        narrow = flow.columns()
        self.assertEqual(narrow, 2, "a narrow dock gets two columns, not one wide tile per row")
        tiles = flow.tiles
        self.assertEqual(len({tile.width() for tile in tiles}), 1, "the tiles are as wide as each other")
        self.assertLessEqual(max(tile.geometry().right() for tile in tiles), flow.width())
        self.assertEqual(len({tile.geometry().left() for tile in tiles}), narrow)
        self.assertGreater(flow.height(), tiles[0].height(), "the rest wrap to more rows")
        rows_narrow = flow.height()
        window.resize(4 * cell + 80, 700)
        _APP.processEvents()
        _APP.processEvents()
        self.assertEqual(flow.columns(), 4)
        self.assertLess(flow.height(), rows_narrow, "a wider window needs fewer rows")

    def test_a_tile_is_as_tall_as_its_font_needs(self):
        from PySide6 import QtGui, QtWidgets
        import bmaya.maya_ui.filetiles
        window = self.window()
        tile = window.tiles_view.tiles[("skeleton", "default")].tile
        small = bmaya.maya_ui.filetiles.FileTileWidget(tile)
        parent = QtWidgets.QWidget()
        self.addCleanup(parent.deleteLater)
        font = QtGui.QFont(parent.font())
        font.setPointSize(24)
        parent.setFont(font)
        large = bmaya.maya_ui.filetiles.FileTileWidget(tile, parent)
        self.assertGreater(large.cell.height(), small.cell.height())
        self.assertGreaterEqual(large.cell.height(), 3 * large.fontMetrics().height())

    def test_the_selection_bar_names_the_tile_and_offers_what_it_can_do(self):
        window = self.window()
        bar = window.selection_bar
        self.assertEqual(bar.title.text(), "Select a tile")
        self.assertTrue(all(button.isHidden() for button in bar.buttons.values()))
        self.select(window, "skeleton")
        self.assertEqual(bar.title.text(), "Skeleton: default")
        self.assertEqual(bar.pill.text(), "Saved")
        self.assertEqual([name for name, button in bar.buttons.items() if not button.isHidden()], ["save", "load"])
        self.select(window, "weights")
        self.assertEqual(bar.pill.text(), "Problem")
        self.select(window, "template", "face")
        self.assertEqual(bar.pill.text(), "Not saved")
        self.assertEqual([name for name, button in bar.buttons.items() if not button.isHidden()], ["make_current"])
        self.select(window, "template", "game")
        self.assertEqual([name for name, button in bar.buttons.items() if not button.isHidden()], [], "a template has no Save or Load")
        self.select(window, "rig", "game")
        self.assertEqual([name for name, button in bar.buttons.items() if not button.isHidden()], ["save", "load", "build"])

    def test_the_details_follow_the_selected_tile(self):
        window = self.window()
        details = window.details
        self.assertFalse(details.hint.isHidden())
        self.select(window, "weights")
        self.assertTrue(details.hint.isHidden())
        self.assertEqual(details.more.text(), "Why it is stale.")
        self.assertEqual(details.values["Status"].text(), "stale")
        self.select(window, "template", "face")
        self.assertIn("Make Current", details.values["Status"].text())
        self.assertTrue(details.more.isHidden())

    def test_the_selected_tile_stays_selected_when_the_files_are_read_again(self):
        window = self.window()
        view = window.tiles_view
        self.select(window, "skeleton", "alt")
        window.session.changed.emit()
        self.assertTrue(view.tiles[("skeleton", "alt")].selected)
        self.assertEqual(window.selection_bar.title.text(), "Skeleton: alt")
        window.session.files.tile_sections = lambda: []
        window.session.changed.emit()
        self.assertEqual(view.tiles, {})
        self.assertEqual(window.selection_bar.title.text(), "Select a tile", "a tile that is gone is no longer selected")

    def test_the_details_and_the_look_status_fold_and_stay_as_they_were_left(self):
        from PySide6 import QtCore
        import bmaya.maya_ui.asseteditor
        path = os.path.join(self.root, "..", "editor.ini")
        settings = QtCore.QSettings(path, QtCore.QSettings.Format.IniFormat)
        window = bmaya.maya_ui.asseteditor.AssetEditor(FakeSession(self.root), settings=settings)
        self.addCleanup(window.deleteLater)
        self.assertFalse(window.details_section.is_expanded)
        self.assertFalse(window.look_box.is_expanded)
        window.details_section.set_expanded(True)
        window.look_box.set_expanded(True)
        window.details_section.set_expanded(False)
        again = bmaya.maya_ui.asseteditor.AssetEditor(FakeSession(self.root), settings=settings)
        self.addCleanup(again.deleteLater)
        self.assertFalse(again.details_section.is_expanded)
        self.assertTrue(again.look_box.is_expanded)

    def test_save_and_load_buttons_call_the_files_model_and_a_save_says_where_it_went(self):
        window = self.window()
        self.press(window, "load")
        self.assertEqual(window.session.files.calls, [("load", "skeleton")])
        self.assertEqual(window.status_label.text(), "")
        self.press(window, "save")
        self.assertEqual(window.session.files.calls[-1], ("save", "skeleton"))
        self.assertIn("Saved C:/projects/skeleton", window.status_label.text())

    def test_a_blocked_button_is_disabled_and_its_tool_tip_is_the_reason(self):
        window = self.window()
        self.select(window, "model")
        buttons = window.selection_bar.buttons
        self.assertFalse(buttons["save"].isEnabled())
        self.assertEqual(buttons["save"].toolTip(), "There are no meshes.")
        self.assertFalse(buttons["load"].isEnabled())
        self.select(window, "skeleton")
        self.assertTrue(buttons["save"].isEnabled())
        self.assertIn("local version", buttons["save"].toolTip())

    def test_build_rig_is_a_button_on_the_rig_tile_and_off_with_no_rig(self):
        window = self.window()
        self.press(window, "build", "rig", "game")
        self.assertIn(("build_rig",), window.session.files.calls)
        self.assertFalse(hasattr(window, "ignore_hash_check"), "the fallback is always on (RigModules D70)")
        window.session.context.set_asset(VILLAIN)
        window.session.changed.emit()
        self.select(window, "rig", "game")
        self.assertFalse(window.selection_bar.buttons["build"].isEnabled())
        self.assertEqual(window.selection_bar.buttons["build"].toolTip(), "Pick a rig first.")
        menu = window.tile_menu_for(window.tiles_view.tiles[("rig", "game")].tile)
        self.assertFalse(next(action for action in menu.actions() if action.text() == "Build Rig").isEnabled())

    def test_a_tiles_menu_has_what_its_file_type_does_and_open_in_explorer_last(self):
        window = self.window()
        menu = lambda key, owner="default": window.tile_menu_for(window.tiles_view.tiles[(key, owner)].tile)
        self.assertEqual([action.text() for action in menu("skeleton").actions()],
                         ["Save", "Load", "", "Restore Version...", "", "Open in Explorer"])
        self.assertEqual([action.text() for action in menu("rig", "game").actions()],
                         ["Save", "Load", "Build Rig", "", "Restore Version...", "", "Open in Explorer"])
        self.assertEqual([action.text() for action in menu("model").actions()], ["Save", "Load", "", "Open in Explorer"])
        self.assertEqual([action.text() for action in menu("template", "game").actions()],
                         ["Restore Version...", "", "Open in Explorer"], "a template has no Save or Load")
        save = menu("model").actions()[0]
        self.assertEqual((save.isEnabled(), save.toolTip()), (False, "There are no meshes."))
        menu("skeleton").actions()[0].trigger()
        self.assertEqual(window.session.files.calls[-1], ("save", "skeleton"))
        menu("model").actions()[-1].trigger()
        self.assertEqual(window.session.files.calls[-1], ("reveal", "model"))

    def test_another_owners_tile_can_be_made_current_or_shown_in_explorer(self):
        window = self.window()
        menu = window.tile_menu_for(window.tiles_view.tiles[("template", "face")].tile)
        self.assertEqual([action.text() for action in menu.actions()], ["Make Rig Current", "", "Open in Explorer"])
        menu.actions()[0].trigger()
        self.assertEqual(window.session.context.rig, "face")
        menu.actions()[-1].trigger()
        self.assertEqual(window.session.files.calls[-1], ("reveal_path", "C:/projects/face"))
        window.session.context.set_rig("game")
        self.press(window, "make_current", "template", "face")
        self.assertEqual(window.session.context.rig, "face", "the selection bar's button does what the menu item does")

    def test_the_restore_item_restores_through_the_files_model(self):
        window = self.window()
        window.tile_menu_for(window.tiles_view.tiles[("skeleton", "default")].tile).actions()[3].trigger()
        self.assertEqual(window.session.files.calls[-1], ("restore", "skeleton"))
        self.assertIn("Restored C:/projects/skeleton", window.status_label.text())

    def test_a_double_click_loads_the_current_owner_and_makes_another_current(self):
        window = self.window()
        view = window.tiles_view
        view.tiles[("skeleton", "default")].activated.emit(view.tiles[("skeleton", "default")].tile)
        self.assertEqual(window.session.files.calls[-1], ("load", "skeleton"))
        view.tiles[("template", "face")].activated.emit(view.tiles[("template", "face")].tile)
        self.assertEqual(window.session.context.rig, "face")

    def test_a_folder_row_has_an_open_folder_menu_item_and_counts_its_files(self):
        window = self.window()
        textures = dataclasses.replace(row("textures", "Textures", "look", "default", saves=False, loads=False), opens_folder=True,
                                       file_count=3, note="2 meshes mapped", versions=0)
        missing = dataclasses.replace(textures, key="more", file_count=None, exists=False, note="",
                                      open_blocked="The asset has no look.")
        self.assertEqual(self.menu_texts(window, textures), ["Open Folder", "", "Open in Explorer"])
        window.tile_menu_for(tile_of(textures)).actions()[0].trigger()
        self.assertEqual(window.session.files.calls[-1], ("open_folder", "textures"))
        blocked = window.tile_menu_for(tile_of(missing)).actions()[0]
        self.assertFalse(blocked.isEnabled())
        self.assertEqual(blocked.toolTip(), "The asset has no look.")
        import bmaya.maya_ui.filetiles
        self.assertEqual(bmaya.maya_ui.filetiles.FileTileWidget(tile_of(textures)).lines()[1], "3 files")
        self.assertEqual(bmaya.maya_ui.filetiles.FileTileWidget(tile_of(missing)).lines()[1], "No folder")

    def test_the_import_textures_menu_item_asks_the_files_model_and_says_where_it_went(self):
        window = self.window()
        textures = dataclasses.replace(row("textures", "Textures", "look", "default", saves=False, loads=False), opens_folder=True,
                                       imports_images=True, versions=0)
        blocked = dataclasses.replace(textures, key="more", save_blocked="The rig is not in the scene.")
        self.assertEqual(self.menu_texts(window, textures), ["Import Textures...", "Open Folder", "", "Open in Explorer"])
        window.tile_menu_for(tile_of(textures)).actions()[0].trigger()
        self.assertEqual(window.session.files.calls[-1], ("import_textures", "textures"))
        self.assertIn("Imported textures into C:/projects/textures", window.status_label.text())
        off = window.tile_menu_for(tile_of(blocked)).actions()[0]
        self.assertFalse(off.isEnabled())
        self.assertEqual(off.toolTip(), "The rig is not in the scene.")

    def test_a_row_that_is_several_files_says_its_summary_and_a_problem_and_its_tools_come_first_on_its_menu(self):
        window = self.window()
        tools = (window_row_tool("open_pose_solvers", "Open Pose Solvers"), window_row_tool("save_poses", "Save Poses", blocked="Nothing to save."))
        poses = dataclasses.replace(row("poses", "Poses", None, None, saves=False, loads=False), summary="2 solvers: 1 saved, 1 file is stale",
                                    problem=True, detail="a: saved\nb: file is stale", tools=tools, versions=0)
        import bmaya.maya_ui.filetiles
        widget = bmaya.maya_ui.filetiles.FileTileWidget(tile_of(poses))
        self.assertEqual(widget.lines()[0], "2 solvers: 1 saved, 1 file is stale")
        self.assertTrue(bmaya.maya_ui.filetiles.tile_problem(widget.tile))
        self.assertEqual(self.menu_texts(window, poses), ["Open Pose Solvers", "Save Poses", "", "Open in Explorer"])
        menu = window.tile_menu_for(tile_of(poses))
        self.assertEqual([action.isEnabled() for action in menu.actions()][:2], [True, False])
        menu.actions()[0].trigger()
        self.assertEqual(window.session.files.calls[-1], ("run_tool", "poses", "open_pose_solvers"))

    def test_load_by_name_is_on_the_menu_and_off_when_load_is_blocked(self):
        window = self.window()
        weights = dataclasses.replace(row("weights", "Skin weights", "look", "default", saves=False, loads=False), versions=0, loads_by_name=True)
        blocked = dataclasses.replace(weights, key="other", load_blocked="The rig is not in the scene.")
        self.assertEqual(self.menu_texts(window, weights), ["Load by Name", "", "Open in Explorer"])
        window.tile_menu_for(tile_of(weights)).actions()[0].trigger()
        self.assertEqual(window.session.files.calls[-1], ("load_by_name", "weights"))
        action = window.tile_menu_for(tile_of(blocked)).actions()[0]
        self.assertEqual((action.isEnabled(), action.toolTip()), (False, "The rig is not in the scene."))

    def test_a_rows_scene_tools_run_through_the_files_model(self):
        import bmaya.maya.assetfiles
        window = self.window()
        tools = (bmaya.maya.assetfiles.RowTool("add_foot_markers", "Add Foot Markers", "Makes the six markers."),
                 bmaya.maya.assetfiles.RowTool("select_markers", "Select Markers", "Selects them.",
                                               blocked="There are no marker locators in the scene."))
        markers = dataclasses.replace(row("markers", "Markers", None, None, saves=False, loads=False), tools=tools)
        self.assertEqual(self.menu_texts(window, markers), ["Add Foot Markers", "Select Markers", "", "Restore Version...", "", "Open in Explorer"])
        add, select = window.tile_menu_for(tile_of(markers)).actions()[:2]
        self.assertEqual((add.isEnabled(), add.toolTip()), (True, "Makes the six markers."))
        self.assertEqual((select.isEnabled(), select.toolTip()), (False, "There are no marker locators in the scene."))
        add.trigger()
        self.assertEqual(window.session.files.calls[-1], ("run_tool", "markers", "add_foot_markers"))

    def test_the_look_status_shows_each_mesh_and_enables_the_resave_only_when_something_needs_it(self):
        import bmaya.core.asset.lookstatus as lookstatus
        window = self.window()
        window.session.changed.emit()
        self.assertTrue(window.look_box.isHidden(), "no look was applied in this session")
        window.session.files.rows.append(row("weights", "Skin weights", "look", "default"))
        status = lookstatus.LookStatus("hero:lookRoot", False, (
            lookstatus.MeshStatus("id1", "body_geo", "loaded", (), False),
            lookstatus.MeshStatus("id2", "hat_geo", "rigid", ("the topology changed",), True)))
        window.session.files.look_status = status
        window.session.changed.emit()
        self.assertFalse(window.look_box.isHidden())
        self.assertEqual(window.look_model.rowCount(), 2)
        self.assertIn("1 rigid", window.look_summary.text())
        self.assertTrue(window.resave_button.isEnabled())
        window.resave_button.click()
        self.assertIn(("save", "weights"), window.session.files.calls)
        window.session.files.look_status = status.saved({"id2"})
        window.session.changed.emit()
        self.assertFalse(window.resave_button.isEnabled(), "every mesh reads as loaded")

    def test_the_publish_buttons_call_the_files_model_and_breaking_changes_are_shown(self):
        window = self.window()
        window.session.files.breaking = {"game": ["[Center, b] was removed"]}
        window.session.changed.emit()
        self.assertTrue(window.issues.buttons["warning"].isVisibleTo(window))
        self.assertEqual(window.issues.buttons["warning"].text(), "1")
        self.assertIn("[Center, b] was removed", window.issues.lines["warning"][0])
        window.publish_rig_button.click()
        window.publish_look_button.click()
        self.assertEqual(window.session.files.calls[-2:], [("publish_rig",), ("publish_look",)])
        self.assertIn("Published C:/projects/publish/look", window.status_label.text())
        window.session.files.breaking = {}
        window.session.changed.emit()
        self.assertFalse(window.issues.buttons["warning"].isVisibleTo(window))

    def test_the_far_right_publishing_tab_has_the_publish_buttons_and_the_published_loader(self):
        window = self.window()
        tab = window.tabs.widget(window.tabs.count() - 1)
        self.assertEqual(window.tabs.tabText(window.tabs.count() - 1), "Publishing")
        for widget in (window.published_loader, window.publish_rig_button, window.publish_look_button):
            self.assertTrue(tab.isAncestorOf(widget))
        self.assertFalse(hasattr(window, "build_button"), "Build Rig is on the rig tile")
        self.assertFalse(hasattr(window, "publish_button"), "there is no Publish menu")
        window.session.context.set_asset(VILLAIN)
        window.session.changed.emit()
        self.assertFalse(window.publish_rig_button.isEnabled(), "no rig to publish")

    def test_a_message_shows_only_when_there_is_one_and_one_line_of_it(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        self.assertFalse(window.files_notice.isVisible())
        session.files.rows, session.files.message = [], "Pick an asset.\nThen pick its rig."
        session.changed.emit()
        self.assertEqual((window.files_notice.isVisible(), window.files_notice.label.text()), (True, "Pick an asset."))
        self.assertEqual(window.files_notice.details, "Pick an asset.\nThen pick its rig.")

    # ---- errors ----

    def test_a_command_error_goes_to_the_status_line_and_never_raises(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.files.error = "There are no joints in the scene."
        self.press(window, "save")
        self.assertEqual(window.status_label.text(), "There are no joints in the scene.")

    def test_twenty_errors_are_counted_not_spread_over_the_window(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.files.error = "\n".join(f"module{number}: bad socket" for number in range(20))
        self.press(window, "save")
        self.assertEqual(window.status_label.text().count("\n"), 0, "the status line says one line of it")
        self.assertIn("module0: bad socket", window.status_label.text())
        self.assertEqual(window.issues.buttons["error"].text(), "20")
        self.assertTrue(window.issues.buttons["error"].isVisibleTo(window))
        from PySide6 import QtWidgets
        window.issues.buttons["error"].click()
        popup = window.issues.popup
        view = popup.findChild(QtWidgets.QListWidget)
        self.assertEqual(view.count(), 20)
        self.assertLessEqual(popup.height(), 240, "the popup scrolls instead of growing")
        popup.close()
        session.files.error = None
        self.press(window, "save")
        self.assertFalse(window.issues.buttons["error"].isVisibleTo(window), "the next command clears the errors")

    def test_an_invalid_typed_id_is_reported_not_raised(self):
        import bmaya.core.asset
        session = FakeSession(self.root)
        session.set_asset = mock.Mock(side_effect=bmaya.core.asset.AssetIdError("bad id"))
        window = self.window(session)
        window.picker.setEditText("Bad Id")
        window.picker.lineEdit().returnPressed.emit()
        self.assertEqual(window.status_label.text(), "bad id")

    # ---- the Markup tab ----

    def show_markup(self, window):
        window.show()
        window.tabs.setCurrentWidget(window.markup_tab)

    def test_the_markup_model_reads_only_while_its_tab_shows(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        self.assertEqual(session.markup.active, [False])
        window.tabs.setCurrentWidget(window.markup_tab)
        window.tabs.setCurrentIndex(0)
        window.tabs.setCurrentWidget(window.markup_tab)
        window.hide()
        self.assertEqual(session.markup.active, [False, True, False, True, False])
        self.assertEqual(session.shapes.active, [False, False, False, False, False])

    def test_the_form_shows_each_fields_value_and_mixed(self):
        from PySide6 import QtCore
        window = self.window()
        form = window.markup_form
        self.assertEqual(form.editors["side"].currentText(), "Left")
        self.assertEqual(form.editors["usage"].currentText(), "")
        self.assertEqual(form.editors["usage"].lineEdit().placeholderText(), "Mixed")
        self.assertEqual(form.editors["export"].checkState(), QtCore.Qt.CheckState.PartiallyChecked)
        self.assertEqual(form.editors["skin"].checkState(), QtCore.Qt.CheckState.Checked)

    def test_the_summary_and_the_suggestions_show(self):
        window = self.window()
        self.assertEqual(window.markup_summary.text(), "3 joint(s): 2 marked, 1 not")
        combo = window.markup_form.editors["usage"]
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], ["arm", "spine"])

    def test_editing_a_field_sets_it_on_the_model_and_showing_it_does_not(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.markup.changed.emit()
        self.assertEqual(session.markup.calls, [])
        side = window.markup_form.editors["side"]
        side.setCurrentIndex(side.findText("Right"))
        side.activated.emit(side.currentIndex())
        window.markup_form.editors["export"].click()
        usage = window.markup_form.editors["usage"]
        usage.setEditText("hand")
        usage.lineEdit().editingFinished.emit()
        self.assertEqual(session.markup.calls, [("set_field", "side", "Right"), ("set_field", "export", True),
                                                ("set_field", "usage", "hand")])

    def test_a_mixed_choice_row_is_not_an_edit_and_goes_when_a_value_is_shown(self):
        from bmaya.core.fieldset import FieldState
        session = FakeSession(self.root)
        window = self.window(session)
        side = window.markup_form.editors["side"]
        window.markup_form.set_state("side", FieldState(None, True, 2))
        self.assertEqual((side.currentText(), side.count()), ("Mixed", 4))
        side.activated.emit(0)
        self.assertEqual(session.markup.calls, [])
        window.markup_form.set_state("side", FieldState("Right", False, 2))
        self.assertEqual((side.currentText(), side.count()), ("Right", 3))

    def test_the_form_and_remove_are_off_with_no_marked_joint(self):
        session = FakeSession(self.root)
        session.markup.marked = {}
        window = self.window(session)
        session.markup.changed.emit()
        self.assertFalse(window.markup_form.isEnabled())
        self.assertFalse(window.remove_markup_button.isEnabled())

    def test_the_buttons_call_the_model(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.remove_markup_button.click()
        window.mirror_joints_button.click()
        window.twist_button.click()
        self.assertEqual([call[0] for call in session.markup.calls], ["remove", "mirror_joints", "add_twist_joints"])

    def test_the_add_box_shows_only_with_unmarked_joints_and_counts_them(self):
        session = FakeSession(self.root)
        window = self.window(session)
        self.show_markup(window)
        self.assertTrue(window.add_box.isVisibleTo(window))
        self.assertEqual(window.add_markup_button.text(), "Add Markup to 1 Joint(s)")
        session.markup.unmarked = []
        session.markup.changed.emit()
        self.assertFalse(window.add_box.isVisibleTo(window))

    def test_add_markup_sends_the_forms_values_and_the_number_box(self):
        session = FakeSession(self.root)
        session.markup.unmarked = ["|c", "|d"]
        window = self.window(session)
        session.markup.changed.emit()
        self.assertTrue(window.number_check.isEnabled())
        window.add_form.editors["usage"].setEditText("spine")
        window.add_form.editors["side"].setCurrentIndex(window.add_form.editors["side"].findText("Left"))
        window.add_form.editors["skin"].click()
        self.assertTrue(window.number_check.isChecked(), "numbering is on by default")
        window.add_markup_button.click()
        self.assertEqual(session.markup.calls, [("add_markup", "spine", "Left", True, False, True)])
        window.number_check.setChecked(False)
        session.markup.changed.emit()
        self.assertFalse(window.number_check.isChecked(), "a choice is kept while several joints stay selected")
        session.markup.unmarked = ["|c"]
        session.markup.changed.emit()
        session.markup.unmarked = ["|c", "|d"]
        session.markup.changed.emit()
        self.assertTrue(window.number_check.isChecked(), "ticked again when several joints are selected")

    def test_the_number_box_is_off_for_one_joint(self):
        window = self.window()
        self.assertFalse(window.number_check.isEnabled())
        self.assertFalse(window.number_check.isChecked())

    def test_editing_the_add_form_changes_nothing(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.add_form.editors["usage"].setEditText("spine")
        window.add_form.editors["usage"].lineEdit().editingFinished.emit()
        window.add_form.editors["export"].click()
        self.assertEqual(session.markup.calls, [])   # only Add Markup writes

    def test_warnings_show_only_when_there_are_some(self):
        session = FakeSession(self.root)
        window = self.window(session)
        self.show_markup(window)
        self.assertFalse(window.issues.buttons["warning"].isVisibleTo(window))
        session.markup.warnings = ["2 joints share side Center and usage 'arm': a, b"]
        session.markup.changed.emit()
        self.assertTrue(window.issues.buttons["warning"].isVisibleTo(window))
        self.assertIn("share side Center", window.issues.lines["warning"][0])

    def test_selected_controls_are_listed_and_cannot_be_edited(self):
        import rigmodules.query
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        session.markup.controls = [rigmodules.query.RigControl("hero:arm_00_L_CTRL", "hero:arm_00_L_MOD", "FkChain",
                                                               "Left", "arm", "hero:arm_00_R_CTRL")]
        window = self.window(session)
        self.show_markup(window)
        session.markup.changed.emit()
        model = window.controls_model
        self.assertEqual([model.data(model.index(0, c)) for c in range(5)],
                         ["hero:arm_00_L_CTRL", "hero:arm_00_L_MOD", "Left", "arm", "hero:arm_00_R_CTRL"])
        self.assertEqual(window.controls_table.editTriggers(), QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.assertTrue(window.controls_table.isVisibleTo(window))

    def test_the_controls_table_is_hidden_with_no_controls(self):
        window = self.window()
        self.assertFalse(window.controls_table.isVisibleTo(window))

    def test_a_markup_error_goes_to_the_status_line(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.markup.error = "That would give 2 joints side Left and usage 'arm'."
        window.markup_form.editors["skin"].click()
        self.assertEqual(window.status_label.text(), "That would give 2 joints side Left and usage 'arm'.")

    # ---- the Shapes tab ----

    def show_shapes(self, window):
        window.show()
        window.tabs.setCurrentWidget(window.shapes_tab)

    def test_the_tabs_are_files_markup_shapes_naming_guides_and_publishing(self):
        window = self.window()
        self.assertEqual([window.tabs.tabText(i) for i in range(window.tabs.count())],
                         ["Files", "Markup", "Shapes", "Naming", "Guides", "Publishing"])

    def test_a_middle_drag_on_a_shape_number_nudges_it_by_1_or_by_0_point_1_with_ctrl(self):
        from PySide6 import QtCore, QtGui, QtTest
        session = FakeSession(self.root)
        window = self.window(session)
        self.show_shapes(window)
        edit = window.transform_form.editors["translateY"]
        middle, left = QtCore.Qt.MouseButton.MiddleButton, QtCore.Qt.MouseButton.LeftButton
        none, ctrl = QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.KeyboardModifier.ControlModifier

        def drag(dx, modifier):
            start = QtCore.QPointF(20, 5)
            for kind, point, buttons in ((QtCore.QEvent.Type.MouseButtonPress, start, middle),
                                         (QtCore.QEvent.Type.MouseMove, start + QtCore.QPointF(dx, 0), middle),
                                         (QtCore.QEvent.Type.MouseButtonRelease, start + QtCore.QPointF(dx, 0), QtCore.Qt.MouseButton.NoButton)):
                button = middle if kind != QtCore.QEvent.Type.MouseMove else left
                event = QtGui.QMouseEvent(kind, point, QtCore.QPointF(edit.mapToGlobal(point.toPoint())), button, buttons, modifier)
                edit.event(event)
        drag(16, none)
        drag(-8, ctrl)
        self.assertEqual([call[1:] for call in session.shapes.calls if call[0] == "nudge_field"],
                         [("translateY", 2.0, "set"), ("translateY", -0.1, "set")])
        self.assertEqual([call[0] for call in session.shapes.calls],
                         ["begin_scrub", "nudge_field", "end_scrub", "begin_scrub", "nudge_field", "end_scrub"],
                         "each drag is one group, opened on the press and closed on the release")

    def test_copy_and_paste_shape_buttons_call_the_model(self):
        session = FakeSession(self.root)
        window = self.window(session)
        self.show_shapes(window)
        window.copy_shape_button.click()
        window.paste_shape_button.click()
        self.assertEqual([call[0] for call in session.shapes.calls], ["copy_shape", "paste_shape"])

    # ---- the Guides tab ----

    def test_the_guides_tab_is_a_scroll_area_and_its_model_reads_only_while_it_shows(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        window = self.window(session)
        self.assertIsInstance(window.guides_tab, QtWidgets.QScrollArea)
        window.show()
        self.assertEqual(session.guides.active_calls[-1:], [False])
        window.tabs.setCurrentWidget(window.guides_tab)
        self.assertEqual(session.guides.active_calls[-1:], [True])
        session.changed.emit()
        self.assertEqual(session.guides.refreshes, 1, "an active tab reads again when the asset or its files change")
        window.tabs.setCurrentIndex(0)
        self.assertEqual(session.guides.active_calls[-1:], [False])
        session.changed.emit()
        self.assertEqual(session.guides.refreshes, 1, "a hidden tab does not read")

    def test_the_guides_tab_background_is_the_same_as_the_other_tabs(self):
        from PySide6 import QtCore
        import bmaya.maya_ui.theme
        window = self.window()
        bmaya.maya_ui.theme.apply(window)   # the dock host does this in Maya
        window.resize(700, 600)
        window.show()
        self.addCleanup(window.close)
        colours = {}
        for name in ("markup_tab", "guides_tab"):
            tab = getattr(window, name)
            window.tabs.setCurrentWidget(tab)
            image = window.grab().toImage()
            # A point inside the tab's own margin, where nothing is drawn but the background.
            point = tab.mapTo(window, tab.rect().topLeft()) + QtCore.QPoint(3, 3)
            colours[name] = image.pixelColor(point).name()
        self.assertEqual(colours["guides_tab"], colours["markup_tab"])
        self.assertEqual(colours["guides_tab"], bmaya.maya_ui.theme.DARK.raised)

    def test_the_guide_tree_nests_a_guide_under_its_parent_and_shows_the_selection_and_warnings(self):
        tab = self.window().guides_tab
        top = [tab.tree.topLevelItem(i).text(0) for i in range(tab.tree.topLevelItemCount())]
        self.assertEqual(top, ["arm_00_L_GDE", "spine_00_M_GDE"])
        hand = tab.tree.topLevelItem(0).child(0)
        self.assertEqual((hand.text(0), hand.text(4), hand.isSelected()), ("hand_00_L_GDE", "1", True))
        self.assertIn("pins 2 and 3", hand.toolTip(4))
        self.assertIn("3 guide(s)", tab.summary.text())

    def test_picking_rows_selects_those_guides_in_the_scene(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        tab.tree.topLevelItem(1).setSelected(True)
        self.assertEqual(session.guides.calls[-1], ("select", ("hand_00_L_GDE", "spine_00_M_GDE")))

    def test_the_guide_buttons_call_the_model(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        for action in (tab.duplicate_action, tab.delete_action, tab.mirror_on_action, tab.mirror_off_action, tab.fit_action,
                       tab.make_markers_action):
            action.trigger()
        self.assertEqual(session.guides.calls,
                         [("duplicate",), ("delete",), ("mirror", True), ("mirror", False), ("fit",), ("make_markers",)])

    def test_rename_asks_for_a_name_and_is_on_only_for_one_selected_guide(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        window = self.window(session)
        tab = window.guides_tab
        self.assertTrue(tab.rename_action.isEnabled())
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("armB_00_L_GDE", True)) as ask:
            tab.rename_action.trigger()
        self.assertEqual(ask.call_args.kwargs["text"], "hand_00_L_GDE", "the dialog starts from the current name")
        self.assertEqual(session.guides.calls, [("rename", "armB_00_L_GDE")])
        self.assertIn("Renamed hand_00_L_GDE to armB_00_L_GDE", window.status_label.text())
        session.guides.selected = ["arm_00_L_GDE", "spine_00_M_GDE"]
        session.guides.changed.emit()
        self.assertFalse(tab.rename_action.isEnabled())
        session.guides.selected = []
        session.guides.changed.emit()
        self.assertFalse(tab.delete_action.isEnabled())

    def test_rename_does_nothing_when_cancelled_or_the_name_is_unchanged(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        for answer in (("x_00_L_GDE", False), ("hand_00_L_GDE", True), ("  ", True)):
            with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=answer):
                tab.rename_action.trigger()
        self.assertEqual(session.guides.calls, [])

    def test_make_skeleton_shows_the_preview_and_makes_it_only_on_yes(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        import bmaya.maya_ui.guidespanel
        with mock.patch.object(bmaya.maya_ui.guidespanel, "confirm_report", return_value=False) as question:
            tab.make_skeleton_action.trigger()
        shown = question.call_args.args[2]
        self.assertIn("Create 2: a, b", shown)
        self.assertIn("Leave (no guide makes them) 1: d", shown)
        self.assertEqual(session.guides.calls, [("preview", False)])

        tab.remove_unguided_action.setChecked(True)
        session.guides.calls.clear()
        with mock.patch.object(bmaya.maya_ui.guidespanel, "confirm_report", return_value=True):
            tab.make_skeleton_action.trigger()
        self.assertEqual(session.guides.calls, [("preview", True), ("make_skeleton", True)])

    def test_a_long_preview_sits_in_a_resizable_scrolling_dialog_with_both_buttons(self):
        from PySide6 import QtWidgets
        import bmaya.maya_ui.widgets
        text = "\n".join("Create %d: joint_%03d_L_JNT" % (i, i) for i in range(400))
        dialog = bmaya.maya_ui.widgets.build_report_dialog(None, "Make Skeleton", text, "Make Skeleton")
        report = dialog.findChild(QtWidgets.QPlainTextEdit)
        self.assertTrue(report.isReadOnly())
        self.assertEqual(report.toPlainText(), text)
        self.assertTrue(dialog.isSizeGripEnabled())
        self.assertLess(dialog.height(), 600, "a long report scrolls instead of growing the dialog")
        labels = sorted(button.text() for button in dialog.findChildren(QtWidgets.QPushButton))
        self.assertEqual(labels, ["Cancel", "Make Skeleton"])

    def test_the_add_guide_dialog_has_combos_for_type_side_and_joint_count(self):
        from PySide6 import QtWidgets
        import bmaya.maya_ui.guidespanel
        session = FakeSession(self.root)
        dialog = bmaya.maya_ui.guidespanel.AddGuideDialog(None, session.guides.guides, session.guides.selected)
        for combo in (dialog.kind_combo, dialog.side_combo, dialog.count_combo):
            self.assertIsInstance(combo, QtWidgets.QComboBox)
        ok = dialog.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self.assertFalse(ok.isEnabled(), "a guide needs a name")
        dialog.name_edit.setText("tail")
        dialog.side_combo.setCurrentText("Left")
        dialog.count_combo.setCurrentText("8")
        self.assertTrue(ok.isEnabled())
        self.assertEqual(dialog.parent_combo.currentText(), "hand_00_L_GDE.end", "it defaults to the selected guide's end")
        self.assertEqual(dialog.values(), {"kind": "chain", "placement": "pins", "curve_fit": None, "name": "tail", "side": "Left",
                                           "joint_count": 8, "joint_names": None, "parent": "hand_00_L_GDE.end"})

    def test_a_chain_picks_its_shape_and_a_cv_curve_passes_the_curve_fit(self):
        import bmaya.maya_ui.guidespanel
        dialog = bmaya.maya_ui.guidespanel.AddGuideDialog(None, [], [])
        dialog.name_edit.setText("tail")
        self.assertEqual(dialog.shape_combo.currentText(), "Pin per joint")
        dialog.shape_combo.setCurrentText("Curve with CV pins")
        values = dialog.values()
        self.assertEqual((values["placement"], values["curve_fit"]), ("curve", "cv"))
        dialog.shape_combo.setCurrentText("Curve through pins")
        values = dialog.values()
        self.assertEqual((values["placement"], values["curve_fit"]), ("curve", "through"))
        dialog.kind_combo.setCurrentText("limb")
        self.assertFalse(dialog.shape_combo.isEnabled())
        values = dialog.values()
        self.assertEqual((values["placement"], values["curve_fit"]), (None, None))

    def test_only_a_chain_picks_its_joint_count_and_a_limb_takes_joint_names(self):
        import bmaya.maya_ui.guidespanel
        dialog = bmaya.maya_ui.guidespanel.AddGuideDialog(None, [], [])
        dialog.name_edit.setText("leg")
        dialog.kind_combo.setCurrentText("limb")
        self.assertFalse(dialog.count_combo.isEnabled())
        self.assertEqual(dialog.count_combo.currentText(), "3")
        self.assertTrue(dialog.joint_names_edit.isEnabled())
        self.assertEqual(dialog.values(), {"kind": "limb", "placement": None, "curve_fit": None, "name": "leg", "side": "Center",
                                           "joint_count": None, "joint_names": ["upper", "lower", "end"], "parent": None})
        dialog.kind_combo.setCurrentText("point")
        self.assertFalse(dialog.joint_names_edit.isEnabled())
        self.assertEqual(dialog.count_combo.currentText(), "1")
        self.assertIsNone(dialog.values()["joint_names"])
        dialog.kind_combo.setCurrentText("chain")
        self.assertTrue(dialog.count_combo.isEnabled())

    def test_add_guide_asks_the_dialog_and_calls_the_model(self):
        from unittest import mock
        from PySide6 import QtWidgets
        import bmaya.maya_ui.guidespanel
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        values = {"kind": "chain", "placement": "curve", "curve_fit": "cv", "name": "tail", "side": "Left", "joint_count": 4,
                  "joint_names": None, "parent": None}
        with mock.patch.object(bmaya.maya_ui.guidespanel.AddGuideDialog, "exec", return_value=QtWidgets.QDialog.DialogCode.Accepted), \
                mock.patch.object(bmaya.maya_ui.guidespanel.AddGuideDialog, "values", return_value=values):
            tab.add_action.trigger()
        self.assertEqual(session.guides.calls, [("add_guide", "chain", "tail", "Left", 4, None, None, "curve", "cv")])
        with mock.patch.object(bmaya.maya_ui.guidespanel.AddGuideDialog, "exec", return_value=QtWidgets.QDialog.DialogCode.Rejected):
            tab.add_action.trigger()
        self.assertEqual(len(session.guides.calls), 1)

    # ---- the properties panel and the menus ----

    def _names(self, menu):
        return [action.text() for action in menu.actions() if action.text()]

    def test_the_tools_and_make_menus_and_the_presets_button_hold_what_the_buttons_did(self):
        tab = self.window().guides_tab
        self.assertEqual([action.text() for action in tab.menu_bar.actions()], ["Tools", "Make"])
        self.assertEqual(self._names(tab.tools_menu), ["Add Guide...", "Duplicate", "Rename...", "Delete", "Mirror On", "Mirror Off",
                                                       "Fit Lengths", "Create Guides from Skeleton"])
        self.assertEqual(self._names(tab.make_menu), ["Make Skeleton...", "Make Markers", "Remove joints no guide makes"])
        self.assertEqual(tab.presets_button.text(), "Presets")
        self.assertTrue(tab.remove_unguided_action.isCheckable())

    def test_there_is_no_presets_section_and_the_display_size_is_in_the_top_row_with_the_menus(self):
        tab = self.window().guides_tab
        self.assertFalse(hasattr(tab, "presets_section"))
        self.assertFalse(hasattr(tab, "presets_list"))
        self.assertTrue(tab.properties_section.is_expanded)
        self.assertIs(tab.size_spin.parentWidget(), tab.menu_bar.parentWidget())

    def test_create_guides_from_skeleton_is_in_the_tools_menu_and_off_without_a_skeleton(self):
        session = FakeSession(self.root)
        window = self.window(session)
        tab = window.guides_tab
        tab.from_skeleton_action.trigger()
        self.assertEqual(session.guides.calls, [("from_skeleton",)])
        self.assertIn("1 top guide(s)", window.status_label.text())
        session.guides.skeleton = False
        session.guides.changed.emit()
        self.assertFalse(tab.from_skeleton_action.isEnabled())

    def test_the_tools_act_on_the_scene_selection_whoever_made_it_and_the_tree_has_no_menu_of_its_own(self):
        from PySide6 import QtCore
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        self.assertEqual(tab.tree.contextMenuPolicy(), QtCore.Qt.ContextMenuPolicy.DefaultContextMenu)
        session.guides.selected = ["spine_00_M_GDE"]   # picked in the viewport or the outliner: the tree is not involved
        session.guides.changed.emit()
        tab.duplicate_action.trigger()
        tab.delete_action.trigger()
        self.assertEqual(session.guides.calls, [("duplicate",), ("delete",)])

    def test_the_properties_show_one_guides_settings_and_follow_the_selection(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        form = tab.properties_form
        values = form.values()
        self.assertEqual((values["name"], values["kind"], values["side"], values["jointCount"], values["placement"]),
                         ("hand_00_L_GDE", "chain", "Left", 2, "pins"))
        self.assertTrue(form.editors["name"].isEnabled(), "one guide can be renamed")
        self.assertFalse(form.editors["kind"].isEnabled())
        self.assertFalse(form.editors["side"].isEnabled())
        self.assertFalse(form.editors["fit"].isVisibleTo(form), "a pins chain has no curve fit")
        session.guides.selected = ["arm_00_L_GDE"]
        session.guides.changed.emit()
        self.assertFalse(form.editors["jointCount"].isVisibleTo(form), "a limb has a fixed joint count")
        self.assertEqual(form.values()["kind"], "limb")
        session.guides.selected = []
        session.guides.changed.emit()
        self.assertFalse(form.isVisibleTo(tab.properties_section))
        self.assertTrue(tab.properties_hint.isVisibleTo(tab.properties_section))

    def test_a_mixed_selection_says_mixed_and_only_one_guide_is_renamed(self):
        session = FakeSession(self.root)
        session.guides.selected = ["hand_00_L_GDE", "spine_00_M_GDE"]
        tab = self.window(session).guides_tab
        form = tab.properties_form
        self.assertEqual((form.values()["side"], form.values()["jointCount"], form.values()["placement"]), (None, None, "pins"))
        self.assertEqual(form.editors["side"].currentText(), "Mixed")
        self.assertFalse(form.editors["name"].isEnabled())

    def test_a_joint_count_edit_is_applied_to_every_selected_chain_without_a_preview(self):
        session = FakeSession(self.root)
        session.guides.selected = ["arm_00_L_GDE", "hand_00_L_GDE", "spine_00_M_GDE"]
        tab = self.window(session).guides_tab
        self.assertIn("2 chain(s) of the 3", tab.properties_note.text())
        edit = tab.properties_form.editors["jointCount"]
        edit.setText("6")
        edit.setModified(True)
        edit.editingFinished.emit()
        self.assertEqual(session.guides.calls, [("apply", (("setRigGuideJointCount", "hand_00_L_GDE", (("jointCount", 6),)),
                                                           ("setRigGuideJointCount", "spine_00_M_GDE", (("jointCount", 6),))))])

    def test_switching_chains_to_curve_applies_at_once_and_the_status_line_gives_the_error(self):
        session = FakeSession(self.root)
        session.guides.selected = ["hand_00_L_GDE", "spine_00_M_GDE"]
        window = self.window(session)
        combo = window.guides_tab.properties_form.editors["placement"]
        combo.setCurrentIndex(combo.findText("curve"))
        combo.activated.emit(combo.currentIndex())
        self.assertEqual(session.guides.calls, [("apply", (("setRigGuidePlacement", "hand_00_L_GDE", (("placement", "curve"),)),
                                                           ("setRigGuidePlacement", "spine_00_M_GDE", (("placement", "curve"),))))])
        text = window.status_label.text()
        self.assertIn("Changed 2 guide(s). Average joint error: !! hand_00_L_GDE 0.0075 (0.025%)", text)
        self.assertIn("spine_00_M_GDE", text)

    def test_a_curve_chain_shows_its_fit_and_shape_pins_and_an_edit_of_them_applies_at_once(self):
        session = FakeSession(self.root)
        guide = session.guides.guides[2]
        guide.update({"placement": "curve", "fit": "through", "shapeCount": 4})
        session.guides.selected = ["spine_00_M_GDE"]
        tab = self.window(session).guides_tab
        form = tab.properties_form
        self.assertEqual((form.values()["fit"], form.values()["shapeCount"]), ("through", 4))
        edit = form.editors["shapeCount"]
        edit.setText("5")
        edit.setModified(True)
        edit.editingFinished.emit()
        self.assertEqual(session.guides.calls, [("apply", (("setRigGuidePlacement", "spine_00_M_GDE", (("shapeCount", 5),)),))])

    def test_a_rename_in_the_properties_calls_the_rename_command(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        combo = tab.properties_form.editors["name"]
        combo.setEditText("fingerB_00_L_GDE")
        combo.lineEdit().editingFinished.emit()
        self.assertEqual(session.guides.calls, [("apply", (("renameRigGuide", "hand_00_L_GDE", (("name", "fingerB_00_L_GDE"),)),))])

    def test_a_refused_edit_goes_to_the_status_line_and_the_form_shows_the_scene_again(self):
        session = FakeSession(self.root)
        window = self.window(session)
        tab = window.guides_tab
        session.guides.error = "A chain needs at least 2 joints."
        edit = tab.properties_form.editors["jointCount"]
        edit.setText("1")
        edit.setModified(True)
        edit.editingFinished.emit()
        self.assertEqual(window.status_label.text(), "A chain needs at least 2 joints.")
        self.assertEqual(tab.properties_form.values()["jointCount"], 2)

    def test_a_middle_button_drag_on_the_joint_count_nudges_it_in_one_undo_chunk(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        edit = tab.properties_form.editors["jointCount"]
        edit.scrub_started.emit()
        edit.nudged.emit(1.0)
        edit.nudged.emit(0.1)       # the Ctrl fine step is not a count
        edit.scrub_finished.emit()
        self.assertEqual(session.guides.calls, [("scrub", True), ("apply", (("setRigGuideJointCount", "hand_00_L_GDE", (("jointCount", 3),)),)),
                                                ("scrub", False)])

    def test_a_drag_on_the_shape_pins_nudges_them_like_the_joint_count(self):
        session = FakeSession(self.root)
        session.guides.guides[2].update({"placement": "curve", "fit": "cv", "shapeCount": 4})
        session.guides.selected = ["spine_00_M_GDE"]
        tab = self.window(session).guides_tab
        edit = tab.properties_form.editors["shapeCount"]
        edit.scrub_started.emit()
        edit.nudged.emit(1.0)
        edit.scrub_finished.emit()
        self.assertEqual(session.guides.calls, [("scrub", True), ("apply", (("setRigGuidePlacement", "spine_00_M_GDE", (("shapeCount", 5),)),)),
                                                ("scrub", False)])

    def test_the_start_index_edits_for_one_chain_and_a_drag_stops_at_zero(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        box = tab.properties_form.editors["startIndex"]
        self.assertTrue(box.isEnabled() and tab.properties_form.values()["startIndex"] == 0)
        box.setText("3")
        box.setModified(True)
        box.editingFinished.emit()
        self.assertEqual(session.guides.calls, [("apply", (("setRigGuideStartIndex", "hand_00_L_GDE", (("startIndex", 3),)),))])
        session.guides.calls.clear()
        box.scrub_started.emit()
        box.nudged.emit(-1.0)
        box.scrub_finished.emit()
        self.assertEqual(session.guides.calls, [("scrub", True), ("scrub", False)], "0 minus 1 is not a start index")

    def test_the_start_index_is_off_for_several_chains(self):
        session = FakeSession(self.root)
        session.guides.guides[2]["startIndex"] = 0
        session.guides.selected = ["hand_00_L_GDE", "spine_00_M_GDE"]
        tab = self.window(session).guides_tab
        self.assertFalse(tab.properties_form.editors["startIndex"].isEnabled())

    def test_an_edit_that_causes_a_clash_says_so_on_the_status_line_and_in_the_panel_without_a_dialog(self):
        session = FakeSession(self.root)
        window = self.window(session)
        tab = window.guides_tab
        clash = "makes the joint arm_04_M_JNT that spine_00_M_GDE makes too"

        def apply_calls(calls):
            session.guides.calls.append(("apply",))
            session.guides.guides = [dict(g, warnings=list(g["warnings"])) for g in session.guides.guides]   # a read makes new dicts
            session.guides.guides[1]["warnings"].append(clash)
            session.guides.changed.emit()
            return [c.guide for c in calls]
        session.guides.apply_calls = apply_calls
        box = tab.properties_form.editors["jointCount"]
        box.setText("6")
        box.setModified(True)
        box.editingFinished.emit()
        self.assertEqual(window.status_label.text(), "Changed 1 guide(s). Warning: hand_00_L_GDE: " + clash)
        self.assertIn(clash, tab.properties_warnings.text())
        self.assertTrue(tab.properties_warnings.isVisibleTo(tab))

    def test_a_drag_on_a_mixed_field_changes_nothing_and_the_status_line_says_why(self):
        session = FakeSession(self.root)
        session.guides.selected = ["arm_00_L_GDE", "hand_00_L_GDE", "spine_00_M_GDE"]
        window = self.window(session)
        window.guides_tab.properties_form.field_nudged.emit("jointCount", 1.0)    # the chains disagree: Mixed
        self.assertEqual(session.guides.calls, [])
        self.assertIn("Joints is Mixed", window.status_label.text())

    def test_a_folded_section_is_as_tall_as_its_title_bar_and_the_tree_folds(self):
        from PySide6 import QtWidgets
        tab = self.window().guides_tab
        policy = QtWidgets.QSizePolicy.Policy
        self.assertNotEqual(tab.guides_section.sizePolicy().verticalPolicy(), policy.Fixed)
        tab.guides_section.set_expanded(False)
        self.assertEqual(tab.guides_section.sizePolicy().verticalPolicy(), policy.Fixed)
        self.assertFalse(tab.tree.isVisibleTo(tab))

    def test_the_name_box_is_wide_enough_for_the_longest_guide_name(self):
        session = FakeSession(self.root)
        session.guides.guides[0]["name"] = "aVeryLongGuideNameIndeed_00_L_GDE"
        tab = self.window(session).guides_tab
        box = tab.properties_form.editors["name"]
        self.assertGreaterEqual(box.minimumWidth(), box.fontMetrics().horizontalAdvance("aVeryLongGuideNameIndeed_00_L_GDE"))

    def test_the_tabs_menu_bar_has_a_theme_name(self):
        self.assertEqual(self.window().guides_tab.menu_bar.objectName(), "tabMenuBar")

    def test_the_display_size_box_shows_the_scenes_size_and_sets_it_when_edited(self):
        session = FakeSession(self.root)
        session.guides.display_size = 6.0
        tab = self.window(session).guides_tab
        tab.reload()
        self.assertEqual(tab.size_spin.value(), 6.0)
        tab.size_spin.setValue(9.0)
        tab.size_spin.editingFinished.emit()
        self.assertEqual(session.guides.calls[-1], ("display_size", 9.0))

    def test_the_display_size_arrows_apply_without_enter(self):
        session = FakeSession(self.root)
        session.guides.display_size = 6.0
        tab = self.window(session).guides_tab
        tab.reload()
        before = len(session.guides.calls)
        tab.size_spin.stepUp()   # what an arrow button does: valueChanged, and no editingFinished
        self.assertEqual(session.guides.calls[before:], [("display_size", 6.5)])

    def test_the_preview_says_when_nothing_would_change(self):
        import bmaya.maya_ui.guidespanel
        self.assertEqual(bmaya.maya_ui.guidespanel.describe_report({"created": [], "moved": [], "changed": [], "unguided": []}),
                         "Nothing would change.")

    def test_the_presets_popup_lists_the_presets_and_only_a_user_one_can_be_renamed_or_removed(self):
        tab = self.window().guides_tab
        popup = tab.presets_popup
        self.assertEqual([popup.list.item(i).text() for i in range(popup.list.count())], ["finger  (shipped)", "wing  (user)"])
        popup.list.item(0).setSelected(True)
        self.assertEqual([button.isEnabled() for button in (tab.load_preset_button, tab.rename_preset_button, tab.remove_preset_button)],
                         [True, False, False])
        popup.list.clearSelection()
        popup.list.item(1).setSelected(True)
        self.assertEqual([button.isEnabled() for button in (tab.load_preset_button, tab.rename_preset_button, tab.remove_preset_button)],
                         [True, True, True])
        popup.list.clearSelection()
        self.assertEqual([button.isEnabled() for button in (tab.load_preset_button, tab.rename_preset_button, tab.remove_preset_button)],
                         [False, False, False])

    def test_the_presets_button_opens_the_popup_under_itself_on_the_screen(self):
        window = self.window()
        window.show()
        tab = window.guides_tab
        tab.presets_button.click()
        popup = tab.presets_popup
        self.assertTrue(popup.isVisible())
        screen = tab.presets_button.screen().availableGeometry()
        self.assertTrue(screen.contains(popup.geometry()), "the popup stays on the screen")
        popup.close()

    def test_the_popup_follows_the_model_and_keeps_its_pick(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        tab.presets_popup.list.item(1).setSelected(True)
        session.guides.changed.emit()
        self.assertEqual(tab.presets_popup.picked().name, "wing")
        session.guides.presets = []
        session.guides.changed.emit()
        self.assertEqual((tab.presets_popup.list.count(), tab.presets_popup.picked()), (0, None))

    def test_renaming_and_removing_a_user_preset_from_the_popup(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        tab.presets_popup.list.item(1).setSelected(True)
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("wing2", True)):
            tab.rename_preset_button.click()
        tab.presets_popup.list.item(1).setSelected(True)
        with mock.patch.object(QtWidgets.QMessageBox, "question", return_value=QtWidgets.QMessageBox.StandardButton.Yes):
            tab.remove_preset_button.click()
        self.assertEqual(session.guides.calls, [("rename_preset", "wing", "wing2"), ("delete_preset", "wing")])

    def test_add_asks_for_a_name_and_is_off_without_a_selection_or_a_project(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        window = self.window(session)
        tab = window.guides_tab
        tab.presets_popup.update_buttons()
        self.assertTrue(tab.add_preset_button.isEnabled())
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("wing", True)):
            tab.add_preset_button.click()
        self.assertEqual(session.guides.calls, [("create_preset", "wing")])
        self.assertIn("wing.json", window.status_label.text())

        session.guides.selected = []
        tab.presets_popup.update_buttons()
        self.assertFalse(tab.add_preset_button.isEnabled())
        session.guides.selected = ["hand_00_L_GDE"]
        session.guides.root = None
        tab.presets_popup.update_buttons()
        self.assertFalse(tab.add_preset_button.isEnabled())

    def test_loading_a_preset_by_the_button_or_a_double_click_passes_the_parent_pin_or_none(self):
        from PySide6 import QtWidgets
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        popup = tab.presets_popup
        popup.list.item(0).setSelected(True)
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("arm_00_L_GDE.end", True)):
            tab.load_preset_button.click()
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("  ", True)):
            popup.list.itemDoubleClicked.emit(popup.list.item(0))
        self.assertEqual(session.guides.calls, [("load_preset", "finger", "arm_00_L_GDE.end"), ("load_preset", "finger", None)])

    def test_the_popup_closes_when_a_button_acts_and_on_escape(self):
        from PySide6 import QtCore, QtTest, QtWidgets
        window = self.window()
        window.show()
        tab = window.guides_tab
        tab.presets_button.click()
        popup = tab.presets_popup
        popup.list.item(0).setSelected(True)
        with mock.patch.object(QtWidgets.QInputDialog, "getText", return_value=("", False)):
            tab.load_preset_button.click()
        self.assertFalse(popup.isVisible())
        tab.presets_button.click()
        QtTest.QTest.keyClick(popup, QtCore.Qt.Key.Key_Escape)
        self.assertFalse(popup.isVisible())

    def test_picking_a_row_does_not_rebuild_the_tree_under_its_own_signal(self):
        session = FakeSession(self.root)
        tab = self.window(session).guides_tab
        row = tab.tree.topLevelItem(0)
        original_select = session.guides.select

        def select(names):
            original_select(names)
            session.guides.changed.emit()   # the real model reads the scene again and emits
        session.guides.select = select
        row.setSelected(True)
        self.assertIs(tab.tree.topLevelItem(0), row, "the same row objects: the tree was not cleared inside its signal")
        session.guides.changed.emit()
        self.assertIsNot(tab.tree.topLevelItem(0), row, "an outside change still rebuilds it")

    def test_a_guides_error_goes_to_the_status_line(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.guides.error = "Select the guides to duplicate."
        window.guides_tab.duplicate_action.trigger()
        self.assertEqual(window.status_label.text(), "Select the guides to duplicate.")

    # ---- the Naming tab ----

    def test_the_naming_tab_shows_the_models_root_side_and_start_number(self):
        window = self.window()
        self.assertEqual(window.naming_base_edit.text(), "finger")
        self.assertEqual([window.naming_side_combo.itemText(i) for i in range(3)], ["Left", "Right", "Center"])
        self.assertEqual(window.naming_side_combo.currentText(), "Left")
        self.assertEqual(window.naming_start_spin.value(), 4)
        self.assertIn("3 node(s)", window.naming_summary.text())

    def test_the_start_number_defaults_to_zero_and_the_side_is_a_combo(self):
        session = FakeSession(self.root)
        session.naming.base, session.naming.side, session.naming.start_index = "", "Center", 0
        window = self.window(session)
        self.assertEqual((window.naming_start_spin.value(), window.naming_side_combo.currentText()), (0, "Center"))

    def test_rename_sends_the_root_side_and_start_number(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.naming_base_edit.setText("toe")
        window.naming_side_combo.setCurrentIndex(window.naming_side_combo.findData("Right"))
        window.naming_start_spin.setValue(2)
        window.rename_button.click()
        self.assertEqual(session.naming.calls, [("rename", "toe", "Right", 2)])
        self.assertEqual(window.status_label.text(), "Renamed 3 node(s)")

    def test_mirror_names_calls_the_model(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.naming_mirror_button.click()
        self.assertEqual(session.naming.calls, [("mirror",)])

    def test_naming_buttons_are_off_with_no_selection(self):
        session = FakeSession(self.root)
        session.naming.nodes = []
        window = self.window(session)
        session.naming.changed.emit()
        self.assertFalse(window.rename_button.isEnabled())
        self.assertFalse(window.naming_mirror_button.isEnabled())

    def test_a_naming_error_goes_to_the_status_line(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.naming.error = "arm_00_R_JNT is taken."
        window.rename_button.click()
        self.assertEqual(window.status_label.text(), "arm_00_R_JNT is taken.")

    def test_only_the_showing_naming_tab_reads_the_scene(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        window.tabs.setCurrentWidget(window.naming_tab)
        window.hide()
        self.assertEqual(session.naming.active, [False, True, False])

    def test_only_the_showing_tab_reads_the_scene(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        window.tabs.setCurrentWidget(window.shapes_tab)
        window.tabs.setCurrentWidget(window.markup_tab)
        window.hide()
        self.assertEqual(session.shapes.active, [False, True, False, False])
        self.assertEqual(session.markup.active, [False, False, True, False])

    def test_the_shape_choices_come_from_the_model_and_the_fields_show_their_states(self):
        window = self.window()
        shape = window.appearance_form.editors["shapeType"]
        self.assertEqual([shape.itemText(i) for i in range(shape.count())], ["Box", "Sphere", "Circle"])
        self.assertEqual(shape.currentText(), "Sphere")
        self.assertNotIn("filled", window.appearance_form.editors)
        self.assertFalse(window.appearance_form.editors["xray"].isChecked())
        self.assertEqual(window.appearance_form.editors["wireframeAlpha"].text(), "")
        self.assertEqual(window.appearance_form.editors["wireframeAlpha"].placeholderText(), "Mixed")
        self.assertEqual(window.transform_form.editors["scale"].text(), "2")
        self.assertEqual(window.transform_form.editors["translateX"].text(), "")
        self.assertEqual(window.transform_form.editors["translateX"].placeholderText(), "Mixed")
        self.assertEqual(window.transform_form.editors["rotateZ"].text(), "90")
        self.assertEqual(window.shapes_summary.text(), "2 rig control(s)")

    def test_an_edit_goes_to_the_model_with_the_mode(self):
        session = FakeSession(self.root)
        window = self.window(session)
        edit = window.transform_form.editors["translateY"]
        edit.setText("1.5")
        edit.setModified(True)
        edit.editingFinished.emit()
        window.shape_mode_combo.setCurrentIndex(window.shape_mode_combo.findData("adjust"))
        scale = window.transform_form.editors["scale"]
        scale.setText("1.2")
        scale.setModified(True)
        scale.editingFinished.emit()
        alpha = window.appearance_form.editors["wireframeAlpha"]
        alpha.setText("0.25")
        alpha.setModified(True)
        alpha.editingFinished.emit()
        self.assertEqual(session.shapes.calls, [("set_field", "translateY", 1.5, "set"),
                                                ("set_field", "scale", 1.2, "adjust"),
                                                ("set_field", "wireframeAlpha", 0.25, "adjust")])

    def test_picking_a_shape_sends_its_name(self):
        session = FakeSession(self.root)
        window = self.window(session)
        shape = window.appearance_form.editors["shapeType"]
        shape.setCurrentIndex(shape.findText("Circle"))
        shape.activated.emit(shape.currentIndex())
        self.assertEqual(session.shapes.calls, [("set_field", "shapeType", "Circle", "set")])

    def test_showing_the_model_again_edits_nothing(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.shapes.changed.emit()
        session.changed.emit()
        self.assertEqual(session.shapes.calls, [])

    def test_the_forms_are_off_with_no_controls_selected(self):
        session = FakeSession(self.root)
        session.shapes.controls = []
        window = self.window(session)
        session.shapes.changed.emit()
        self.assertFalse(window.appearance_form.isEnabled())
        self.assertFalse(window.transform_form.isEnabled())

    def test_the_mirror_buttons_mirror_the_selected_controls_rigs_or_the_chosen_rig(self):
        session = FakeSession(self.root)
        session.files.rig_root = "hero:rigRootModule1"
        window = self.window(session)
        window.mirror_buttons["left_to_right"].click()
        window.mirror_buttons["right_to_left"].click()
        self.assertEqual(session.shapes.calls, [("mirror", True, "hero:rigRootModule1"),
                                                ("mirror", False, "hero:rigRootModule1")])

    def test_select_module_controls_is_on_the_shapes_tab(self):
        session = FakeSession(self.root)
        window = self.window(session)
        self.assertTrue(window.select_module_button.isEnabled())
        window.select_module_button.click()
        self.assertEqual(session.shapes.calls, [("select_module_controls",)])
        session.shapes.controls = []
        session.shapes.changed.emit()
        self.assertFalse(window.select_module_button.isEnabled())

    def test_every_tab_scrolls_and_a_narrow_window_keeps_the_fields_at_their_hints(self):
        from PySide6 import QtWidgets
        window = self.window()
        for tab in (window.markup_tab, window.shapes_tab, window.naming_tab):
            self.assertIsInstance(tab, QtWidgets.QScrollArea)
            self.assertTrue(tab.widgetResizable())
        window.resize(260, 500)
        window.show()
        _APP.processEvents()
        for combo in (window.skeleton_combo, window.rig_combo, window.look_combo):
            self.assertGreaterEqual(combo.width(), combo.minimumSizeHint().width())
        for editor in window.appearance_form.editors.values():
            self.assertGreaterEqual(editor.width(), editor.minimumSizeHint().width())
        window.close()

    def test_the_window_survives_being_docked_into_another_widget(self):
        # A dock reparents the window into a workspace control's container: the wrapping rows must not hold anything
        # Qt deletes while it does (a GUI Maya raised "already deleted" from a layout subclass that did).
        from PySide6 import QtCore, QtWidgets
        window = self.window()
        container = QtWidgets.QWidget()
        QtWidgets.QVBoxLayout(container).addWidget(window)
        container.resize(300, 600)
        container.show()
        _APP.processEvents()
        window.session.changed.emit()
        window.tabs.setCurrentWidget(window.shapes_tab)
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        _APP.processEvents()
        self.assertGreater(window.use_rig_button.width(), 0)
        window.setParent(None)   # the container would delete the window with it, and tearDown closes the window itself

    def test_save_and_load_shapes_use_the_files_model_and_say_why_when_blocked(self):
        session = FakeSession(self.root)
        session.files.rows.append(row("shapes", "Control shapes", "rig", "game", load_blocked="Not saved yet."))
        window = self.window(session)
        session.changed.emit()
        window.save_shapes_button.click()
        self.assertTrue(window.save_shapes_button.isEnabled())
        self.assertFalse(window.load_shapes_button.isEnabled())
        self.assertEqual(window.load_shapes_button.toolTip(), "Not saved yet.")
        self.assertEqual(session.files.calls, [("save", "shapes")])

    def test_save_shapes_is_off_with_no_shapes_row(self):
        window = self.window()
        self.assertFalse(window.save_shapes_button.isEnabled())
        self.assertEqual(window.save_shapes_button.toolTip(), "No asset.")

    def test_a_shape_error_goes_to_the_status_line(self):
        session = FakeSession(self.root)
        window = self.window(session)
        session.shapes.error = "A scale of 0 flattens the shape. Use a small number."
        alpha = window.appearance_form.editors["wireframeAlpha"]
        alpha.setText("0.25")
        alpha.setModified(True)
        alpha.editingFinished.emit()
        self.assertEqual(window.status_label.text(), "A scale of 0 flattens the shape. Use a small number.")

    # ---- the window's life ----

    def test_the_session_watches_the_selection_only_while_shown(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        window.hide()
        self.assertEqual(session.watching, [True, False])

    def test_showing_reads_the_files_again(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        self.assertIn(("refresh",), session.files.calls)

    def test_closing_the_window_closes_the_session(self):
        session = FakeSession(self.root)
        window = self.window(session)
        window.show()
        window.close()
        self.assertIn(("close",), session.calls)

    def test_a_destroyed_window_closes_the_session_even_without_a_close_event(self):
        from PySide6 import QtCore, QtWidgets
        import bmaya.maya_ui.asseteditor
        session = FakeSession(self.root)
        window = bmaya.maya_ui.asseteditor.AssetEditor(session)
        window.show()
        window.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        self.assertIn(("close",), session.calls)

    def test_maya_exiting_closes_and_deletes_both_editors_before_the_qt_teardown(self):
        # A window left for Maya's teardown is destroyed with Python holding it: shiboken crashed at exit on it (GUI Maya, 2026-12-11).
        import shiboken6
        import bmaya.core.posesolvers
        import bmaya.maya.eventsregistry
        import bmaya.maya_ui.asseteditor
        import bmaya.maya_ui.posesolvers
        from fake_posesolver_commands import FakeCommands
        saved = bmaya.maya.eventsregistry.EventsRegistry._instance
        bmaya.maya.eventsregistry.EventsRegistry._instance = None
        self.addCleanup(setattr, bmaya.maya.eventsregistry.EventsRegistry, "_instance", saved)
        registry = bmaya.maya.eventsregistry.EventsRegistry()
        self.addCleanup(registry.unregister_all)
        asset_session = FakeSession(self.root)
        asset_window = bmaya.maya_ui.asseteditor.AssetEditor(asset_session)
        commands = FakeCommands()
        commands.add_solver("hero:spineFix_00_M_CON")
        pose_session = bmaya.core.posesolvers.PoseSolverSession(commands)
        pose_window = bmaya.maya_ui.posesolvers.PoseSolversWindow(pose_session)
        for window in (asset_window, pose_window):
            window.show()
        pose_window.ghosts_button.click()
        self.assertEqual(len([key for key in registry.callbacks if key.startswith("bmaya_window_exit_")]), 2)
        registry._on_maya_shutdown()
        self.assertFalse(shiboken6.isValid(asset_window))
        self.assertFalse(shiboken6.isValid(pose_window))
        self.assertIn(("close",), asset_session.calls)
        self.assertEqual(commands.ghosts, [])
        self.assertEqual([key for key in registry.callbacks if key.startswith("bmaya_window_exit_")], [])

    def test_show_window_makes_a_real_session_and_cleans_it_up(self):
        plugin = os.environ.get("RIGMODULES_PLUGIN", "")
        if not os.path.isfile(plugin):
            self.skipTest("set RIGMODULES_PLUGIN to a RigModules.mll")
        import maya.cmds as cmds
        if not cmds.pluginInfo(plugin, query=True, loaded=True):
            cmds.loadPlugin(plugin)
        import bmaya.core.asset.context
        import bmaya.maya.activerig
        import bmaya.maya.asseteditor
        import bmaya.maya.eventsregistry
        import bmaya.maya_ui.asseteditor
        self.addCleanup(lambda: bmaya.maya.activerig.ActiveRigTracker.current() and
                        bmaya.maya.activerig.ActiveRigTracker.current().stop())
        window = bmaya.maya_ui.asseteditor.show_window()
        self.addCleanup(window.deleteLater)
        self.assertIsNotNone(bmaya.core.asset.context.AssetContext.current())
        window.close()
        self.assertIsNone(bmaya.core.asset.context.AssetContext.current())
        callbacks = bmaya.maya.eventsregistry.EventsRegistry().callbacks
        self.assertEqual([key for key in callbacks if key.startswith(bmaya.maya.asseteditor.CALLBACK_PREFIX)], [])


class MixedForm(unittest.TestCase):
    """MixedFieldForm with every kind of field, on its own."""

    SPECS = None

    def form(self):
        from bmaya.core.fieldset import FieldSpec
        import bmaya.maya_ui.assetwidgets
        specs = (FieldSpec("kind", "Kind", "choice", ("A", "B")), FieldSpec("name", "Name", "text", ("x", "y")),
                 FieldSpec("on", "On", "bool"), FieldSpec("size", "Size", "float"))
        form = bmaya.maya_ui.assetwidgets.MixedFieldForm(specs)
        self.addCleanup(form.deleteLater)
        edits = []
        form.field_edited.connect(lambda name, value: edits.append((name, value)))
        return form, edits

    def test_a_float_field_emits_the_number_typed_and_not_for_an_untouched_field(self):
        form, edits = self.form()
        form.editors["size"].editingFinished.emit()
        self.assertEqual(edits, [])
        form.editors["size"].setText("2.5")
        form.editors["size"].setModified(True)
        form.editors["size"].editingFinished.emit()
        self.assertEqual(edits, [("size", 2.5)])

    def test_a_float_field_shows_a_value_or_mixed(self):
        from bmaya.core.fieldset import FieldState
        form, edits = self.form()
        form.set_state("size", FieldState(0.5, False, 2))
        self.assertEqual(form.editors["size"].text(), "0.5")
        form.set_state("size", FieldState(None, True, 2))
        self.assertEqual((form.editors["size"].text(), form.editors["size"].placeholderText()), ("", "Mixed"))
        self.assertEqual(edits, [])

    def test_values_reads_what_is_shown_with_none_for_blank_and_mixed(self):
        from bmaya.core.fieldset import FieldState
        form, _edits = self.form()
        form.set_states({"kind": FieldState("B", False, 1), "name": FieldState(None, True, 2),
                         "on": FieldState(None, True, 2), "size": FieldState(3.0, False, 1)})
        self.assertEqual(form.values(), {"kind": "B", "name": None, "on": None, "size": 3.0})

    def test_a_state_never_set_is_blank(self):
        form, _edits = self.form()
        form.set_states({})
        self.assertEqual(form.values(), {"kind": None, "name": None, "on": False, "size": None})

    def test_clicking_a_mixed_box_makes_it_a_plain_value(self):
        from bmaya.core.fieldset import FieldState
        form, edits = self.form()
        form.set_state("on", FieldState(None, True, 2))
        form.editors["on"].click()
        self.assertEqual(edits, [("on", True)])
        form.editors["on"].click()
        self.assertEqual(edits[-1], ("on", False))

    def test_the_suggestions_of_a_text_field_can_be_replaced_without_losing_the_text(self):
        form, _edits = self.form()
        form.editors["name"].setEditText("typed")
        form.set_options("name", ["p", "q", "r"])
        combo = form.editors["name"]
        self.assertEqual(([combo.itemText(i) for i in range(combo.count())], combo.currentText()),
                         (["p", "q", "r"], "typed"))

    def test_the_text_field_does_not_emit_an_unchanged_value_or_a_blank_one(self):
        from bmaya.core.fieldset import FieldState
        form, edits = self.form()
        form.set_state("name", FieldState("x", False, 1))
        form.editors["name"].lineEdit().editingFinished.emit()
        form.editors["name"].setEditText("  ")
        form.editors["name"].lineEdit().editingFinished.emit()
        self.assertEqual(edits, [])


if __name__ == "__main__":
    unittest.main()
