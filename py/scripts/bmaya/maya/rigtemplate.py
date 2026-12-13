"""The Rig Template Editor's link to Maya: the active rig."""

from __future__ import annotations

import bmaya.core.rigtemplate.source
import bmaya.maya.activerig


def _active_rig() -> tuple[str, str] | None:
    try:
        rig = bmaya.maya.activerig.get_active_rig()
    except RuntimeError:
        return None
    return (rig.asset_id, rig.rig_name) if rig.asset_id and rig.rig_name else None


def make_source() -> bmaya.core.rigtemplate.source.AssetSource:
    return bmaya.core.rigtemplate.source.AssetSource(active_rig=_active_rig)
