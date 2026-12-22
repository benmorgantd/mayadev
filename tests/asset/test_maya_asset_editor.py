"""bmaya.maya.asseteditor and bmaya.maya.assetfiles in mayapy: the Asset Editor's session and its file rows, on real
rigs and a temporary projects root (RigModules D61).

Needs RIGMODULES_PLUGIN, the path of a RigModules.mll (copy it first if a Maya session has the build loaded), and the
rigmodules package on the path (RigModules.mod puts it there). Skipped without them.
Run with tests/asset/run.bat.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

try:
    import maya.standalone
except ImportError:
    maya = None

PLUGIN = os.environ.get("RIGMODULES_PLUGIN", "")
HERO = "shooter\\main\\characters\\hero"
VILLAIN = "shooter\\main\\characters\\villain"
TEMPLATE = {
    "rigVersion": 1,
    "rigTemplateName": "AssetEditorTest",
    "rigName": "game",
    "rigAuthor": "tests",
    "rigModules": [
        {"moduleType": "FkChain", "name": "spine_00_M_MOD", "shapeType": "Box",
         "moduleArgs": {"joints": [["Center", "spine1"], ["Center", "spine2"]]}},
    ],
}


def setUpModule():
    if maya is None:
        raise unittest.SkipTest("needs mayapy")
    if not os.path.isfile(PLUGIN):
        raise unittest.SkipTest("set RIGMODULES_PLUGIN to a RigModules.mll")
    maya.standalone.initialize(name="python")
    from maya import cmds
    if not cmds.pluginInfo(PLUGIN, query=True, loaded=True):
        cmds.loadPlugin(PLUGIN)
    try:
        import rigmodules.query  # noqa: F401
    except ImportError:
        raise unittest.SkipTest("put RigModules' python folder on the path (RigModules.mod)")


class EditorBase(unittest.TestCase):

    def setUp(self):
        from maya import cmds
        import bmaya.core.asset
        import bmaya.core.asset.context
        import bmaya.core.asset.handlers
        import bmaya.core.prompts
        import bmaya.maya.activerig
        import bmaya.maya.asseteditor
        import bmaya.maya.assethandlers
        import bmaya.maya.assettools
        import bmaya.maya.eventsregistry

        self.cmds = cmds
        self.asset_module = bmaya.core.asset
        self.context_module = bmaya.core.asset.context
        self.prompts = bmaya.core.prompts
        self.activerig = bmaya.maya.activerig
        self.editor = bmaya.maya.asseteditor
        self.tools = bmaya.maya.assettools
        self.registry = bmaya.maya.eventsregistry.EventsRegistry()
        temp = tempfile.mkdtemp(prefix="bmaya_asset_editor_")
        self.addCleanup(shutil.rmtree, temp, True)
        self.temp = temp
        self.root = os.path.join(temp, "projects")
        environ = {"RIGGING_PROJECT_DIR": self.root, "BMAYA_VERSIONS_DIR": os.path.join(temp, "local_versions")}
        patcher = mock.patch.dict(os.environ, environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        bmaya.core.asset.Project.create(os.path.join(self.root, "shooter", "main"))
        self.hero = bmaya.core.asset.Asset.create(HERO, "Character")
        self.template = os.path.join(temp, "template.json")
        with open(self.template, "w", encoding="utf-8") as handle:
            json.dump(TEMPLATE, handle)
        for file_type in ("skeleton", "guides", "markers", "model", "rig", "shapes", "template", "weights", "textures"):
            self.addCleanup(bmaya.core.asset.handlers.unregister, file_type)
        cmds.optionVar(remove=self.editor.LAST_ASSET_OPTION)
        cmds.file(new=True, force=True)
        self.addCleanup(self.cleanup_session)
        self.sessions = []

    def cleanup_session(self):
        for session in self.sessions:
            session.close()
        tracker = self.activerig.ActiveRigTracker.current()
        if tracker is not None:
            tracker.stop()
        self.cmds.optionVar(remove=self.editor.LAST_ASSET_OPTION)

    def session(self, asset_id=None):
        session = self.editor.AssetEditorSession(asset_id)
        self.sessions.append(session)
        return session

    def answers(self, *answers):
        return self.prompts.ScriptedPrompter(answers)

    def all_controls(self):
        """Every rig control in the scene. A control is a transform with controlMarkup, so ls(type=) cannot list them."""
        return [node for node in self.cmds.ls(type="transform", long=True)
                if self.cmds.attributeQuery("controlMarkup", node=node, exists=True)]

    def make_skeleton(self):
        cmds = self.cmds
        joints = []
        for i, usage in enumerate(("spine1", "spine2")):
            if joints:
                cmds.select(joints[-1], replace=True)
            else:
                cmds.select(clear=True)
            joint = cmds.joint(name=f"spine_{i:02d}_M_JNT", position=(0, i * 2, 0))
            cmds.rigJointMarkup(joint, usage=usage, side="Center", export=True, skin=True)
            joints.append(joint)
        cmds.select(clear=True)
        return joints

    def make_buildable_hero(self):
        """The hero with the rig game and its skeleton saved, in a new empty scene."""
        self.tools.new_rig(HERO, self.template)
        self.tools.save_skeleton(HERO, joints=self.make_skeleton())
        self.cmds.file(new=True, force=True)

    def callback_keys(self):
        return [key for key in self.registry.callbacks if key.startswith(self.editor.CALLBACK_PREFIX)]


class Context(EditorBase):

    def test_the_session_starts_the_context_on_the_given_asset(self):
        session = self.session(HERO)
        self.assertIs(self.context_module.AssetContext.current(), session.context)
        self.assertEqual(session.context.asset_id, HERO)

    def test_with_no_asset_it_takes_the_active_rigs(self):
        self.make_buildable_hero()
        rig_root = self.tools.build_rig(HERO, "game")
        self.assertEqual(self.session().context.asset_id, HERO, rig_root)

    def test_with_no_rig_it_prefills_the_asset_it_was_last_on(self):
        first = self.session(HERO)
        first.set_asset(HERO)
        first.close()
        self.assertEqual(self.session().context.asset_id, HERO)

    def test_with_neither_it_starts_empty(self):
        self.assertIsNone(self.session().context.asset_id)

    def test_new_open_and_save_do_not_change_the_asset(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        self.cmds.file(new=True, force=True)
        self.assertEqual(session.context.asset_id, HERO)
        self.tools.build_rig(HERO, "game")
        self.cmds.file(rename=os.path.join(self.temp, "scene.ma"))
        self.cmds.file(save=True, type="mayaAscii", force=True)
        self.assertEqual(session.context.asset_id, HERO)
        self.cmds.file(os.path.join(self.temp, "scene.ma"), open=True, force=True)
        self.assertEqual(session.context.asset_id, HERO)

    def test_a_new_scene_reads_the_scene_again(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.files.build_rig()
        self.assertIsNotNone(session.files.rig_root)
        calls = []
        session.changed.connect(lambda: calls.append(1))
        self.cmds.file(new=True, force=True)
        self.assertIsNone(session.files.rig_root)
        self.assertTrue(calls)

    def test_building_a_rig_reads_the_scene_again(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        self.assertIsNone(session.files.rig_root)
        calls = []
        session.changed.connect(lambda: calls.append(1))
        self.tools.build_rig(HERO, "game")   # not through the editor's own button
        self.assertIsNotNone(session.files.rig_root)
        self.assertTrue(calls)

    def test_saving_and_loading_a_file_outside_the_editor_reads_the_files_again(self):
        self.tools.new_rig(HERO, self.template)
        joints = self.make_skeleton()
        session = self.session(HERO)
        self.assertFalse(session.files.row("skeleton").exists)
        calls = []
        session.changed.connect(lambda: calls.append(1))
        self.tools.save_skeleton(HERO, joints=joints)   # not through the editor's own button
        self.assertTrue(session.files.row("skeleton").exists)
        self.assertTrue(calls)
        del calls[:]
        self.cmds.file(new=True, force=True)
        del calls[:]
        self.tools.load_skeleton(HERO)
        self.assertTrue(calls)

    def test_another_assets_active_rig_is_shown_but_not_followed(self):
        self.make_buildable_hero()
        self.asset_module.Asset.create(VILLAIN, "Character")
        session = self.session(VILLAIN)
        self.assertEqual(session.rig_mismatch(), "")
        self.tools.build_rig(HERO, "game")
        self.assertEqual(session.context.asset_id, VILLAIN)
        self.assertIn(HERO, session.rig_mismatch())

    def test_use_active_rig_switches_to_its_asset_and_rig(self):
        self.make_buildable_hero()
        self.tools.build_rig(HERO, "game")
        session = self.session(HERO)
        session.set_asset(None)
        session.use_active_rig()
        self.assertEqual((session.context.asset_id, session.context.rig), (HERO, "game"))
        self.assertEqual(session.rig_mismatch(), "")

    def test_use_active_rig_with_no_rig_raises(self):
        with self.assertRaisesRegex(RuntimeError, "no RigModules rig"):
            self.session(HERO).use_active_rig()

    def test_the_active_rig_changing_tells_the_view(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        calls = []
        session.changed.connect(lambda: calls.append(1))
        self.tools.build_rig(HERO, "game")
        self.activerig.ActiveRigTracker().refresh()
        self.assertTrue(calls)

    def test_set_asset_remembers_it_for_the_next_editor(self):
        session = self.session()
        session.set_asset(HERO)
        self.assertEqual(self.editor.read_last_asset(), HERO)

    def test_an_invalid_id_raises_and_is_not_remembered(self):
        session = self.session()
        with self.assertRaises(self.asset_module.AssetIdError):
            session.set_asset("Not An Id")
        self.assertIsNone(self.editor.read_last_asset())

    def test_the_asset_list_is_the_projects_assets(self):
        self.assertEqual(self.session().asset_ids, [HERO])


class Closing(EditorBase):

    def test_close_removes_every_callback_and_clears_the_context(self):
        session = self.session(HERO)
        session.watch_selection(True)
        self.assertEqual(len(self.callback_keys()), 6)
        session.close()
        self.assertEqual(self.callback_keys(), [])
        self.assertIsNone(self.context_module.AssetContext.current())
        self.assertIsNone(session.context.asset_id)

    def test_close_stops_following_the_tracker_and_the_scene(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.close()
        calls = []
        session.changed.connect(lambda: calls.append(1))
        self.tools.build_rig(HERO, "game")
        self.activerig.ActiveRigTracker().refresh()
        self.cmds.file(new=True, force=True)
        self.assertEqual(calls, [])

    def test_close_twice_is_safe(self):
        session = self.session(HERO)
        session.close()
        session.close()
        self.assertTrue(session.closed)

    def test_maya_exiting_closes_the_session(self):
        session = self.session(HERO)
        session._on_maya_exiting()
        self.assertTrue(session.closed)
        self.assertEqual(self.callback_keys(), [])

    def test_a_new_session_after_a_close_has_a_fresh_context(self):
        self.session(HERO).close()
        self.assertIsNone(self.context_module.AssetContext.current())
        self.assertEqual(self.session(HERO).context.asset_id, HERO)

    def test_two_sessions_keep_their_own_callbacks(self):
        first, second = self.session(HERO), self.session(HERO)
        self.assertEqual(len(self.callback_keys()), 10)
        first.close()
        self.assertEqual(len(self.callback_keys()), 5)
        self.assertIs(self.context_module.AssetContext.current(), second.context)

    def test_the_selection_callback_exists_only_while_watching(self):
        session = self.session(HERO)
        self.assertEqual(len(self.callback_keys()), 5)
        session.watch_selection(True)
        session.watch_selection(True)
        self.assertEqual(len(self.callback_keys()), 6)
        selections = []
        session.selection_changed.connect(lambda: selections.append(1))
        self.cmds.polyCube()
        self.assertTrue(selections)
        session.watch_selection(False)
        self.assertEqual(len(self.callback_keys()), 5)

    def test_watching_a_closed_session_registers_nothing(self):
        session = self.session(HERO)
        session.close()
        session.watch_selection(True)
        self.assertEqual(self.callback_keys(), [])


class FileRows(EditorBase):

    def test_the_rows_of_an_asset_with_a_rig_and_no_skeleton_file(self):
        self.tools.new_rig(HERO, self.template)
        files = self.session(HERO).files
        self.assertEqual([row.key for row in files.rows],
                         ["skeleton", "guides", "markers", "model", "weights", "textures", "rig", "shapes", "template", "poses"])
        skeleton = files.row("skeleton")
        self.assertEqual((skeleton.owner, skeleton.exists, skeleton.versions), ("default", False, 0))
        self.assertTrue(files.row("template").exists)
        self.assertEqual((files.row("template").saves, files.row("template").loads), (True, True))

    def test_a_missing_asset_has_a_message_and_no_rows(self):
        files = self.session("shooter\\main\\characters\\ghost").files
        self.assertEqual(files.rows, [])
        self.assertIn("no asset.json", files.message)

    def test_no_asset_has_a_message(self):
        files = self.session().files
        self.assertEqual((files.rows, files.message), ([], "Pick an asset."))

    def test_blocked_reasons_without_joints_a_look_or_a_rig_in_the_scene(self):
        self.tools.new_rig(HERO, self.template)
        files = self.session(HERO).files
        self.assertEqual(files.row("skeleton").save_blocked, "There are no joints in the scene.")
        self.assertIn("no look", files.row("model").save_blocked)
        self.assertIn("no look", files.row("weights").save_blocked)
        self.assertIn("not in the scene", files.row("rig").save_blocked)
        self.assertIn("not in the scene", files.row("shapes").save_blocked)
        self.assertIn("not saved yet", files.row("skeleton").load_blocked)

    def test_an_asset_with_no_rig_says_to_add_one(self):
        files = self.session(HERO).files
        self.assertIn("no rig", files.row("rig").save_blocked)

    def test_a_blocked_save_raises_its_reason(self):
        files = self.session(HERO).files
        with self.assertRaisesRegex(RuntimeError, "no joints"):
            files.save("skeleton", self.answers())

    def test_the_textures_row_makes_and_opens_the_folder_and_counts_the_images(self):
        self.tools.new_look(HERO)
        files = self.session(HERO).files
        opened = []
        files.opener = opened.append
        row = files.row("textures")
        self.assertEqual((row.opens_folder, row.saves, row.loads, row.exists, row.file_count), (True, True, True, False, None))
        self.assertEqual((row.open_blocked, row.note, row.versions), ("", "not mapped to meshes yet", 0))
        self.assertTrue(row.path.endswith(os.path.join("textures", "textures.json")))
        path = files.open_folder("textures")
        self.assertEqual(opened, [path])
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(files.row("textures").file_count, 0)
        for name in ("skin_albedo.PNG", "skin_normal.tga", "notes.txt"):
            with open(os.path.join(path, name), "wb"):
                pass
        os.makedirs(os.path.join(path, "old.png"))   # a folder with an image's name is not an image
        files.refresh()
        self.assertEqual(files.row("textures").file_count, 2)
        self.assertEqual(files.open_folder("textures"), path)   # an existing folder is kept as it is
        self.assertEqual(files.row("textures").file_count, 2)

    def test_the_textures_row_is_the_sidecar_and_says_how_many_meshes_it_maps(self):
        import bmaya.core.asset.textures
        self.tools.new_look(HERO)
        files = self.session(HERO).files
        folder = self.hero.path("textures", "default")
        os.makedirs(folder)
        texture_map = bmaya.core.asset.textures.TextureMap(
            {"mat": bmaya.core.asset.textures.Material(
                images={"albedo": bmaya.core.asset.textures.Image("a.png")},
                slots={"baseColor": bmaya.core.asset.textures.Slot("albedo")})},
            {"id1": bmaya.core.asset.textures.MeshEntry("box_geo", "mat")})
        bmaya.core.asset.textures.write(bmaya.core.asset.textures.get_path(folder), texture_map)
        files.refresh()
        row = files.row("textures")
        self.assertEqual((row.exists, row.note), (True, "1 meshes mapped"))
        self.assertIsNotNone(row.modified)

    def test_textures_save_and_load_need_a_rig_in_the_scene(self):
        self.tools.new_look(HERO)
        row = self.session(HERO).files.row("textures")
        self.assertIn("no rig", row.save_blocked)
        self.assertIn("no rig", row.load_blocked)

    def test_the_textures_row_imports_textures_through_its_form_and_shades_the_rig(self):
        cmds = self.cmds
        self.make_buildable_hero()
        self.tools.new_look(HERO)
        files = self.session(HERO).files
        files.build_rig()
        cmds.setRigMeshId(cmds.polyCube(name="hero_game:box_geo", constructionHistory=False)[0])
        cmds.select("hero_game:box_geo", replace=True)
        self.assertTrue(files.row("textures").imports_images)
        scans = os.path.join(self.temp, "scans")
        os.makedirs(scans)
        source = os.path.join(scans, "skin.png")
        with open(source, "wb"):
            pass
        form = self.tools.TextureFiles(material="body", albedo=source)
        folder = files.import_textures("textures", self.answers(form))
        self.assertEqual(folder, self.hero.path("textures", "default"))
        row = files.row("textures")
        self.assertEqual((row.exists, row.file_count, row.note), (True, 1, "1 meshes mapped"))
        self.assertEqual(os.listdir(folder).count("hero_default_body_albedo.png"), 1)

    def test_cancelling_import_textures_returns_none(self):
        self.make_buildable_hero()
        self.tools.new_look(HERO)
        files = self.session(HERO).files
        files.build_rig()
        mesh = self.cmds.polyCube(name="hero_game:box_geo", constructionHistory=False)[0]
        self.cmds.setRigMeshId(mesh)
        self.cmds.select(mesh, replace=True)
        self.assertIsNone(files.import_textures("textures", self.answers(None)))
        self.cmds.select(clear=True)
        with self.assertRaisesRegex(RuntimeError, "Select the meshes"):
            files.import_textures("textures", self.answers())

    def test_import_textures_without_a_rig_says_why_and_other_rows_take_none(self):
        self.tools.new_look(HERO)
        files = self.session(HERO).files
        with self.assertRaisesRegex(RuntimeError, "no rig"):
            files.import_textures("textures", self.answers())
        with self.assertRaisesRegex(RuntimeError, "takes no textures"):
            files.import_textures("template", self.answers())

    def test_the_textures_row_is_blocked_without_a_look(self):
        files = self.session(HERO).files
        self.assertIn("no look", files.row("textures").open_blocked)
        with self.assertRaisesRegex(RuntimeError, "no look"):
            files.open_folder("textures")

    def test_only_a_folder_row_opens(self):
        files = self.session(HERO).files
        with self.assertRaisesRegex(RuntimeError, "no folder to open"):
            files.open_folder("template")

    def test_the_textures_handler_saves_a_folder_and_loads_its_images(self):
        self.tools.new_look(HERO)
        import bmaya.maya.assethandlers
        bmaya.maya.assethandlers.register()
        self.addCleanup(self.asset_module.handlers.unregister, "textures")
        hero = self.asset_module.Asset(HERO)
        look = self.session(HERO).context.look
        path = self.asset_module.handlers.save(hero, "textures", look)
        self.assertTrue(os.path.isdir(path))
        with open(os.path.join(path, "a.png"), "wb"):
            pass
        self.assertEqual(self.asset_module.handlers.load(hero, "textures", look), [os.path.join(path, "a.png")])

    def template_files(self):
        """The files model on a hero with one rig, whose opener records the paths it was asked to open."""
        self.tools.new_rig(HERO, self.template)
        files = self.session(HERO).files
        files.opened = []
        files.opener = files.opened.append
        return files

    def edit_template(self, files, **changes):
        path = files.row("template").path
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data.update(changes)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_loading_a_template_opens_it_in_the_template_editor_and_keeps_its_state_as_a_version(self):
        files = self.template_files()
        path = files.row("template").path
        in_editor = []
        files.template_opener = in_editor.append   # the window sets it to the Rig Template Editor
        files.load("template")
        self.assertEqual(in_editor, [path])
        self.assertEqual(files.opened, [], "the OS application is not asked")
        files.template_opener = files.opened.append
        self.assertEqual(files.row("template").versions, 1)
        files.load("template")
        self.assertEqual(files.row("template").versions, 1, "looking again at an unchanged file adds no copy")

    def test_the_tile_sections_have_a_tile_for_each_owner_of_each_file_type_and_the_chosen_one_carries_its_row(self):
        files = self.template_files()
        sections = {section.key: section for section in files.tile_sections()}
        self.assertEqual(list(sections), [row.key for row in files.rows], "one section per row, in the rows' order")
        template = sections["template"]
        self.assertEqual([tile.owner for tile in template.tiles], files.context.rigs())
        chosen = [tile for tile in template.tiles if tile.current]
        self.assertEqual(len(chosen), 1)
        self.assertIs(chosen[0].row, files.row("template"))
        self.assertTrue(all(tile.row is None for tile in template.tiles if not tile.current))
        self.assertEqual([tile.owner for tile in sections["poses"].tiles], [None], "a type with no owner has one tile")
        self.assertTrue(sections["poses"].tiles[0].current)

    def test_reveal_hands_the_rows_file_path_to_the_revealer_for_a_row_with_a_file_and_one_without(self):
        files = self.template_files()
        shown = []
        files.revealer = shown.append
        path = files.row("template").path
        self.assertEqual(files.reveal("template"), path)
        missing = files.row("shapes").path   # a rig with no shape file yet: its path is where it will go
        files.reveal("shapes")
        self.assertEqual(shown, [path, missing])

    def test_saving_an_edited_template_keeps_a_version_and_restoring_it_brings_the_old_one_back(self):
        files = self.template_files()
        files.load("template")   # the state before the hand edit: version 1
        self.edit_template(files, marker="edited")
        prompter = self.answers()
        path = files.save("template", prompter)
        self.assertEqual(path, files.row("template").path)
        self.assertEqual(prompter.asked, [], "a template Save asks nothing")
        self.assertEqual(files.row("template").versions, 2)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["marker"], "edited")
        files.restore("template", self.answers(self.asset_module_restore_choice(1)))
        with open(path, encoding="utf-8") as handle:
            self.assertNotIn("marker", json.load(handle))

    def test_saving_a_template_sets_its_rig_name(self):
        files = self.template_files()
        self.edit_template(files, rigName="somethingElse")
        path = files.save("template", self.answers())
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["rigName"], files.context.rig)

    def test_saving_a_template_that_is_not_json_changes_nothing_and_makes_no_version(self):
        files = self.template_files()
        path = files.row("template").path
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{ not json")
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            files.save("template", self.answers())
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{ not json")
        self.assertEqual(files.row("template").versions, 0)

    def test_a_template_row_is_blocked_without_a_rig(self):
        files = self.session(HERO).files
        self.assertIn("no rig", files.row("template").save_blocked)
        self.assertIn("no rig", files.row("template").load_blocked)
        with self.assertRaisesRegex(RuntimeError, "no rig"):
            files.load("template")

    def asset_module_restore_choice(self, version):
        import bmaya.maya.assetfiles
        return bmaya.maya.assetfiles.RestoreChoice(version=version)


class SkeletonFiles(EditorBase):

    def test_save_writes_the_skeleton_and_the_row_follows(self):
        self.tools.new_rig(HERO, self.template)
        self.make_skeleton()
        session = self.session(HERO)
        calls = []
        session.changed.connect(lambda: calls.append(1))
        path = session.files.save("skeleton", self.answers())
        self.assertEqual(path, self.hero.path("skeleton", "default"))
        self.assertTrue(os.path.isfile(path))
        row = session.files.row("skeleton")
        self.assertEqual((row.exists, row.versions, row.save_blocked), (True, 0, ""))
        self.assertEqual(session.context.skeleton, "default", "the first skeleton becomes the chosen one")

    def test_replacing_asks_first_and_keeps_a_version(self):
        self.tools.new_rig(HERO, self.template)
        self.make_skeleton()
        files = self.session(HERO).files
        files.save("skeleton", self.answers())
        prompter = self.answers(True)
        files.save("skeleton", prompter)
        self.assertEqual([(q.kind, q.title, q.options) for q in prompter.asked],
                         [("confirm", "Save Skeleton", ("Replace",))])
        self.assertEqual(files.row("skeleton").versions, 1)

    def test_declining_the_replace_changes_nothing(self):
        self.tools.new_rig(HERO, self.template)
        self.make_skeleton()
        files = self.session(HERO).files
        files.save("skeleton", self.answers())
        before = os.path.getmtime(self.hero.path("skeleton", "default"))
        self.assertIsNone(files.save("skeleton", self.answers(False)))
        self.assertEqual((os.path.getmtime(self.hero.path("skeleton", "default")), files.row("skeleton").versions),
                         (before, 0))

    def test_the_whole_scene_is_saved_whatever_is_selected(self):
        self.tools.new_rig(HERO, self.template)
        joints = self.make_skeleton()
        self.cmds.select(joints[0], replace=True)
        files = self.session(HERO).files
        files.save("skeleton", self.answers())
        self.cmds.file(new=True, force=True)
        files.load("skeleton")
        self.assertEqual(sorted(self.cmds.ls(type="joint")), ["spine_00_M_JNT", "spine_01_M_JNT"],
                         "a selected joint does not shrink the skeleton")

    def test_the_whole_model_is_saved_whatever_is_selected(self):
        cmds = self.cmds
        self.tools.new_look(HERO)
        cmds.polyCube(name="box_geo", constructionHistory=False)
        crate = cmds.polyCube(name="crate_geo", constructionHistory=False)[0]
        cmds.select(crate, replace=True)
        self.session(HERO).files.save("model", self.answers())
        cmds.file(new=True, force=True)
        cmds.file(self.hero.path("model", "default"), i=True, type="mayaAscii", namespace="look")
        self.assertEqual(sorted(cmds.ls("look:*", type="transform")), ["look:box_geo", "look:crate_geo"],
                         "a selected mesh does not shrink the model")

    def test_restore_puts_a_version_back_and_keeps_the_replaced_file(self):
        import bmaya.maya.assetfiles
        cmds = self.cmds
        self.tools.new_look(HERO)
        cmds.polyCube(name="box_geo", constructionHistory=False)
        files = self.session(HERO).files
        files.save("model", self.answers())                   # only box_geo
        cmds.polyCube(name="crate_geo", constructionHistory=False)
        files.save("model", self.answers(True))               # box_geo and crate_geo; version 1 is box_geo alone
        prompter = self.answers(bmaya.maya.assetfiles.RestoreChoice(version=1))
        path = files.restore("model", prompter)
        self.assertEqual([(q.kind, q.title, q.default) for q in prompter.asked],
                         [("ask_form", "Restore Model (versions 1 to 1)", bmaya.maya.assetfiles.RestoreChoice(1))])
        self.assertEqual(files.row("model").versions, 2, "the replaced model is kept, so the restore can be undone")
        self.assertEqual(sorted(cmds.ls("*_geo", type="transform")), ["box_geo", "crate_geo"], "the scene is not touched")
        cmds.file(new=True, force=True)
        cmds.file(path, i=True, type="mayaAscii", namespace="look")
        self.assertEqual(cmds.ls("look:*", type="transform"), ["look:box_geo"])

    def test_restore_cancelled_or_without_versions_changes_nothing(self):
        cmds = self.cmds
        self.tools.new_look(HERO)
        cmds.polyCube(name="box_geo", constructionHistory=False)
        files = self.session(HERO).files
        files.save("model", self.answers())
        with self.assertRaisesRegex(RuntimeError, "no local versions"):
            files.restore("model", self.answers())
        files.save("model", self.answers(True))
        before = os.path.getmtime(self.hero.path("model", "default"))
        self.assertIsNone(files.restore("model", self.answers(None)))
        self.assertEqual((os.path.getmtime(self.hero.path("model", "default")), files.row("model").versions),
                         (before, 1))

    def test_load_creates_the_joints_and_selects_them(self):
        self.tools.new_rig(HERO, self.template)
        self.make_skeleton()
        files = self.session(HERO).files
        files.save("skeleton", self.answers())
        self.cmds.file(new=True, force=True)
        files.load("skeleton")
        self.assertEqual(len(self.cmds.ls(type="joint")), 2)
        self.assertEqual(len(self.cmds.ls(selection=True)), 2)

    def test_joints_driven_by_a_rig_are_refused_with_the_assettools_message(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.files.build_rig()
        with self.assertRaisesRegex(RuntimeError, "driven by a rig"):
            session.files.save("skeleton", self.answers(True))


class GuideFiles(EditorBase):
    """The Guides row (RigModules D93): one file per skeleton, skeletons/<skeleton>/guides.json, saved from the scene's guides."""

    def make_guides(self):
        self.cmds.createRigGuide(kind="chain", name="tail", side="Left", jointCount=3)
        self.cmds.createRigGuide(kind="chain", name="horn", side="Left", jointCount=2)

    def test_save_writes_the_guides_beside_the_skeleton_and_load_makes_them_again(self):
        files = self.session(HERO).files
        row = files.row("guides")
        self.assertEqual((row.owner_kind, row.exists), ("skeleton", False))
        self.assertEqual(row.save_blocked, "There are no guides in the scene.")
        self.assertEqual(row.load_blocked, "The guides are not saved yet.")

        self.make_guides()
        files.refresh()
        path = files.save("guides", self.answers())
        self.assertEqual(os.path.relpath(path, self.hero.folder), os.path.join("skeletons", "default", "guides.json"))
        self.assertTrue(files.row("guides").exists)

        self.cmds.file(new=True, force=True)
        files.refresh()
        files.load("guides")
        self.assertEqual(sorted(self.tools.guide_names()), ["horn_00_L_GDE", "tail_00_L_GDE"])

    def test_the_row_tools_are_off_without_guides_and_select_guides_selects_them(self):
        files = self.session(HERO).files
        tools = {tool.name: tool for tool in files.row("guides").tools}
        self.assertEqual(list(tools), ["make_skeleton_from_guides", "make_markers_from_guides", "select_guides",
                                       "make_guides_from_skeleton"])
        self.assertEqual(tools["select_guides"].blocked, "There are no guides in the scene.")
        self.assertIn("no joints", tools["make_guides_from_skeleton"].blocked)
        self.make_guides()
        files.refresh()
        files.run_tool("guides", "select_guides")
        self.assertEqual(sorted(node.split("|")[-1] for node in self.cmds.ls(selection=True)), ["horn_00_L_GDE", "tail_00_L_GDE"])
        with self.assertRaisesRegex(RuntimeError, "no tool 'nothing'"):
            files.run_tool("guides", "nothing")

    def test_make_skeleton_from_guides_reports_before_it_changes_anything(self):
        self.make_guides()
        report = self.tools.guides_report()
        self.assertEqual(sorted(report), ["changed", "created", "moved", "unguided"])
        self.assertTrue(report["created"])
        self.assertEqual(self.cmds.ls(type="joint"), [], "the preview makes nothing")
        joints = self.tools.make_skeleton_from_guides()
        self.assertTrue(joints)
        self.assertEqual(len(self.cmds.ls(type="joint")), len(joints))

    def test_the_row_tool_makes_guides_from_the_skeleton_in_the_scene(self):
        files = self.session(HERO).files
        # A skeleton has one root, so unlike make_guides the horn hangs from the tail.
        self.cmds.createRigGuide(kind="chain", name="tail", side="Left", jointCount=3)
        self.cmds.createRigGuide(kind="chain", name="horn", side="Left", jointCount=2, parent="tail_00_L_GDE.end")
        self.tools.make_skeleton_from_guides()
        self.cmds.delete(self.cmds.ls("guides_*", assemblies=True))
        self.assertEqual(self.tools.guide_names(), [])
        files.refresh()
        files.run_tool("guides", "make_guides_from_skeleton")
        self.assertEqual(sorted(self.tools.guide_names()), ["horn_00_L_GDE", "tail_00_L_GDE"])
        self.assertEqual(self.tools.guides_report(), {"created": [], "moved": [], "changed": [], "unguided": []})


class GuidePresets(EditorBase):
    """The Guides tab's model and the presets it makes: a user preset is one file in the project, saved from the selection."""

    def make_guides(self):
        self.cmds.createRigGuide(kind="chain", name="tail", side="Left", jointCount=3)
        self.cmds.createRigGuide(kind="chain", name="horn", side="Left", jointCount=2)

    def test_the_model_reads_the_guides_and_the_ones_the_selection_touches(self):
        guides = self.session(HERO).guides
        guides.refresh()
        self.assertIn("no guides", guides.summary)
        self.make_guides()
        self.cmds.select("tail_00_L_GDE_pin2", replace=True)
        guides.refresh()
        self.assertEqual([guide["name"] for guide in guides.guides], ["horn_00_L_GDE", "tail_00_L_GDE"])
        self.assertEqual(guides.selected, ["tail_00_L_GDE"])
        self.assertIn("2 guide(s), 1 selected", guides.summary)

    def test_create_preset_writes_the_selected_guides_into_the_projects_folder_and_nowhere_else(self):
        self.make_guides()
        guides = self.session(HERO).guides
        self.cmds.select("horn_00_L_GDE", replace=True)
        path = guides.create_preset("horn")
        self.assertEqual(path, os.path.join(self.hero.project.root, "presets", "rigging", "guides", "horn.json"))
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual([guide["name"] for guide in saved["guides"]], ["horn_00_L_GDE"])
        self.assertEqual([(preset.name, preset.source) for preset in guides.presets], [("horn", "user")])

        with self.assertRaisesRegex(RuntimeError, "already a user preset"):
            guides.create_preset("horn")

    def test_create_preset_needs_selected_guides_and_a_good_name(self):
        self.make_guides()
        guides = self.session(HERO).guides
        self.cmds.select(clear=True)
        with self.assertRaisesRegex(RuntimeError, "Select the guides"):
            guides.create_preset("horn")
        self.cmds.select("horn_00_L_GDE", replace=True)
        with self.assertRaisesRegex(RuntimeError, "not a preset name"):
            guides.create_preset("../horn")

    def test_loading_a_preset_makes_its_guides_and_selects_them(self):
        self.make_guides()
        guides = self.session(HERO).guides
        self.cmds.select("horn_00_L_GDE", replace=True)
        guides.create_preset("horn")
        self.cmds.file(new=True, force=True)
        guides.refresh()
        preset = guides.presets[0]
        self.assertEqual(guides.load_preset(preset), ["horn_00_L_GDE"])
        self.assertEqual([guide["name"] for guide in guides.guides], ["horn_00_L_GDE"])
        self.assertEqual([node.split("|")[-1] for node in self.cmds.ls(selection=True)], ["horn_00_L_GDE"])

    def test_a_user_preset_renames_and_deletes_and_a_shipped_one_does_not(self):
        self.make_guides()
        guides = self.session(HERO).guides
        self.cmds.select("horn_00_L_GDE", replace=True)
        guides.create_preset("horn")
        renamed = guides.rename_preset(guides.presets[0], "antler")
        self.assertEqual([preset.name for preset in guides.presets], ["antler"])
        guides.delete_preset(renamed)
        self.assertEqual(guides.presets, [])
        shipped = os.path.join(self.temp_folder(), "shipped")
        os.makedirs(shipped)
        with open(os.path.join(shipped, "finger.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        with mock.patch.dict(os.environ, {"RIGMODULES_GUIDES": shipped}):
            guides.refresh()
            self.assertEqual([(preset.name, preset.source) for preset in guides.presets], [("finger", "shipped")])
            with self.assertRaisesRegex(RuntimeError, "shipped with RigModules"):
                guides.delete_preset(guides.presets[0])

    def temp_folder(self):
        folder = tempfile.mkdtemp(prefix="bmaya_guides_shipped_")
        self.addCleanup(shutil.rmtree, folder, True)
        return folder


class MarkerFiles(EditorBase):
    """The Markers row (RigModules D73): one file per asset, markers/markers.json, saved from the marker locators."""

    def test_save_writes_the_markers_and_load_makes_them_again(self):
        import rigmodules.markers
        self.tools.new_rig(HERO, self.template)
        joints = self.make_skeleton()
        files = self.session(HERO).files
        row = files.row("markers")
        self.assertEqual((row.owner_kind, row.exists), (None, False))
        self.assertIn("no marker locators", row.save_blocked)
        self.assertEqual(row.load_blocked, "The markers are not saved yet.")

        rigmodules.markers.add_markers(joints[1], ["heel", "ball"], "Center")
        files.refresh()
        path = files.save("markers", self.answers())
        self.assertEqual(path, self.hero.path("markers"))
        self.assertEqual(os.path.relpath(path, self.hero.folder), os.path.join("markers", "markers.json"))
        self.assertTrue(files.row("markers").exists)

        self.cmds.file(new=True, force=True)
        files.refresh()
        self.assertIn("Load the skeleton first", files.row("markers").load_blocked)
        self.make_skeleton()
        files.refresh()
        files.load("markers")
        self.assertEqual(sorted(node.split("|")[-1] for node in self.cmds.ls(selection=True)), ["ball_00_M_MRK", "heel_00_M_MRK"])

    def test_with_the_rig_in_the_scene_load_uses_the_rigs_namespace(self):
        # A built rig's joints are in its namespace, not the current one, and a marker follows joints of its own
        # namespace (RigModules D73). So Load, Save and Select Markers all work in the rig's namespace.
        import rigmodules.markers
        self.tools.new_rig(HERO, self.template)
        joints = self.make_skeleton()
        self.tools.save_skeleton(HERO, joints=joints)
        rigmodules.markers.add_markers(joints[0], ["heel"], "Center")
        files = self.session(HERO).files
        files.save("markers", self.answers())
        self.cmds.file(new=True, force=True)

        files.build_rig()
        self.assertEqual(self.cmds.namespaceInfo(currentNamespace=True, absoluteName=True), ":", "the build leaves the root current")
        self.assertEqual(files.marker_namespace(), ":" + files.rig_namespace)
        files.load("markers")
        loaded = self.cmds.ls(selection=True, long=True)
        self.assertEqual([node.split("|")[-1] for node in loaded], [f"{files.rig_namespace}:heel_00_M_MRK"])
        self.assertEqual(files.markers(), loaded, "Save and Select Markers find what Load made")
        self.assertEqual(files.row("markers").save_blocked, "")

    def test_the_row_tools_are_off_until_the_scene_has_what_they_need(self):
        self.tools.new_rig(HERO, self.template)
        files = self.session(HERO).files
        tools = {tool.name: tool for tool in files.row("markers").tools}
        self.assertEqual(list(tools), ["add_marker", "add_foot_markers", "mirror_markers", "select_markers"])
        self.assertIn("Load the skeleton first", tools["add_foot_markers"].blocked)
        self.assertIn("no marker locators", tools["select_markers"].blocked)
        with self.assertRaisesRegex(RuntimeError, "Load the skeleton first"):
            files.run_tool("markers", "add_foot_markers")
        with self.assertRaisesRegex(RuntimeError, "no tool 'nothing'"):
            files.run_tool("markers", "nothing")
        self.assertEqual(files.row("skeleton").tools, ())

    def test_add_foot_markers_makes_the_six_on_the_selected_joint_and_unblocks_save(self):
        joints = self.make_skeleton()
        files = self.session(HERO).files
        self.cmds.select(joints[1], replace=True)
        files.run_tool("markers", "add_foot_markers")
        made = sorted(node.split("|")[-1] for node in self.cmds.ls(selection=True))
        self.assertEqual(made, sorted(f"{usage}_00_M_MRK" for usage in self.tools.FOOT_MARKERS))
        self.assertEqual(files.row("markers").save_blocked, "", "the rows are read again after a tool")
        self.cmds.select(clear=True)
        files.run_tool("markers", "select_markers")
        self.assertEqual(len(self.cmds.ls(selection=True)), 6)

    def test_add_marker_makes_the_named_marker_on_the_selected_joint_and_selects_it(self):
        joints = self.make_skeleton()
        self.cmds.select(joints[1], replace=True)
        prompter = self.answers("handAttach", "Left")
        marker = self.tools.add_marker_interactive(prompter)
        self.assertEqual(marker.split("|")[-1], "handAttach_00_L_MRK")
        self.assertEqual([q.kind for q in prompter.asked], ["ask_text", "choose"])
        self.assertEqual(prompter.asked[1].options[0], "Center", "the joint's own side is offered first")
        self.assertEqual([node.split("|")[-1] for node in self.cmds.ls(selection=True)], ["handAttach_00_L_MRK"])
        self.cmds.select(joints[1], replace=True)
        with self.assertRaisesRegex(RuntimeError, "already in the scene"):
            self.tools.add_marker(joints[1], "handAttach", "Left")

    def test_add_marker_does_nothing_when_cancelled_or_without_one_joint(self):
        joints = self.make_skeleton()
        self.cmds.select(joints[1], replace=True)
        self.assertIsNone(self.tools.add_marker_interactive(self.answers(None)))
        self.assertIsNone(self.tools.add_marker_interactive(self.answers("hand", None)))
        self.cmds.select(joints, replace=True)
        with self.assertRaisesRegex(RuntimeError, "Select one joint"):
            self.tools.add_marker_interactive(self.answers("hand", "Left"))
        self.assertEqual(self.session(HERO).files.row("markers").save_blocked[:12], "There are no", "nothing was made")

    def test_add_foot_markers_needs_one_selected_joint(self):
        joints = self.make_skeleton()
        files = self.session(HERO).files
        self.cmds.select(clear=True)
        with self.assertRaisesRegex(RuntimeError, "Select joints"):
            files.run_tool("markers", "add_foot_markers")
        self.cmds.select(joints, replace=True)
        with self.assertRaisesRegex(RuntimeError, "Select one joint"):
            files.run_tool("markers", "add_foot_markers")
        self.assertEqual(files.row("markers").save_blocked[:12], "There are no", "nothing was made")

    def test_mirror_selected_markers_writes_the_other_sides(self):
        import rigmodules.markers
        cmds = self.cmds
        feet = {}
        for side, letter, x in (("Left", "L", 1), ("Right", "R", -1)):
            cmds.select(clear=True)
            feet[side] = cmds.joint(name=f"foot_00_{letter}_JNT", position=(x, 1, 0))
            cmds.rigJointMarkup(feet[side], usage="foot", side=side, export=True, skin=True)
        cmds.select(clear=True)
        files = self.session(HERO).files
        made = rigmodules.markers.add_markers(feet["Left"], ["heel"], "Left")
        files.refresh()
        self.cmds.select(made, replace=True)
        files.run_tool("markers", "mirror_markers")
        self.assertEqual([node.split("|")[-1] for node in self.cmds.ls(selection=True)], ["heel_00_R_MRK"])

    def test_build_rig_passes_the_markers_once_they_are_saved(self):
        # The row's file is the one build_rig gives createRigFromTemplate (RigModules D73): the rig root carries its hash.
        import rigmodules.markers
        import rigmodules.query
        self.tools.new_rig(HERO, self.template)
        joints = self.make_skeleton()
        self.tools.save_skeleton(HERO, joints=joints)
        rigmodules.markers.add_markers(joints[0], ["heel"], "Center")
        files = self.session(HERO).files
        files.save("markers", self.answers())
        self.cmds.file(new=True, force=True)
        info = rigmodules.query.get_rig_info(self.tools.build_rig(HERO, "game"))
        with open(self.hero.path("markers"), encoding="utf-8") as handle:
            self.assertEqual(info.markers_hash, json.load(handle)["markersHash"])


class RigFiles(EditorBase):

    def test_build_rig_builds_selects_and_unblocks_the_rig_rows(self):
        self.make_buildable_hero()
        files = self.session(HERO).files
        rig_root = files.build_rig()
        self.assertEqual(files.rig_root, rig_root)
        self.assertEqual(self.cmds.ls(selection=True), [rig_root])
        self.assertEqual((files.row("rig").save_blocked, files.row("shapes").save_blocked), ("", ""))

    def test_the_files_model_has_no_look_status_until_a_look_is_applied(self):
        """The status itself is tested with apply_look in test_maya_asset_tools; this is the model's read of it."""
        self.make_buildable_hero()
        files = self.session(HERO).files
        self.assertIsNone(files.look_status, "no rig in the scene")
        files.build_rig()
        self.assertIsNone(files.look_status, "the hero has no look model, so the build recorded no look")

    def test_build_rig_without_a_rig_says_so(self):
        with self.assertRaisesRegex(RuntimeError, "no rig"):
            self.session(HERO).files.build_rig()

    def test_a_rig_of_another_asset_does_not_unblock_this_assets_rows(self):
        self.make_buildable_hero()
        self.asset_module.Asset.create(VILLAIN, "Character")
        self.tools.build_rig(HERO, "game")
        files = self.session(VILLAIN).files
        self.assertIsNone(files.rig_root)

    def test_save_and_load_the_control_shapes(self):
        self.make_buildable_hero()
        files = self.session(HERO).files
        files.build_rig()
        path = files.save("shapes", self.answers())
        self.assertTrue(os.path.isfile(path))
        control = self.all_controls()[0]
        curve = self.cmds.listRelatives(control, shapes=True, type="nurbsCurve", fullPath=True)[0]
        before = self.cmds.getAttr(curve + ".cv[*]")
        self.cmds.setRigControlShape(control, shapeTransform=[9, 0, 0, 0, 0, 9, 0, 0, 0, 0, 9, 0, 0, 0, 0, 1])
        self.assertNotEqual(self.cmds.getAttr(curve + ".cv[*]"), before)
        files.load("shapes")
        self.assertEqual(self.cmds.getAttr(curve + ".cv[*]"), before)

    def test_save_rig_writes_the_scene_as_the_rig_file(self):
        self.make_buildable_hero()
        files = self.session(HERO).files
        files.build_rig()
        path = files.save("rig", self.answers())
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(files.row("rig").exists)


class AskingForTheAsset(EditorBase):

    def test_without_the_editor_a_tool_asks_for_the_id(self):
        prompter = self.answers(HERO)
        self.assertEqual(self.tools._ask_asset_id(prompter, "Save Skeleton"), HERO)
        self.assertEqual([q.kind for q in prompter.asked], ["ask_text"])

    def test_with_the_editor_open_a_tool_offers_its_asset_and_confirms_with_one_question(self):
        self.session(HERO)
        prompter = self.answers(HERO)
        self.assertEqual(self.tools._ask_asset_id(prompter, "Save Skeleton"), HERO)
        question = prompter.asked[0]
        self.assertEqual((question.kind, question.options), ("choose", (HERO, "Another asset...")))
        self.assertEqual(len(prompter.asked), 1)

    def test_choosing_another_asset_asks_for_the_id(self):
        self.session(HERO)
        prompter = self.answers("Another asset...", VILLAIN)
        self.assertEqual(self.tools._ask_asset_id(prompter, "Save Skeleton"), VILLAIN)
        self.assertEqual([q.kind for q in prompter.asked], ["choose", "ask_text"])

    def test_cancelling_the_offer_cancels_the_tool(self):
        self.session(HERO)
        self.assertIsNone(self.tools._ask_asset_id(self.answers(None), "Save Skeleton"))

    def test_an_editor_with_no_asset_asks_as_before(self):
        self.session()
        prompter = self.answers(HERO)
        self.tools._ask_asset_id(prompter, "Save Skeleton")
        self.assertEqual([q.kind for q in prompter.asked], ["ask_text"])

    def test_a_new_assets_id_is_never_the_editors(self):
        self.session(HERO)
        prompter = self.answers(VILLAIN)
        self.tools._ask_asset_id(prompter, "New Asset", use_context=False)
        self.assertEqual([q.kind for q in prompter.asked], ["ask_text"])

    def test_after_close_the_tools_ask_as_before(self):
        session = self.session(HERO)
        session.close()
        prompter = self.answers(HERO)
        self.tools._ask_asset_id(prompter, "Save Skeleton")
        self.assertEqual([q.kind for q in prompter.asked], ["ask_text"])

    def test_the_save_skeleton_tool_uses_the_editors_asset(self):
        self.tools.new_rig(HERO, self.template)
        self.make_skeleton()
        self.session(HERO)
        self.tools.save_skeleton_interactive(self.answers(HERO, "default"))
        self.assertTrue(os.path.isfile(self.hero.path("skeleton", "default")))


class Creating(EditorBase):

    def test_create_asset_works_on_it(self):
        session = self.session()
        asset_id = session.create_asset(self.answers(VILLAIN, "Character"))
        self.assertEqual((asset_id, session.context.asset_id), (VILLAIN, VILLAIN))
        self.assertIn(VILLAIN, session.asset_ids)
        self.assertTrue(self.asset_module.Asset(VILLAIN).exists())

    def test_a_cancelled_create_asset_changes_nothing(self):
        session = self.session(HERO)
        self.assertIsNone(session.create_asset(self.answers(None)))
        self.assertEqual(session.context.asset_id, HERO)

    def test_create_rig_adds_it_to_the_editors_asset_and_picks_it(self):
        session = self.session(HERO)
        rig = session.create_rig(self.answers(self.template, "body", "default", "none"))
        self.assertEqual((rig, session.context.rig), ("body", "body"))
        self.assertEqual(self.hero.rigs, ["body"])

    def test_create_look_adds_it_and_picks_it(self):
        session = self.session(HERO)
        look = session.create_look(self.answers("default", "default"))
        self.assertEqual((look, session.context.look), ("default", "default"))

    def test_create_rig_with_no_asset_asks_to_pick_one(self):
        with self.assertRaisesRegex(RuntimeError, "Pick an asset"):
            self.session().create_rig(self.answers())

    def test_create_project_makes_it_and_reads_the_list_again(self):
        session = self.session(HERO)
        folder = os.path.join(self.root, "puzzle", "levels")
        self.assertEqual(session.create_project(self.answers(folder)), os.path.normpath(folder))
        self.asset_module.Asset.create("puzzle\\levels\\props\\gem", "Prop")
        session.refresh()
        self.assertIn("puzzle\\levels\\props\\gem", session.asset_ids)


class Markup(EditorBase):

    def joints(self, *names, namespace=""):
        """Unmarked joints with these names, each its own root."""
        made = []
        for index, name in enumerate(names):
            self.cmds.select(clear=True)
            made.append(self.cmds.joint(name=f"{namespace}{name}", position=(index, 0, 0)))
        return made

    def mark(self, joint, usage, side="Center", export=True, skin=True):
        self.cmds.rigJointMarkup(joint, usage=usage, side=side, export=export, skin=skin)

    def model(self, *selected):
        session = self.session(HERO)
        if selected:
            self.cmds.select(list(selected), replace=True)
        else:
            self.cmds.select(clear=True)
        session.markup.set_active(True)
        return session.markup

    def read(self, joint):
        return json.loads(self.cmds.rigJointMarkup(joint, query=True)[0])

    def test_with_no_selection_it_says_what_to_select(self):
        self.assertEqual(self.model().summary, "Select joints or rig controls.")

    def test_an_inactive_model_does_not_read_the_selection(self):
        session = self.session(HERO)
        [joint] = self.joints("a_00_M_JNT")
        self.assertEqual(session.markup.joints, [])
        session.markup.set_active(True)
        self.assertEqual(session.markup.joints, [self.cmds.ls(joint, long=True)[0]])

    def test_the_selection_changing_refreshes_an_active_model_only(self):
        session = self.session(HERO)
        session.watch_selection(True)
        [joint] = self.joints("a_00_M_JNT")
        self.mark(joint, "spine")
        self.cmds.select(joint, replace=True)
        self.assertEqual(session.markup.joints, [])
        session.markup.set_active(True)
        self.cmds.select(clear=True)
        self.assertEqual(session.markup.joints, [])
        self.cmds.select(joint, replace=True)
        self.assertEqual(len(session.markup.joints), 1)

    def test_marked_and_unmarked_joints_are_told_apart(self):
        a, b, c = self.joints("a_00_M_JNT", "b_00_M_JNT", "c_00_M_JNT")
        self.mark(a, "spine")
        self.mark(b, "chest")
        model = self.model(a, b, c)
        self.assertEqual((len(model.marked), len(model.unmarked)), (2, 1))
        self.assertEqual(model.summary, "3 joint(s): 2 marked, 1 not")

    def test_a_field_the_joints_agree_on_has_one_value_and_one_they_dont_is_mixed(self):
        a, b = self.joints("a_00_L_JNT", "b_00_L_JNT")
        self.mark(a, "arm", "Left", export=True, skin=True)
        self.mark(b, "hand", "Left", export=False, skin=True)
        fields = self.model(a, b).fields
        self.assertEqual((fields["side"].value, fields["side"].mixed), ("Left", False))
        self.assertEqual((fields["usage"].value, fields["usage"].mixed), (None, True))
        self.assertEqual((fields["export"].value, fields["export"].mixed), (None, True))
        self.assertEqual((fields["skin"].value, fields["skin"].mixed), (True, False))

    def test_set_field_edits_every_marked_joint_in_one_undo_step(self):
        self.cmds.undoInfo(state=True, infinity=True)
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm", "Left")
        self.mark(b, "hand", "Left")
        model = self.model(a, b)
        model.set_field("side", "Right")
        self.assertEqual([self.read(j)["side"] for j in (a, b)], ["Right", "Right"])
        self.assertEqual(model.fields["side"].value, "Right")
        self.cmds.undo()
        self.assertEqual([self.read(j)["side"] for j in (a, b)], ["Left", "Left"])

    def test_set_field_on_the_booleans(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm", skin=True)
        self.mark(b, "hand", skin=False)
        self.model(a, b).set_field("skin", True)
        self.assertEqual([self.read(j)["skin"] for j in (a, b)], [True, True])

    def test_set_field_skips_unmarked_joints(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        self.model(a, b).set_field("side", "Left")
        self.assertEqual(self.read(a)["side"], "Left")
        self.assertEqual(self.cmds.rigJointMarkup(b, query=True), [""])

    def test_set_field_with_nothing_marked_says_to_add_markup(self):
        [a] = self.joints("a_00_M_JNT")
        with self.assertRaisesRegex(RuntimeError, "Add markup first"):
            self.model(a).set_field("side", "Left")

    def test_two_joints_cannot_be_given_one_usage_and_nothing_changes(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        self.mark(b, "hand")
        with self.assertRaisesRegex(RuntimeError, "unique on a skeleton"):
            self.model(a, b).set_field("usage", "arm")
        self.assertEqual([self.read(j)["usage"] for j in (a, b)], ["arm", "hand"])

    def test_a_usage_another_joint_of_the_skeleton_has_is_refused(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        self.mark(b, "hand")
        with self.assertRaisesRegex(RuntimeError, "unique on a skeleton"):
            self.model(b).set_field("usage", "arm")

    def test_the_same_usage_in_another_namespace_is_a_different_skeleton(self):
        self.cmds.namespace(add="one")
        self.cmds.namespace(add="two")
        a, = self.joints("a_00_M_JNT", namespace=":one:")
        b, = self.joints("b_00_M_JNT", namespace=":two:")
        self.mark(a, "arm")
        self.mark(b, "hand")
        self.model(b).set_field("usage", "arm")
        self.assertEqual(self.read(b)["usage"], "arm")

    def test_an_empty_usage_or_a_bad_side_is_refused(self):
        [a] = self.joints("a_00_M_JNT")
        self.mark(a, "arm")
        model = self.model(a)
        with self.assertRaisesRegex(RuntimeError, "can't be empty"):
            model.set_field("usage", "  ")
        with self.assertRaisesRegex(RuntimeError, "Center, Left, Right"):
            model.set_field("side", "Up")
        with self.assertRaisesRegex(RuntimeError, "not a markup field"):
            model.set_field("colour", "red")

    def test_add_markup_marks_one_joint(self):
        [a] = self.joints("a_00_M_JNT")
        model = self.model(a)
        model.add_markup("spine", "Center", export=True, skin=False)
        self.assertEqual(self.read(a), {"markupVersion": 1, "usage": "spine", "side": "Center", "export": True,
                                        "skin": False})
        self.assertEqual((len(model.marked), len(model.unmarked)), (1, 0))

    def test_add_markup_to_several_joints_needs_numbering(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        model = self.model(a, b)
        with self.assertRaisesRegex(RuntimeError, "Number them"):
            model.add_markup("spine")
        self.assertEqual(self.cmds.rigJointMarkup(a, b, query=True), ["", ""])

    def test_numbered_markup_follows_the_selection_order_in_one_undo_step(self):
        self.cmds.undoInfo(state=True, infinity=True)
        a, b, c = self.joints("a_00_M_JNT", "b_00_M_JNT", "c_00_M_JNT")
        model = self.model(c, a, b)
        model.add_markup("spine", "Left", numbered=True)
        self.assertEqual([self.read(j)["usage"] for j in (c, a, b)], ["spine_00", "spine_01", "spine_02"])
        self.assertEqual({self.read(j)["side"] for j in (a, b, c)}, {"Left"})
        self.cmds.undo()
        self.assertEqual(self.cmds.rigJointMarkup(a, b, c, query=True), ["", "", ""])

    def test_add_markup_leaves_marked_joints_alone(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        self.model(a, b).add_markup("hand")
        self.assertEqual((self.read(a)["usage"], self.read(b)["usage"]), ("arm", "hand"))

    def test_add_markup_refuses_a_usage_the_skeleton_has(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        with self.assertRaisesRegex(RuntimeError, "unique on a skeleton"):
            self.model(b).add_markup("arm")
        self.assertEqual(self.cmds.rigJointMarkup(b, query=True), [""])

    def test_add_markup_with_every_joint_marked_says_so(self):
        [a] = self.joints("a_00_M_JNT")
        self.mark(a, "arm")
        with self.assertRaisesRegex(RuntimeError, "already has markup"):
            self.model(a).add_markup("hand")

    def test_remove_clears_the_markup_in_one_undo_step(self):
        self.cmds.undoInfo(state=True, infinity=True)
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        self.mark(b, "hand")
        model = self.model(a, b)
        self.assertEqual(len(model.remove()), 2)
        self.assertEqual(self.cmds.rigJointMarkup(a, b, query=True), ["", ""])
        self.cmds.undo()
        self.assertEqual([self.read(j)["usage"] for j in (a, b)], ["arm", "hand"])

    def test_remove_with_nothing_marked_says_so(self):
        [a] = self.joints("a_00_M_JNT")
        with self.assertRaisesRegex(RuntimeError, "has markup"):
            self.model(a).remove()

    def test_joints_that_share_a_side_and_usage_are_a_warning(self):
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        self.mark(a, "arm")
        self.mark(b, "arm")
        warnings = self.model(a).warnings
        self.assertEqual(len(warnings), 1)
        self.assertIn("2 joints share side Center and usage 'arm'", warnings[0])

    def test_the_usages_in_the_scene_are_the_suggestions(self):
        a, b, c = self.joints("a_00_M_JNT", "b_00_M_JNT", "c_00_M_JNT")
        self.mark(a, "spine")
        self.mark(b, "arm")
        self.assertEqual(self.model(a).usages, ["arm", "spine"])
        self.assertEqual(c, self.cmds.ls(c)[0])

    def test_a_huge_selection_is_not_read(self):
        import bmaya.maya.markupmodel
        a, b = self.joints("a_00_M_JNT", "b_00_M_JNT")
        with mock.patch.object(bmaya.maya.markupmodel, "MAX_SELECTED", 1):
            model = self.model(a, b)
        self.assertEqual((model.joints, "Select fewer" in model.summary), ([], True))

    def test_rig_controls_are_listed_with_their_markup_and_never_edited(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.files.build_rig()
        controls = self.all_controls()
        control = controls[0]
        self.cmds.select(controls, replace=True)
        session.markup.set_active(True)
        listed = session.markup.controls
        self.assertEqual(session.markup.controls_selected, len(controls))
        self.assertEqual({entry.module_type for entry in listed}, {"Layout", "FkChain"})
        self.assertTrue(all(entry.usage and entry.side == "Center" for entry in listed))
        self.assertEqual(session.markup.summary, f"{len(controls)} rig control(s)")
        before = self.cmds.getAttr(control + ".controlMarkup")
        with self.assertRaises(RuntimeError):
            session.markup.set_field("usage", "x")   # no joint is selected
        self.assertEqual(self.cmds.getAttr(control + ".controlMarkup"), before)

    def test_joints_and_controls_selected_together_are_both_shown(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.files.build_rig()
        control = self.all_controls()[0]
        [joint] = self.joints("loose_00_M_JNT")
        self.cmds.select([control, joint], replace=True)
        session.markup.set_active(True)
        self.assertEqual(session.markup.summary, "1 joint(s): 0 marked, 1 not, 1 rig control(s)")

    def test_mirror_joints_copies_markup_to_the_other_side(self):
        [a] = self.joints("arm_00_L_JNT")
        self.cmds.xform(a, worldSpace=True, translation=(3, 5, 0))
        self.mark(a, "arm", "Left")
        self.model(a).mirror_joints()
        self.assertTrue(self.cmds.objExists("arm_00_R_JNT"))
        self.assertEqual(self.read("arm_00_R_JNT")["side"], "Right")

    def test_mirror_joints_with_no_joint_selected_says_so(self):
        with self.assertRaisesRegex(RuntimeError, "Select joints"):
            self.model().mirror_joints()

    def test_add_twist_joints_asks_for_the_settings_and_adds_marked_joints(self):
        start, end = self.joints("start_00_L_JNT", "end_00_L_JNT")
        self.cmds.xform(end, worldSpace=True, translation=(0, 10, 0))
        self.mark(start, "upperArm", "Left")
        self.mark(end, "lowerArm", "Left")
        model = self.model(start, end)
        created = model.add_twist_joints(self.answers(self.tools.TwistJointSettings(name="twist", count=3)))
        self.assertEqual(len(created), 3)
        self.assertEqual(sorted(self.read(j)["usage"] for j in created), ["twist_00", "twist_01", "twist_02"])


MIRROR_TEMPLATE = {
    "rigVersion": 1,
    "rigTemplateName": "AssetEditorMirrorTest",
    "rigName": "game",
    "rigAuthor": "tests",
    "rigModules": [
        {"moduleType": "FkChain", "name": "spine_00_M_MOD", "shapeType": "Box",
         "moduleArgs": {"joints": [["Center", "spine1"], ["Center", "spine2"]]}},
        {"moduleType": "FkChain", "name": "arm_00_L_MOD", "side": "Left", "shapeType": "Circle", "mirror": True,
         "moduleArgs": {"joints": [["Left", "arm"]]}, "parentStructure": {"start": "spine_00_M_MOD.end"}},
    ],
}


class Shapes(EditorBase):

    def rig_controls(self):
        """A built hero and its module controls (the layout controls are built placed, so they are left out), selected,
        with the shapes tab active."""
        self.make_buildable_hero()
        session = self.session(HERO)
        session.files.build_rig()
        controls = [c for c in self.all_controls() if not c.split("|")[-1].split(":")[-1].startswith("layout_")]
        self.assertGreaterEqual(len(controls), 2)
        self.cmds.select(controls, replace=True)
        session.shapes.set_active(True)
        return session, controls

    def curves(self, control):
        return self.cmds.listRelatives(control, shapes=True, type="nurbsCurve", fullPath=True)

    def points(self, control):
        """The control's curve points, curve after curve."""
        return [point for curve in self.curves(control) for point in self.cmds.getAttr(curve + ".cv[*]")]

    def alphas(self, control):
        return {self.cmds.getAttr(curve + ".overrideColorA") for curve in self.curves(control)}

    def assertPoints(self, control, expected):
        actual = self.points(control)
        self.assertEqual(len(actual), len(expected), control)
        for a, b in zip(actual, expected):
            for u, v in zip(a, b):
                self.assertAlmostEqual(u, v, places=5, msg=f"{control}: {actual} != {expected}")

    def test_with_no_selection_it_says_what_to_select(self):
        session = self.session(HERO)
        session.shapes.set_active(True)
        self.assertEqual((session.shapes.summary, session.shapes.fields), ("Select rig controls.", {}))

    def test_an_inactive_model_does_not_read_the_selection(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.files.build_rig()
        session.watch_selection(True)
        self.cmds.select(self.all_controls(), replace=True)
        self.assertEqual(session.shapes.controls, [])
        session.shapes.set_active(True)
        self.assertTrue(session.shapes.controls)
        self.cmds.select(clear=True)
        self.assertEqual(session.shapes.controls, [])

    def test_the_shape_list_is_the_plugins(self):
        session, controls = self.rig_controls()
        self.assertEqual(session.shapes.enum_names, list(self.cmds.getRigControlShapeTypes()))
        self.assertEqual(session.shapes.enum_names[0], "Box")

    def test_the_fields_show_the_shape_the_controls_have(self):
        session, controls = self.rig_controls()
        shapes = {self.cmds.getAttr(c + ".shapeType") for c in controls}
        fields = session.shapes.fields
        self.assertEqual(fields["shapeType"].mixed, len(shapes) > 1)
        self.assertEqual(fields["scale"].value, 1.0)
        self.assertEqual((fields["translateX"].value, fields["rotateZ"].value, fields["scaleY"].value), (0.0, 0.0, 1.0))
        self.assertEqual(fields["wireframeAlpha"].value, 1.0)
        self.assertNotIn("filled", fields)

    def test_an_alpha_the_controls_differ_on_is_mixed(self):
        session, controls = self.rig_controls()
        for curve in self.curves(controls[0]):
            self.cmds.setAttr(curve + ".overrideColorA", 0.5)
        session.shapes.refresh()
        self.assertTrue(session.shapes.fields["wireframeAlpha"].mixed)

    def test_set_the_shape_type_by_name_and_undo_it(self):
        self.cmds.undoInfo(state=True, infinity=True)
        session, controls = self.rig_controls()
        before = {c: self.points(c) for c in controls}
        session.shapes.set_field("shapeType", "Sphere")
        self.assertEqual({self.cmds.getAttr(c + ".shapeType") for c in controls}, {"Sphere"})
        self.assertEqual(session.shapes.fields["shapeType"].value, "Sphere")
        self.assertEqual({len(self.points(c)) for c in controls}, {190})
        self.cmds.undo()
        for control in controls:
            self.assertPoints(control, before[control])

    def test_a_shape_of_several_curves_replaces_one_of_a_single_curve(self):
        session, controls = self.rig_controls()
        session.shapes.set_field("shapeType", "Axis")
        self.assertEqual({len(self.curves(c)) for c in controls}, {6})
        session.shapes.set_field("shapeType", "Circle")
        self.assertEqual({len(self.curves(c)) for c in controls}, {1})

    def test_an_unknown_shape_changes_nothing_and_lists_the_shapes(self):
        session, controls = self.rig_controls()
        before = [self.cmds.getAttr(c + ".shapeType") for c in controls]
        with self.assertRaisesRegex(RuntimeError, "'Hexagon' is not a shape.*Box.*Sphere"):
            session.shapes.set_field("shapeType", "Hexagon")
        self.assertEqual([self.cmds.getAttr(c + ".shapeType") for c in controls], before)

    def test_set_the_alpha_and_adjust_it_within_zero_and_one(self):
        session, controls = self.rig_controls()
        session.shapes.set_field("wireframeAlpha", 0.5)
        self.assertEqual({a for c in controls for a in self.alphas(c)}, {0.5})
        session.shapes.set_field("wireframeAlpha", 0.25, "adjust")
        self.assertAlmostEqual(self.alphas(controls[0]).pop(), 0.75)
        session.shapes.set_field("wireframeAlpha", 5, "adjust")
        self.assertEqual(self.alphas(controls[0]), {1.0})
        session.shapes.set_field("wireframeAlpha", -5, "adjust")
        self.assertEqual(self.alphas(controls[0]), {0.0})

    def test_translate_moves_every_point_in_either_mode(self):
        session, controls = self.rig_controls()
        before = {c: self.points(c) for c in controls}
        session.shapes.set_field("translateY", 2.0)
        session.shapes.set_field("translateY", 1.0, "adjust")
        for control in controls:
            self.assertPoints(control, [(x, y + 3.0, z) for x, y, z in before[control]])

    def test_scale_multiplies_the_points_and_one_axis_leaves_the_others(self):
        session, controls = self.rig_controls()
        before = {c: self.points(c) for c in controls}
        session.shapes.set_field("scale", 2.0)
        for control in controls:
            self.assertPoints(control, [(2 * x, 2 * y, 2 * z) for x, y, z in before[control]])
        session.shapes.set_field("scaleX", 3.0)
        for control in controls:
            self.assertPoints(control, [(3 * x, 2 * y, 2 * z) for x, y, z in before[control]])
        self.assertTrue(session.shapes.fields["scale"].mixed)
        self.assertEqual(session.shapes.fields["scaleX"].value, 3.0)
        session.shapes.set_field("scale", 2.0, "adjust")
        for control in controls:
            self.assertPoints(control, [(6 * x, 4 * y, 4 * z) for x, y, z in before[control]])

    def test_a_new_shape_type_keeps_the_scale_translate_and_rotate_it_had(self):
        session, controls = self.rig_controls()
        session.shapes.set_field("scale", 2.0)
        session.shapes.set_field("translateY", 1.5)
        session.shapes.set_field("rotateZ", 90.0)
        session.shapes.set_field("shapeType", "Sphere")
        fields = session.shapes.fields
        self.assertEqual((fields["scale"].value, fields["translateY"].value, fields["rotateZ"].value), (2.0, 1.5, 90.0))
        library = {c: self.points(c) for c in controls}
        session.shapes.set_field("scale", 1.0)
        session.shapes.set_field("translateY", 0.0)
        session.shapes.set_field("rotateZ", 0.0)
        # With the placement taken off again the sphere is the library's, so putting it back must give the points above.
        session.shapes.set_field("scale", 2.0)
        session.shapes.set_field("translateY", 1.5)
        session.shapes.set_field("rotateZ", 90.0)
        for control in controls:
            self.assertPoints(control, library[control])

    def test_the_placement_survives_a_shape_type_that_is_not_selected_again(self):
        session, controls = self.rig_controls()
        session.shapes.set_field("scaleX", 4.0)
        session.shapes.set_field("shapeType", "Circle")
        self.cmds.select(controls[0], replace=True)
        session.shapes.refresh()
        self.assertEqual(session.shapes.fields["scaleX"].value, 4.0)
        self.assertEqual(self.cmds.getAttr(controls[0] + ".shapeType"), "Circle")
        self.assertAlmostEqual(max(abs(p[0]) for p in self.points(controls[0])), 0.0, places=5)

    def test_a_control_built_placed_reads_its_placement_and_keeps_it_on_a_shape_change(self):
        session, _ = self.rig_controls()
        layout = [c for c in self.all_controls() if "layout_" in c]
        self.assertTrue(layout)
        self.cmds.select(layout[0], replace=True)
        session.shapes.refresh()
        before_fields = {name: state.value for name, state in session.shapes.fields.items()}
        self.assertNotEqual((before_fields["scale"], before_fields["rotateZ"]), (1.0, 0.0))
        before = self.points(layout[0])
        session.shapes.set_field("shapeType", self.cmds.getAttr(layout[0] + ".shapeType"))
        self.assertPoints(layout[0], before)

    def test_the_curves_are_locked_against_hand_edits_and_the_editor_still_edits_them(self):
        session, controls = self.rig_controls()
        curve = self.curves(controls[0])[0]
        self.assertTrue(self.cmds.getAttr(curve + ".controlPoints", lock=True))
        with self.assertRaises(RuntimeError):
            self.cmds.setAttr(curve + ".cv[0]", 9, 9, 9)
        session.shapes.set_field("scale", 2.0)
        self.assertTrue(self.cmds.getAttr(curve + ".controlPoints", lock=True))

    def test_xray_is_the_curves_always_draw_on_top(self):
        session, controls = self.rig_controls()
        self.assertTrue(session.shapes.fields["xray"].value)
        session.shapes.set_field("xray", False)
        self.assertEqual({self.cmds.getAttr(c + ".alwaysDrawOnTop") for k in controls for c in self.curves(k)}, {False})
        self.assertFalse(session.shapes.fields["xray"].value)
        session.shapes.set_field("shapeType", "Axis")
        self.assertEqual({self.cmds.getAttr(c + ".alwaysDrawOnTop") for k in controls for c in self.curves(k)}, {False})

    def test_a_negative_scale_flips_the_shape(self):
        session, controls = self.rig_controls()
        before = self.points(controls[0])
        session.shapes.set_field("scaleX", -1.0)
        self.assertPoints(controls[0], [(-x, y, z) for x, y, z in before])

    def test_rotate_turns_the_points_in_degrees(self):
        session, controls = self.rig_controls()
        before = self.points(controls[0])
        session.shapes.set_field("rotateZ", 90.0)
        self.assertPoints(controls[0], [(-y, x, z) for x, y, z in before])

    def test_a_scale_of_zero_a_word_and_an_unknown_field_are_refused_and_change_nothing(self):
        session, controls = self.rig_controls()
        before = {c: self.points(c) for c in controls}
        with self.assertRaisesRegex(RuntimeError, "scale of 0"):
            session.shapes.set_field("scaleY", 0)
        with self.assertRaisesRegex(RuntimeError, "needs a number"):
            session.shapes.set_field("translateX", "far")
        with self.assertRaisesRegex(RuntimeError, "not a shape field"):
            session.shapes.set_field("colour", 1.0)
        with self.assertRaisesRegex(RuntimeError, "not a shape field"):
            session.shapes.set_field("filled", True)
        with self.assertRaisesRegex(RuntimeError, "mode must be"):
            session.shapes.set_field("scale", 2.0, "double")
        for control in controls:
            self.assertPoints(control, before[control])

    def test_an_edit_with_no_controls_selected_says_so(self):
        session = self.session(HERO)
        session.shapes.set_active(True)
        with self.assertRaisesRegex(RuntimeError, "Select rig controls"):
            session.shapes.set_field("wireframeAlpha", 0.5)

    def test_a_scale_edit_is_one_undo_step(self):
        self.cmds.undoInfo(state=True, infinity=True)
        session, controls = self.rig_controls()
        before = {c: self.points(c) for c in controls}
        session.shapes.set_field("scale", 3.0)
        self.cmds.undo()
        for control in controls:
            self.assertPoints(control, before[control])

    def test_a_huge_selection_is_not_read(self):
        import bmaya.maya.shapemodel
        session, controls = self.rig_controls()
        with mock.patch.object(bmaya.maya.shapemodel, "MAX_CONTROLS", 1):
            session.shapes.refresh()
        self.assertEqual((session.shapes.controls, "Select fewer" in session.shapes.summary), ([], True))

    def build_mirror_rig(self):
        """A rig with a Left arm and its mirror, built from MIRROR_TEMPLATE, and the session on it."""
        cmds = self.cmds
        path = os.path.join(self.temp, "mirror_template.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(MIRROR_TEMPLATE, handle)
        self.tools.new_rig(HERO, path, "game")
        cmds.select(clear=True)
        spine = []
        for i in range(2):
            joint = cmds.joint(name=f"spine_{i:02d}_M_JNT", position=(0, 10 + 2 * i, 0))
            cmds.rigJointMarkup(joint, usage=f"spine{i + 1}", side="Center", export=True, skin=True)
            spine.append(joint)
        for side, x in (("L", 2), ("R", -2)):
            cmds.select(spine[1], replace=True)
            joint = cmds.joint(name=f"arm_00_{side}_JNT", position=(x, 12, 0))
            cmds.rigJointMarkup(joint, usage="arm", side="Left" if side == "L" else "Right", export=True, skin=True)
        cmds.select(clear=True)
        self.tools.save_skeleton(HERO, joints=cmds.ls(type="joint", long=True))
        cmds.file(new=True, force=True)
        session = self.session(HERO)
        session.files.build_rig()
        by_side = {}
        for control in self.all_controls():
            info = self.query_control(control)
            by_side[(info.side, info.usage)] = control
        return session, by_side

    def query_control(self, control):
        import rigmodules.query
        return rigmodules.query.get_control(control)

    def reach(self, control):
        """How far the control's farthest point is from its origin: the same on both sides of a mirrored shape."""
        return max(sum(v * v for v in point) ** 0.5 for point in self.points(control))

    def test_mirror_left_to_right_copies_the_left_shapes_onto_the_right(self):
        session, controls = self.build_mirror_rig()
        left, right = controls[("Left", "arm")], controls[("Right", "arm")]
        self.cmds.select(left, replace=True)
        session.shapes.set_active(True)
        session.shapes.set_field("scale", 2.0)
        self.assertNotAlmostEqual(self.reach(right), self.reach(left), places=3)
        session.shapes.mirror(True)
        self.assertAlmostEqual(self.reach(right), self.reach(left), places=4)

    def test_mirror_right_to_left_goes_the_other_way_in_one_undo_step(self):
        self.cmds.undoInfo(state=True, infinity=True)
        session, controls = self.build_mirror_rig()
        left, right = controls[("Left", "arm")], controls[("Right", "arm")]
        self.cmds.select(right, replace=True)
        session.shapes.set_active(True)
        session.shapes.set_field("scale", 2.0)
        before = self.points(left)
        session.shapes.mirror(False)
        self.assertAlmostEqual(self.reach(left), self.reach(right), places=4)
        self.cmds.undo()
        self.assertPoints(left, before)

    def test_mirror_with_nothing_selected_uses_the_given_rig_and_otherwise_asks_for_controls(self):
        session, controls = self.build_mirror_rig()
        left, right = controls[("Left", "arm")], controls[("Right", "arm")]
        self.cmds.select(left, replace=True)
        session.shapes.set_active(True)
        session.shapes.set_field("scale", 2.0)
        self.cmds.select(clear=True)
        session.shapes.refresh()
        with self.assertRaisesRegex(RuntimeError, "Select rig controls"):
            session.shapes.mirror(True)
        session.shapes.mirror(True, session.files.rig_root)
        self.assertAlmostEqual(self.reach(right), self.reach(left), places=4)


class Naming(EditorBase):

    def joints(self, *names):
        made = []
        for index, name in enumerate(names):
            self.cmds.select(clear=True)
            made.append(self.cmds.joint(name=name, position=(index, 0, 0)))
        return made

    def model(self, *selected):
        session = self.session(HERO)
        self.cmds.select(list(selected), replace=True) if selected else self.cmds.select(clear=True)
        session.naming.set_active(True)
        return session.naming

    def test_with_no_selection_it_says_what_to_select(self):
        self.assertIn("Select", self.model().summary)

    def test_the_root_side_and_start_number_come_from_the_first_named_node(self):
        a, b = self.joints("junk", "finger_03_R_JNT")
        model = self.model(a, b)
        self.assertEqual((model.base, model.side, model.start_index), ("finger", "Right", 3))

    def test_activating_turns_on_selection_order_tracking(self):
        self.cmds.selectPref(trackSelectionOrder=False)
        self.model()
        self.assertTrue(self.cmds.selectPref(query=True, trackSelectionOrder=True))

    def test_rename_numbers_from_the_start_in_selection_order(self):
        a, b, c = self.joints("a", "b", "c")
        model = self.model(c, a, b)
        names = model.rename("finger", "Left", 2)
        self.assertEqual(names, ["finger_02_L_JNT", "finger_03_L_JNT", "finger_04_L_JNT"])
        self.assertTrue(self.cmds.objExists("finger_02_L_JNT"))

    def test_rename_is_one_undo_step(self):
        a, b = self.joints("a", "b")
        self.model(a, b).rename("toe", "Center", 0)
        self.cmds.undo()
        self.assertTrue(self.cmds.objExists("a"))
        self.assertTrue(self.cmds.objExists("b"))

    def test_rename_refuses_an_empty_selection_a_blank_root_and_a_bad_side(self):
        with self.assertRaisesRegex(RuntimeError, "Select"):
            self.model().rename("toe", "Left", 0)
        [a] = self.joints("a")
        model = self.model(a)
        with self.assertRaisesRegex(RuntimeError, "name root"):
            model.rename("  ", "Left", 0)
        with self.assertRaisesRegex(RuntimeError, "side"):
            model.rename("toe", "Up", 0)

    def test_rename_to_a_taken_name_fails_and_changes_nothing(self):
        a, b = self.joints("a", "toe_01_M_JNT")
        with self.assertRaises(RuntimeError):
            self.model(a).rename("toe", "Center", 1)
        self.assertTrue(self.cmds.objExists("a"))

    def test_mirror_swaps_left_and_right_keeping_root_and_number(self):
        a, b = self.joints("arm_01_L_JNT", "leg_04_R_JNT")
        names = self.model(a, b).mirror()
        self.assertEqual(names, ["arm_01_R_JNT", "leg_04_L_JNT"])

    def test_mirror_refuses_centre_and_unnamed_nodes_before_renaming_anything(self):
        a, b = self.joints("arm_01_L_JNT", "spine_00_M_JNT")
        with self.assertRaisesRegex(RuntimeError, "Center"):
            self.model(a, b).mirror()
        self.assertTrue(self.cmds.objExists("arm_01_L_JNT"))
        [c] = self.joints("junk")
        with self.assertRaisesRegex(RuntimeError, "naming convention"):
            self.model(c).mirror()

    def test_mirror_into_a_taken_name_rolls_the_whole_selection_back(self):
        a, b, taken = self.joints("arm_00_L_JNT", "leg_00_L_JNT", "leg_00_R_JNT")
        with self.assertRaises(RuntimeError):
            self.model(a, b).mirror()
        for name in ("arm_00_L_JNT", "leg_00_L_JNT", "leg_00_R_JNT"):
            self.assertTrue(self.cmds.objExists(name), name)
        self.assertFalse(self.cmds.objExists("arm_00_R_JNT"))

    def test_a_mesh_is_renamed_with_geo_and_mirrored(self):
        cube = self.cmds.polyCube(name="box")[0]
        model = self.model(cube)
        self.assertEqual(model.rename("body", "Left", 1), ["body_01_L_GEO"])
        self.assertEqual(model.mirror(), ["body_01_R_GEO"])
        self.assertEqual((model.base, model.side, model.start_index), ("body", "Right", 1))

    def test_an_inactive_model_does_not_follow_the_selection(self):
        session = self.session(HERO)
        session.watch_selection(True)
        [a] = self.joints("arm_00_L_JNT")
        self.cmds.select(a, replace=True)
        self.assertEqual(session.naming.nodes, [])
        session.naming.set_active(True)
        self.assertEqual(session.naming.base, "arm")


class PublishedLoad(EditorBase):
    """Loading a published rig and look from the Asset Editor, the rig panel and the Load Published Rig window
    (RigModules D81)."""

    def model(self):
        import bmaya.maya.publishedload
        return bmaya.maya.publishedload.PublishedLoadModel()

    def test_a_rig_with_no_publish_says_so_and_cannot_load(self):
        self.make_buildable_hero()
        model = self.model()
        model.set_target(HERO, "game")
        self.assertEqual(model.rig_publishes, [])
        self.assertRegex(model.blocked, "has no publish")
        with self.assertRaisesRegex(RuntimeError, "has no publish"):
            model.load()

    def test_a_published_rig_loads_with_its_id_on_the_root_and_is_selected(self):
        import rigmodules.query
        self.make_buildable_hero()
        folder = self.tools.publish_rig(HERO, "game")
        model = self.model()
        model.set_target(HERO, "game")
        self.assertEqual([choice.id for choice in model.rig_publishes], [os.path.basename(folder)])
        self.assertEqual(model.rig_publish, os.path.basename(folder), "the newest is chosen")
        self.assertEqual(model.blocked, "")
        self.assertEqual(model.look_choice.look, "", "a rig with no look publish builds bare")
        rig_root = model.load()
        self.assertEqual(rigmodules.query.get_rig_info(rig_root).publish_version, os.path.basename(folder))
        self.assertEqual(self.cmds.ls(selection=True), [rig_root])

    def test_the_published_rig_builds_beside_the_working_one_in_a_numbered_namespace(self):
        import rigmodules.query
        self.make_buildable_hero()
        self.tools.publish_rig(HERO, "game")
        self.tools.build_rig(HERO, "game")   # the working rig holds hero_game
        model = self.model()
        model.set_target(HERO, "game")
        self.assertEqual(model.default_namespace(), "hero_game_v1")
        info = rigmodules.query.get_rig_info(model.load())
        self.assertEqual(info.namespace, "hero_game_v1")

    def test_a_publish_of_a_newer_plugin_is_listed_and_blocks_the_load(self):
        self.make_buildable_hero()
        folder = self.tools.publish_rig(HERO, "game")
        path = os.path.join(folder, "publish.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        record["pluginVersion"] = "999.0"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        model = self.model()
        model.set_target(HERO, "game")
        self.assertFalse(model.rig_publishes[0].can_build)
        self.assertRegex(model.blocked, "999.0")

    def test_choosing_an_unknown_publish_raises(self):
        self.make_buildable_hero()
        self.tools.publish_rig(HERO, "game")
        model = self.model()
        model.set_target(HERO, "game")
        with self.assertRaises(self.asset_module.AssetError):
            model.choose_rig_publish("20200101T000000Z_x")
        with self.assertRaises(self.asset_module.AssetError):
            model.choose_look("winter", "20200101T000000Z_x")

    def test_a_new_publish_shows_after_a_refresh(self):
        self.make_buildable_hero()
        model = self.model()
        model.set_target(HERO, "game")
        self.assertEqual(model.rig_publishes, [])
        self.tools.publish_rig(HERO, "game")
        model.set_target(HERO, "game")
        self.assertEqual(model.rig_publishes, [], "the same target reads nothing")
        model.refresh()
        self.assertEqual(len(model.rig_publishes), 1)

    def test_the_editor_session_points_its_model_at_the_chosen_rig_and_refreshes_with_it(self):
        self.make_buildable_hero()
        session = self.session(HERO)
        session.published.set_target(session.context.asset_id, session.context.rig, session.context.look)
        self.assertEqual(session.published.rig_publishes, [])
        self.tools.publish_rig(HERO, "game")
        session.refresh()
        self.assertEqual(len(session.published.rig_publishes), 1)

    def test_the_rig_panel_says_where_the_active_rig_came_from(self):
        import bmaya.maya.rigpanel
        import rigmodules.query
        self.make_buildable_hero()
        folder = self.tools.publish_rig(HERO, "game")
        self.assertEqual(bmaya.maya.rigpanel.provenance(None), "")
        working = rigmodules.query.get_rig_info(self.tools.build_rig(HERO, "game"))
        self.assertTrue(bmaya.maya.rigpanel.provenance(working).startswith("Working rig"))
        self.cmds.file(new=True, force=True)
        published = rigmodules.query.get_rig_info(self.tools.build_rig(HERO, "game", publish="latest"))
        self.assertIn(os.path.basename(folder), bmaya.maya.rigpanel.provenance(published))

    def test_the_rig_panel_model_follows_the_active_rig(self):
        import bmaya.maya.rigpanel
        self.make_buildable_hero()
        self.tools.publish_rig(HERO, "game")
        self.tools.build_rig(HERO, "game")
        panel = bmaya.maya.rigpanel.RigPanelSession()
        self.addCleanup(panel.close)
        self.assertEqual((panel.published.asset_id, panel.published.rig), (HERO, "game"))
        self.assertEqual(len(panel.published.rig_publishes), 1)

    def test_the_window_session_lists_the_assets_and_their_rigs(self):
        import bmaya.maya.publishedload
        self.make_buildable_hero()
        self.tools.publish_rig(HERO, "game")
        session = bmaya.maya.publishedload.LoadPublishedSession()
        self.assertIn(HERO, session.asset_ids)
        session.set_asset(HERO)
        self.assertEqual((session.rigs, session.rig), (["game"], "game"))
        self.assertEqual(len(session.model.rig_publishes), 1)
        with self.assertRaises(self.asset_module.AssetError):
            session.set_rig("nope")


if __name__ == "__main__":
    unittest.main()
