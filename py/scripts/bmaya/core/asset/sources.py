"""Where a build reads its files: the asset's working files, or a publish folder (RigModules D81).

    sources = Sources.of(asset, rig="body", publish="latest", look="winter", look_publish=None)
    sources.path("template", "body")     # rigs/body/publish/20261108T142012Z_bmorgan/template.json
    sources.path("weights", "winter")    # looks/winter/weights, the working files, since no look publish was named

A build asks a Sources for every path instead of asking the Asset, so a build from a publish never reads a working file
of the rig or look it was told to take from a publish. The skeleton of a rig that uses another asset's skeleton is
copied into the rig's publish, so that file is read from the publish too.
"""

from __future__ import annotations

import os

from . import publishes
from .asset import Asset, AssetError
from .publishing import MARKERS_FILE, SKELETON_FILE
from .records import LookRecord, RigRecord, read_look, read_rig

# The name each file type has in a rig publish, and in a look publish. Matches publishing.rig_inputs and look_inputs.
RIG_FILES = {"skeleton": SKELETON_FILE, "template": "template.json", "riginfo": "rig.json", "shapes": "shapes.json",
             "postops": "postops.py", "markers": MARKERS_FILE}
LOOK_FILES = {"lookinfo": "look.json", "weights": "weights", "textures": "textures", "shaders": "shaders"}
LOOK_MODEL = "model"   # the model file's folder in a look publish


class Sources:
    """The folders a build reads. A rig and a look are published separately, so each is taken from a publish or from
    the working files on its own: a rig publish never implies a look publish (RigModules D54)."""

    def __init__(self, asset: Asset, rig: str | None = None, rig_publish: str | None = None, look: str | None = None,
                 look_publish: str | None = None):
        """rig_publish and look_publish are publish ids, already resolved: use Sources.of to resolve "latest"."""
        self.asset = asset
        self.rig = rig
        self.rig_publish = rig_publish
        self.look = look
        self.look_publish = look_publish
        self._rig_folder = publishes.folder_of(asset, publishes.RIG, rig, rig_publish) if rig_publish else None
        self._look_folder = publishes.folder_of(asset, publishes.LOOK, look, look_publish) if look_publish else None

    @classmethod
    def of(cls, asset: Asset, rig: str | None = None, publish: str | None = None, look: str | None = None,
           look_publish: str | None = None) -> "Sources":
        """Resolves "latest" and checks the ids. publish needs a rig and look_publish needs a look: a publish with
        nothing to apply it to is an error and not ignored."""
        if publish is not None and rig is None:
            raise AssetError("A rig publish was named without a rig.")
        if look_publish is not None and look is None:
            raise AssetError("look_publish was named without a look.")
        return cls(asset, rig, publishes.resolve(asset, publishes.RIG, rig, publish) if publish is not None else None,
                   look, publishes.resolve(asset, publishes.LOOK, look, look_publish) if look_publish is not None else None)

    def with_look(self, look: str, look_publish: str | None) -> "Sources":
        """The same rig source, with a look taken from look_publish (an id or "latest") or from the working files."""
        return Sources.of(self.asset, self.rig, self.rig_publish, look, look_publish)

    def path(self, file_type: str, owner: str | None = None) -> str:
        """Where the build reads a file type. Takes the same arguments as Asset.path."""
        if self._rig_folder and file_type in RIG_FILES:
            return os.path.join(self._rig_folder, RIG_FILES[file_type])
        if file_type == "skeleton" and self.rig:
            # The rig's skeleton may belong to another asset, and its working file is there.
            skeleton_asset, name = self.skeleton_of()
            return skeleton_asset.path("skeleton", owner or name)
        if self._look_folder:
            if file_type in LOOK_FILES:
                return os.path.join(self._look_folder, LOOK_FILES[file_type])
            if file_type == "model":
                return os.path.join(self._look_folder, LOOK_MODEL, os.path.basename(self.asset.path("model", owner)))
        return self.asset.path(file_type, owner)

    def file_exists(self, file_type: str, owner: str | None = None) -> bool:
        return os.path.exists(self.path(file_type, owner))

    def rig_record(self) -> RigRecord:
        """The rig's rig.json from the publish, or the working one."""
        if not self._rig_folder:
            return self.asset.rig(self.rig)
        path = self.path("riginfo")
        if not os.path.isfile(path):
            raise AssetError(f"The publish {self.rig_publish} of the rig {self.rig!r} of {self.asset.id} has no rig.json.")
        return read_rig(path)

    def look_record(self) -> LookRecord:
        """The look's look.json from the publish, or the working one."""
        if not self._look_folder:
            return self.asset.look(self.look)
        path = self.path("lookinfo")
        if not os.path.isfile(path):
            raise AssetError(f"The publish {self.look_publish} of the look {self.look!r} of {self.asset.id} has no look.json.")
        return read_look(path)

    def skeleton_of(self) -> tuple[Asset, str]:
        """The skeleton the rig is built on, as the rig's record names it (the publish's, when it was published)."""
        return self.asset.resolve_skeleton(self.rig_record().skeleton)

    def look_fits(self) -> bool:
        """Whether the rig can wear the look, from the records the build reads: the look names the rig's skeleton."""
        wanted = self._key(self.rig_record().skeleton)
        return any(self._key(reference) == wanted for reference in self.look_record().skeletons)

    def _key(self, reference) -> tuple[str, str]:
        return reference.asset or self.asset.id, reference.name
