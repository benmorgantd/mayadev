"""Guide presets (RigModules D93): guides files that a user places under another guide, found in two kinds of folder.

A shipped preset is in a folder on RIGMODULES_GUIDES (set by RigModules.mod, the repo's content/guides folder). It is
read-only here. A user preset is in the project's own folder, <project>/presets/rigging/guides, so it travels with the
project's other content and never touches the RigModules repo. Saving a preset writes a file there and stops.

Maya-free: it lists and names files. Making a preset from selected guides is bmaya.maya.assettools.save_guide_preset.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

SHIPPED_ENV = "RIGMODULES_GUIDES"
USER_FOLDER = os.path.join("presets", "rigging", "guides")
SHIPPED = "shipped"
USER = "user"
NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_ -]*$")


class PresetError(RuntimeError):
    """A preset name or file that can't be used."""


@dataclass(frozen=True)
class Preset:
    name: str
    source: str   # SHIPPED or USER
    path: str


def user_folder(project_root: str) -> str:
    """Where the project's own presets are. It is made when the first preset is saved."""
    return os.path.join(project_root, USER_FOLDER)


def shipped_folders() -> list[str]:
    return [folder for folder in os.environ.get(SHIPPED_ENV, "").split(os.pathsep) if folder]


def _in_folder(folder: str, source: str) -> list[Preset]:
    if not os.path.isdir(folder):
        return []
    return [Preset(os.path.splitext(entry)[0], source, os.path.join(folder, entry)) for entry in sorted(os.listdir(folder))
            if entry.lower().endswith(".json") and os.path.isfile(os.path.join(folder, entry))]


def list_presets(project_root: str | None) -> list[Preset]:
    """Every preset: the shipped ones, then the user's. A name in both shows twice, each with its source, so a user preset
    is a copy and never hides a shipped one."""
    presets = [preset for folder in shipped_folders() for preset in _in_folder(folder, SHIPPED)]
    if project_root:
        presets += _in_folder(user_folder(project_root), USER)
    return presets


def require_name(name: str) -> str:
    if not NAME.match(name or ""):
        raise PresetError(f"{name!r} is not a preset name: start with a letter, then letters, digits, spaces, '_' and '-'.")
    return name


def user_path(project_root: str, name: str) -> str:
    """The file a user preset of this name lives in. Raises for a bad name."""
    return os.path.join(user_folder(project_root), require_name(name) + ".json")


def delete_user_preset(preset: Preset) -> None:
    """Deletes a user preset's file. A shipped preset is read-only: raises."""
    if preset.source != USER:
        raise PresetError(f"The preset {preset.name!r} is shipped with RigModules, so it can't be deleted here.")
    os.remove(preset.path)


def rename_user_preset(project_root: str, preset: Preset, new_name: str) -> Preset:
    """Renames a user preset's file. Raises for a shipped preset, a bad name, or a name already taken."""
    if preset.source != USER:
        raise PresetError(f"The preset {preset.name!r} is shipped with RigModules, so it can't be renamed here.")
    target = user_path(project_root, new_name)
    if os.path.exists(target):
        raise PresetError(f"There is already a user preset named {new_name!r}.")
    os.rename(preset.path, target)
    return Preset(new_name, USER, target)
