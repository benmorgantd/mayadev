"""The view-model for loading a published rig and look: the publishes of one rig and the looks it can wear, and the
call that builds them (RigModules design/published-builds.md, D81).

No Qt. A view connects to changed and reads rig_publishes, looks, look_publishes, blocked and the chosen ids. It
points the model at a rig with set_target, and the model never follows the scene or the Asset Editor by itself.

A rig publish and a look publish are chosen separately, because they are published separately: loading a rig
publish never implies a look publish. The newest of each is chosen when a target is set. "No look" builds the rig
bare. A publish made with a newer plugin than the open one is listed but not loadable, and says why.
"""

from __future__ import annotations

import dataclasses

import maya.cmds as cmds
import rigmodules.query

import bmaya.core.asset
import bmaya.core.asset.assetid
import bmaya.core.asset.catalog
import bmaya.core.asset.publishes
import bmaya.core.log
import bmaya.core.observable
import bmaya.maya.assettools

NO_LOOK = ""   # the look choice that builds the rig with no look


@dataclasses.dataclass(frozen=True)
class PublishChoice:
    """One publish in a dropdown: its id, the text shown ("v3 final, bmorgan, 2026-11-08 14:20"), whether the open
    plugin can build it, and why not when it can't."""

    id: str
    text: str
    can_build: bool
    why_not: str = ""


@dataclasses.dataclass(frozen=True)
class LookChoice:
    """One look publish in the look dropdown. look is the look's name, "" for no look, and publish the id."""

    look: str
    publish: str
    text: str
    can_build: bool
    why_not: str = ""


def _choice(asset: bmaya.core.asset.Asset, kind: str, name: str, publish_id: str, plugin_version: str | None) -> dict:
    return bmaya.core.asset.publishes.describe(asset, kind, name, publish_id, plugin_version)


def _text(described: dict, prefix: str = "") -> str:
    when = described["time"].strftime("%Y-%m-%d %H:%M")
    return f"{prefix}{described['display']}  ({described['user']}, {when})"


def _why_not(described: dict) -> str:
    if described["canBuild"] is False:
        return f"Made with RigModules {described['pluginVersion']}, newer than the open plugin."
    return ""


class PublishedLoadModel:
    """State and commands for loading a published rig and look.

    target is the asset id, the rig and the look the view points at. The look is only the one chosen first: every
    look the rig can wear that has a publish is listed. changed emits with no arguments after any change."""

    def __init__(self) -> None:
        self.changed = bmaya.core.observable.Event()
        self.asset_id: str | None = None
        self.rig: str | None = None
        self.look: str | None = None
        self.rig_publishes: list[PublishChoice] = []    # newest first
        self.looks: list[LookChoice] = []               # the "No look" choice first, then each look's publishes
        self.rig_publish: str | None = None
        self.look_choice: LookChoice | None = None
        self.message = ""

    # ---- reading ---------------------------------------------------------------------------

    def set_target(self, asset_id: str | None, rig: str | None, look: str | None = None, force: bool = False) -> None:
        """Points the model at a rig of an asset and reads its publishes. The newest rig publish is chosen, and the
        newest publish of look when it has one. A target it can't read leaves empty lists and a message. The same
        target again reads nothing unless force is set, so a view may call it on every reload."""
        target = (asset_id, rig, look)
        if target == (self.asset_id, self.rig, self.look) and not force:
            return
        self.asset_id, self.rig, self.look = target
        self.refresh()

    def refresh(self) -> None:
        """Reads the publishes on disk again, keeping the chosen ones that still exist."""
        previous_rig, previous_look = self.rig_publish, self.look_choice
        self.rig_publishes, self.looks, self.message = [], [], ""
        self.rig_publish, self.look_choice = None, None
        if self.asset_id is None or self.rig is None:
            self.message = "Pick an asset and a rig."
            self.changed.emit()
            return
        try:
            asset = bmaya.maya.assettools.require_asset(self.asset_id)
            plugin = bmaya.maya.assettools.open_plugin_version()
            self.rig_publishes = self._rig_choices(asset, plugin)
            self.looks = self._look_choices(asset, plugin)
        except (bmaya.core.asset.AssetError, bmaya.core.asset.ProjectError, OSError, ValueError) as error:
            bmaya.core.log.warning(f"The publishes of {self.asset_id} could not be read: {error}")
            self.rig_publishes, self.looks, self.message = [], [], str(error)
            self.changed.emit()
            return
        if not self.rig_publishes:
            self.message = f"The rig {self.rig!r} of {self.asset_id} has no publish. Publish Rig makes one."
        self.rig_publish = self._keep(previous_rig, [choice.id for choice in self.rig_publishes])
        self.look_choice = self._pick_look(previous_look)
        self.changed.emit()

    def _rig_choices(self, asset: bmaya.core.asset.Asset, plugin: str | None) -> list[PublishChoice]:
        choices = []
        for publish_id in reversed(bmaya.core.asset.publishes.list_ids(asset, bmaya.core.asset.publishes.RIG, self.rig)):
            described = _choice(asset, bmaya.core.asset.publishes.RIG, self.rig, publish_id, plugin)
            choices.append(PublishChoice(publish_id, _text(described), described["canBuild"] is not False,
                                         _why_not(described)))
        return choices

    def _look_choices(self, asset: bmaya.core.asset.Asset, plugin: str | None) -> list[LookChoice]:
        choices = [LookChoice(NO_LOOK, "", "No look", True)]
        for look in bmaya.maya.assettools.get_rig_looks(asset, self.rig):
            for publish_id in reversed(bmaya.core.asset.publishes.list_ids(asset, bmaya.core.asset.publishes.LOOK, look)):
                described = _choice(asset, bmaya.core.asset.publishes.LOOK, look, publish_id, plugin)
                choices.append(LookChoice(look, publish_id, _text(described, f"{look}  "),
                                          described["canBuild"] is not False, _why_not(described)))
        return choices

    @staticmethod
    def _keep(previous: str | None, ids: list[str]) -> str | None:
        """The earlier choice when it still exists, else the newest (the first, as the lists are newest first)."""
        if previous in ids:
            return previous
        return ids[0] if ids else None

    def _pick_look(self, previous: LookChoice | None) -> LookChoice | None:
        if previous is not None and previous in self.looks:
            return previous
        for choice in self.looks:   # the target's own look first: its newest publish
            if choice.look and choice.look == self.look:
                return choice
        return self.looks[0] if self.looks else None

    # ---- choosing --------------------------------------------------------------------------

    def choose_rig_publish(self, publish_id: str) -> None:
        if publish_id not in [choice.id for choice in self.rig_publishes]:
            raise bmaya.core.asset.AssetError(f"The rig {self.rig!r} has no publish {publish_id!r} to choose.")
        self.rig_publish = publish_id
        self.changed.emit()

    def choose_look(self, look: str, publish_id: str = "") -> None:
        choice = next((choice for choice in self.looks if choice.look == look and choice.publish == publish_id), None)
        if choice is None:
            raise bmaya.core.asset.AssetError(f"There is no look publish {look!r} {publish_id!r} to choose.")
        self.look_choice = choice
        self.changed.emit()

    # ---- loading ---------------------------------------------------------------------------

    @property
    def blocked(self) -> str:
        """Why Load can't run, or "". The first problem found: no rig publish, a publish the open plugin is too old for."""
        if self.rig_publish is None:
            return self.message or "There is no rig publish to load."
        rig = next(choice for choice in self.rig_publishes if choice.id == self.rig_publish)
        if not rig.can_build:
            return rig.why_not
        if self.look_choice is not None and not self.look_choice.can_build:
            return self.look_choice.why_not
        return ""

    def default_namespace(self) -> str:
        """The namespace a published rig builds into: the rig's usual one, or that with the publish's ordinal ("hero_main_v3")
        when it is taken, so a published rig can sit beside the working one it came from."""
        asset = bmaya.maya.assettools.require_asset(self.asset_id)
        usual = f"{asset.name}_{self.rig}"
        if not _namespace_has_rig(usual):
            return usual
        ordinal = bmaya.core.asset.publishes.ordinal(asset, bmaya.core.asset.publishes.RIG, self.rig, self.rig_publish)
        return f"{usual}_v{ordinal}"

    def load(self, namespace: str | None = None) -> str:
        """Builds the chosen rig publish wearing the chosen look publish, selects its rig root and returns it. Raises
        RuntimeError or AssetError for what blocked says, or what the build refuses."""
        blocked = self.blocked
        if blocked:
            raise RuntimeError(blocked)
        choice = self.look_choice
        look = choice.look or None if choice is not None else None
        look_publish = choice.publish or None if choice is not None else None
        rig_root = bmaya.maya.assettools.build_rig(
            self.asset_id, self.rig, look, namespace or self.default_namespace(),
            publish=self.rig_publish, look_publish=look_publish)
        cmds.select(rig_root, replace=True)
        return rig_root


def _namespace_has_rig(namespace: str) -> bool:
    return bool(rigmodules.query.get_rigs(namespace))


class LoadPublishedSession:
    """The Load Published Rig window's state: an asset and one of its rigs, over a PublishedLoadModel that follows
    them. The Asset Editor and the active rig panel have their own asset and rig, so they use the model alone."""

    def __init__(self) -> None:
        self.changed = bmaya.core.observable.Event()
        self.model = PublishedLoadModel()
        self.asset_ids: list[str] = []
        self.rigs: list[str] = []
        self.asset_id: str | None = None
        self.rig: str | None = None
        self.refresh()

    def refresh(self) -> None:
        """Lists the assets again, and the chosen asset's rigs and publishes."""
        try:
            self.asset_ids = bmaya.core.asset.catalog.asset_ids()
        except bmaya.core.asset.ProjectError as error:
            bmaya.core.log.warning(str(error))
            self.asset_ids = []
        self.set_asset(self.asset_id, keep_rig=True, force=True)

    def set_asset(self, asset_id: str | None, keep_rig: bool = False, force: bool = False) -> None:
        """Works on another asset and its first rig, or keeps the rig when it is still one. Raises AssetIdError for an
        invalid id."""
        if asset_id is not None:
            asset_id = bmaya.core.asset.assetid.check(asset_id)
        self.asset_id = asset_id
        try:
            self.rigs = bmaya.core.asset.Asset(asset_id).rigs if asset_id else []
        except (bmaya.core.asset.ProjectError, OSError):
            self.rigs = []
        if not (keep_rig and self.rig in self.rigs):
            self.rig = self.rigs[0] if self.rigs else None
        self.model.set_target(self.asset_id, self.rig, force=force)
        self.changed.emit()

    def set_rig(self, rig: str | None) -> None:
        if rig is not None and rig not in self.rigs:
            raise bmaya.core.asset.AssetError(f"{self.asset_id} has no rig {rig!r}. It has: {', '.join(self.rigs) or 'none'}.")
        self.rig = rig
        self.model.set_target(self.asset_id, rig)
        self.changed.emit()
