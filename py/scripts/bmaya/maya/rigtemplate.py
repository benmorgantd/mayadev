"""The Rig Template Editor's link to Maya: the active rig, and building a rig."""

from __future__ import annotations

import maya.cmds as cmds

import bmaya.core.rigtemplate.schema
import bmaya.core.rigtemplate.source
import bmaya.maya.activerig


def _schema_command(module_type: str | None = None, module_args: str | None = None) -> str:
    if module_type is None:
        return cmds.getRigTemplateSchema()
    return cmds.getRigTemplateSchema(moduleType=module_type, moduleArgs=module_args or "{}")


def _validate_command(template_text: str) -> str:
    return cmds.validateRigTemplate(template=template_text)


def connect_schema() -> None:
    """Hands the plugin's template commands to the schema, which is Maya-free. Importing this module does it."""
    bmaya.core.rigtemplate.schema.set_commands(_schema_command, _validate_command)


connect_schema()


def _active_rig() -> tuple[str, str] | None:
    try:
        rig = bmaya.maya.activerig.get_active_rig()
    except RuntimeError:
        return None
    return (rig.asset_id, rig.rig_name) if rig.asset_id and rig.rig_name else None


def _build_rig(asset_id: str, rig: str) -> str:
    """Builds the rig of the asset in the open scene (the asset's default look, when it has one) and selects its rig root."""
    import bmaya.maya.assettools   # here: it pulls in the whole asset layer

    rig_root = bmaya.maya.assettools.build_rig(asset_id, rig)
    cmds.select(rig_root, replace=True)
    return rig_root


def _new_scene() -> None:
    cmds.file(new=True, force=True)


def make_source() -> bmaya.core.rigtemplate.source.AssetSource:
    return bmaya.core.rigtemplate.source.AssetSource(active_rig=_active_rig, build_rig=_build_rig, new_scene=_new_scene)
