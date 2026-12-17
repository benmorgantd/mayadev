"""Where the Rig Template Editor finds a rig's template: the assets under the projects root, their rigs, and the template file of
one (`rigs/{rig}/template.json`). The active rig comes from a callable the Maya side supplies, so this file needs no Maya."""

from __future__ import annotations

from typing import Callable

import bmaya.core.asset
import bmaya.core.asset.catalog


class AssetSource:
    def __init__(self, active_rig: Callable[[], tuple[str, str] | None] | None = None,
                 build_rig: Callable[[str, str], str] | None = None) -> None:
        self._active_rig = active_rig
        self._build_rig = build_rig

    def asset_ids(self) -> list[str]:
        try:
            return bmaya.core.asset.catalog.asset_ids()
        except bmaya.core.asset.ProjectError:
            return []

    def rigs(self, asset_id: str) -> list[str]:
        try:
            return list(bmaya.core.asset.Asset(asset_id).rigs)
        except (bmaya.core.asset.AssetError, bmaya.core.asset.ProjectError, bmaya.core.asset.AssetIdError):
            return []

    def template_path(self, asset_id: str, rig: str) -> str:
        return bmaya.core.asset.Asset(asset_id).path("template", rig)

    def active_rig(self) -> tuple[str, str] | None:
        """(asset id, rig name) of the active rig, or None."""
        return self._active_rig() if self._active_rig else None

    def can_build(self) -> bool:
        return self._build_rig is not None

    def build_rig(self, asset_id: str, rig: str) -> str:
        """Builds the rig of the asset from its saved files in the open scene and returns its rig root. Raises what the build raises."""
        if self._build_rig is None:
            raise RuntimeError("There is no Maya to build the rig in.")
        return self._build_rig(asset_id, rig)
