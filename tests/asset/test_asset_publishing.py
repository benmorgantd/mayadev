"""bmaya.core.asset.publishing in plain Python: the publish gates and the publish step (RigModules D70).

Run with tests/asset/run.bat, or: python -m unittest discover -s tests/asset -p "test_asset_*.py"
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "py", "scripts"))

from bmaya.core.asset import AssetError, publishes, publishing  # noqa: E402
from bmaya.core.asset.lookstatus import LookStatus, MeshStatus  # noqa: E402
from test_asset_model import TempRoot  # noqa: E402

REST = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def joint(usage, parent=None, rest_y=0.0, name=None, rotate_order="xyz"):
    rest = list(REST)
    rest[13] = rest_y
    return {"markup": ["Center", usage], "name": name or f"{usage}_00_M_JNT", "parent": ["Center", parent] if parent else None,
            "rotateOrder": rotate_order, "restLocal": rest, "export": True, "skin": True}


def skeleton(*joints):
    return {"joints": list(joints)}


BASE = skeleton(joint("a"), joint("b", "a", 2.0), joint("c", "b", 2.0))


class BreakingChanges(unittest.TestCase):

    def changes(self, working):
        return publishing.breaking_skeleton_changes(BASE, working)

    def test_the_same_skeleton_and_a_bigger_one_break_nothing(self):
        self.assertEqual(self.changes(BASE), [])
        self.assertEqual(self.changes(skeleton(*BASE["joints"], joint("d", "c", 2.0))), [])

    def test_a_removed_joint(self):
        self.assertEqual(self.changes(skeleton(joint("a"), joint("b", "a", 2.0))), ["[Center, c] was removed"])

    def test_a_changed_parent(self):
        changes = self.changes(skeleton(joint("a"), joint("b", "a", 2.0), joint("c", "a", 2.0)))
        self.assertEqual(changes, ["[Center, c] has another parent ([Center, b] became [Center, a])"])

    def test_a_changed_name_and_rotate_order(self):
        changes = self.changes(skeleton(joint("a"), joint("b", "a", 2.0, name="spine"), joint("c", "b", 2.0, rotate_order="zyx")))
        self.assertEqual(changes, ["[Center, b] was renamed (b_00_M_JNT became spine)", "[Center, c] has another rotate order"])

    def test_a_changed_rest_but_not_float_noise(self):
        self.assertEqual(self.changes(skeleton(joint("a"), joint("b", "a", 2.0 + 1e-6), joint("c", "b", 2.0))), [])
        self.assertEqual(self.changes(skeleton(joint("a"), joint("b", "a", 2.5), joint("c", "b", 2.0))),
                         ["[Center, b] has another rest"])

    def test_a_joint_given_another_markup_is_a_removal(self):
        changes = self.changes(skeleton(joint("a"), joint("b", "a", 2.0), joint("c2", "b", 2.0)))
        self.assertEqual(changes, ["[Center, c] was removed"])


class LookBlockers(unittest.TestCase):

    def status(self, *meshes, skeleton_stale=False):
        return LookStatus("hero:lookRoot", skeleton_stale, tuple(meshes))

    def test_a_loaded_current_look_has_no_blockers(self):
        status = self.status(MeshStatus("a", "body_geo", "loaded", (), False))
        self.assertEqual(publishing.look_blockers(status, "winter", "winter"), [])

    def test_folded_rigid_and_stale_meshes_block(self):
        status = self.status(MeshStatus("a", "wrist_geo", "folded", ("a joint is gone",), False),
                             MeshStatus("b", "hat_geo", "rigid", ("the topology changed",), False),
                             MeshStatus("c", "body_geo", "loaded", (), True), skeleton_stale=True)
        self.assertEqual(publishing.look_blockers(status, "winter", "winter"), [
            "wrist_geo was folded: a joint is gone", "hat_geo was rigid: the topology changed",
            "body_geo's weight file was saved from another skeleton.", "The look's skeleton file is not the rig's."])

    def test_the_rig_must_wear_the_look_and_have_a_status(self):
        self.assertIn("wears 'summer', not 'winter'", publishing.look_blockers(self.status(), "summer", "winter")[0])
        self.assertIn("wears no look", publishing.look_blockers(None, None, "winter")[0])
        self.assertIn("not applied in this session", publishing.look_blockers(None, "winter", "winter")[0])


class RigPublish(TempRoot):

    def setUp(self):
        super().setUp()
        self.asset = self.create(skeletons=["default"], rigs=["body"])
        self.save_skeleton(BASE)

    def save_skeleton(self, data):
        self.write(self.asset.path("skeleton", "default"), json.dumps(data))

    def test_a_rig_with_no_publish_is_a_draft_and_is_never_refused(self):
        self.save_skeleton(skeleton(joint("a")))
        self.assertEqual(publishing.rig_breaking_changes(self.asset, "body"), [])
        folder = publishing.publish_rig(self.asset, "body", user="bmorgan")
        self.assertEqual(sorted(os.listdir(folder)), ["publish.json", "rig.json", "skeleton.json"])
        record = publishes.info(self.asset, "rig", "body", os.path.basename(folder))
        self.assertEqual(record["inputs"], ["rig.json", "skeleton.json"])
        self.assertNotIn("breakingChanges", record)
        self.assertIn(("add", os.path.join(folder, "skeleton.json")), self.source_control.calls)

    def test_a_rig_with_no_skeleton_saved_cannot_be_published(self):
        os.remove(self.asset.path("skeleton", "default"))
        with self.assertRaisesRegex(AssetError, "no saved skeleton"):
            publishing.publish_rig(self.asset, "body")
        self.assertIsNone(publishes.latest(self.asset, "rig", "body"))

    def test_a_skeleton_that_only_grew_publishes_again(self):
        publishing.publish_rig(self.asset, "body", user="a")
        self.save_skeleton(skeleton(*BASE["joints"], joint("d", "c", 2.0)))
        self.assertEqual(publishing.rig_breaking_changes(self.asset, "body"), [])
        folder = publishing.publish_rig(self.asset, "body", user="b")
        self.assertEqual(len(publishes.list_ids(self.asset, "rig", "body")), 2)
        with open(os.path.join(folder, "skeleton.json"), encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["joints"]), 4)

    def test_a_breaking_skeleton_needs_acknowledging_and_is_recorded(self):
        first = publishing.publish_rig(self.asset, "body", user="a")
        self.save_skeleton(skeleton(joint("a"), joint("b", "a", 2.0)))
        with self.assertRaisesRegex(AssetError, r"breaks the last publish.*\[Center, c\] was removed"):
            publishing.publish_rig(self.asset, "body", user="b")
        self.assertEqual(publishes.list_ids(self.asset, "rig", "body"), [os.path.basename(first)], "nothing was written")
        folder = publishing.publish_rig(self.asset, "body", acknowledged=True, user="b")
        record = publishes.info(self.asset, "rig", "body", os.path.basename(folder))
        self.assertEqual(record["breakingChanges"], ["[Center, c] was removed"])

    def test_the_baseline_is_the_latest_publish_not_the_first(self):
        publishing.publish_rig(self.asset, "body", user="a")
        self.save_skeleton(skeleton(joint("a"), joint("b", "a", 2.0)))
        publishing.publish_rig(self.asset, "body", acknowledged=True, user="b")
        self.assertEqual(publishing.rig_breaking_changes(self.asset, "body"), [], "the removal is the new baseline")

    def test_saving_a_skeleton_names_the_rigs_it_breaks(self):
        self.assertEqual(publishing.skeleton_breaking_changes(self.asset, "default"), {})
        publishing.publish_rig(self.asset, "body", user="a")
        self.save_skeleton(skeleton(joint("a")))
        self.assertEqual(publishing.skeleton_breaking_changes(self.asset, "default"),
                         {"body": ["[Center, b] was removed", "[Center, c] was removed"]})


class LookPublish(TempRoot):

    def setUp(self):
        super().setUp()
        self.asset = self.create(skeletons=["default"], looks=["winter"])
        self.write(self.asset.path("model", "winter"), "model")
        self.write(os.path.join(self.asset.path("weights", "winter"), "body_geo.json"), "{}")
        self.write(os.path.join(self.asset.path("textures", "winter"), "textures.json"), "{}")

    def test_the_publish_holds_copies_of_the_look_files(self):
        folder = publishing.publish_look(self.asset, "winter", {"rig": "body"}, user="bmorgan")
        self.assertEqual(sorted(os.listdir(folder)), ["look.json", "model", "publish.json", "textures", "weights"])
        self.assertTrue(os.path.isfile(os.path.join(folder, "weights", "body_geo.json")))
        record = publishes.info(self.asset, "look", "winter", os.path.basename(folder))
        self.assertEqual(record["rig"], "body")
        self.assertEqual(len(record["inputs"]), 4)
        self.assertTrue({"look.json", "textures", "weights"} <= set(record["inputs"]))
        self.assertEqual(publishes.latest(self.asset, "look", "winter"), os.path.basename(folder))


class PublishRecord(TempRoot):
    """What a publish records and copies so it can be built back (RigModules D81)."""

    def setUp(self):
        super().setUp()
        self.asset = self.create(skeletons=["default"], rigs=["body"])
        self.write(self.asset.path("skeleton", "default"), json.dumps(dict(BASE, formatVersion=2)))
        self.write(self.asset.path("markers"), json.dumps({"formatVersion": 1, "markers": []}))

    def test_the_markers_are_copied_and_the_format_versions_recorded(self):
        folder = publishing.publish_rig(self.asset, "body", user="bmorgan")
        self.assertTrue(os.path.isfile(os.path.join(folder, "markers.json")))
        record = publishes.info(self.asset, "rig", "body", os.path.basename(folder))
        self.assertIn("markers.json", record["inputs"])
        self.assertEqual(record["formatVersions"]["skeleton.json"], 2)
        self.assertEqual(record["formatVersions"]["markers.json"], 1)

    def test_an_asset_with_no_markers_publishes_without_them(self):
        os.remove(self.asset.path("markers"))
        folder = publishing.publish_rig(self.asset, "body", user="bmorgan")
        self.assertFalse(os.path.exists(os.path.join(folder, "markers.json")))

    def test_resolve_takes_latest_or_an_id_and_refuses_the_rest(self):
        with self.assertRaisesRegex(AssetError, "has no publish"):
            publishes.resolve(self.asset, "rig", "body", "latest")
        first = os.path.basename(publishing.publish_rig(self.asset, "body", user="a"))
        second = os.path.basename(publishing.publish_rig(self.asset, "body", user="b"))
        self.assertEqual(publishes.resolve(self.asset, "rig", "body", "latest"), max(first, second))
        self.assertEqual(publishes.resolve(self.asset, "rig", "body", first), first)
        with self.assertRaisesRegex(AssetError, "has no publish '20200101T000000Z_x'"):
            publishes.resolve(self.asset, "rig", "body", "20200101T000000Z_x")

    def test_the_ordinal_is_counted_from_the_ids_on_disk(self):
        ids = sorted(os.path.basename(publishing.publish_rig(self.asset, "body", user=user)) for user in ("a", "b", "c"))
        self.assertEqual([publishes.ordinal(self.asset, "rig", "body", publish_id) for publish_id in ids], [1, 2, 3])

    def test_describe_shows_the_ordinal_label_and_whether_the_plugin_can_build_it(self):
        folder = publishing.publish_rig(self.asset, "body", data={"pluginVersion": "0.12", "label": "pre-playtest"}, user="a")
        publish_id = os.path.basename(folder)
        shown = publishes.describe(self.asset, "rig", "body", publish_id, plugin_version="0.9")
        self.assertEqual((shown["display"], shown["user"], shown["pluginVersion"]), ("v1 pre-playtest", "a", "0.12"))
        self.assertFalse(shown["canBuild"], "0.9 is older than 0.12: compared as numbers, not text")
        self.assertTrue(publishes.describe(self.asset, "rig", "body", publish_id, plugin_version="0.12")["canBuild"])
        self.assertIsNone(publishes.describe(self.asset, "rig", "body", publish_id)["canBuild"])


class BuildSources(TempRoot):
    """Where a build reads its files: the working files or a publish folder (RigModules D81)."""

    def setUp(self):
        super().setUp()
        self.asset = self.create(skeletons=["default"], rigs=["body"], looks=["winter"])
        self.write(self.asset.path("skeleton", "default"), json.dumps(BASE))
        self.write(self.asset.path("template", "body"), json.dumps({"rigName": "body", "marker": "published"}))
        self.write(self.asset.path("markers"), json.dumps({"formatVersion": 1, "markers": []}))
        self.write(self.asset.path("model", "winter"), "model")
        self.write(os.path.join(self.asset.path("weights", "winter"), "body_geo.json"), "{}")
        self.rig_folder = publishing.publish_rig(self.asset, "body", user="a")
        self.look_folder = publishing.publish_look(self.asset, "winter", user="a")
        self.rig_id, self.look_id = os.path.basename(self.rig_folder), os.path.basename(self.look_folder)

    def sources(self, **kwargs):
        from bmaya.core.asset.sources import Sources
        return Sources.of(self.asset, "body", look="winter", **kwargs)

    def test_without_a_publish_every_path_is_the_working_file(self):
        sources = self.sources()
        for file_type, owner in (("template", "body"), ("skeleton", "default"), ("markers", None), ("model", "winter"),
                                 ("weights", "winter")):
            self.assertEqual(sources.path(file_type, owner), self.asset.path(file_type, owner))

    def test_a_publish_reads_its_own_copies_and_a_look_publish_is_separate(self):
        sources = self.sources(publish="latest")
        self.assertEqual(sources.rig_publish, self.rig_id)
        self.assertEqual(sources.path("template", "body"), os.path.join(self.rig_folder, "template.json"))
        self.assertEqual(sources.path("skeleton", "default"), os.path.join(self.rig_folder, "skeleton.json"))
        self.assertEqual(sources.path("markers"), os.path.join(self.rig_folder, "markers.json"))
        self.assertEqual(sources.path("weights", "winter"), self.asset.path("weights", "winter"),
                         "a rig publish does not imply a look publish")
        both = self.sources(publish=self.rig_id, look_publish="latest")
        self.assertEqual(both.path("weights", "winter"), os.path.join(self.look_folder, "weights"))
        self.assertEqual(both.path("model", "winter"),
                         os.path.join(self.look_folder, "model", os.path.basename(self.asset.path("model", "winter"))))
        self.assertTrue(both.file_exists("model", "winter"))

    def test_the_working_files_changing_after_a_publish_does_not_change_what_it_reads(self):
        self.write(self.asset.path("template", "body"), json.dumps({"rigName": "body", "marker": "edited"}))
        os.remove(self.asset.path("markers"))
        sources = self.sources(publish="latest")
        with open(sources.path("template", "body"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["marker"], "published")
        self.assertTrue(sources.file_exists("markers"))

    def test_a_publish_without_markers_does_not_fall_back_to_the_working_file(self):
        os.remove(os.path.join(self.rig_folder, "markers.json"))
        self.assertFalse(self.sources(publish="latest").file_exists("markers"))

    def test_the_records_come_from_the_publish(self):
        self.write(self.asset.path("riginfo", "body"), json.dumps({"formatVersion": 1, "skeleton": "other"}))
        sources = self.sources(publish="latest")
        self.assertEqual(sources.skeleton_of()[1], "default")
        self.assertEqual(self.sources().skeleton_of()[1], "other")
        self.assertTrue(sources.look_fits())
        self.assertFalse(self.sources().look_fits(), "the working rig is now on another skeleton than the look")

    def test_a_publish_with_nothing_to_apply_it_to_is_an_error(self):
        from bmaya.core.asset.sources import Sources
        with self.assertRaisesRegex(AssetError, "without a look"):
            Sources.of(self.asset, "body", look_publish="latest")
        with self.assertRaisesRegex(AssetError, "no publish"):
            Sources.of(self.asset, "body", publish="20200101T000000Z_x")


if __name__ == "__main__":
    unittest.main()
