"""Runs check.py, the Asset Editor docked in a GUI Maya, and reports its log. A manual check: it opens Maya.

Needs RIGMODULES_PLUGIN (a RigModules.mll, copied here so a build isn't locked) and RIGMODULES_PYTHON (RigModules'
python folder, which holds rigmodules and mayalaunch). Writes screenshots of the window to ASSET_EDITOR_SHOTS (default:
a folder named asseteditor_shots in the temp folder). Exits 1 on a failed check, an exception, or a Maya that never finished.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from support import guicheck, rigs  # noqa: E402

TEMPLATES = {"template": rigs.spine_template("EditorGui")}


if __name__ == "__main__":
    sys.exit(guicheck.run(HERE, "asset_editor_gui_", TEMPLATES, shots=("ASSET_EDITOR_SHOTS", "asseteditor_shots")))
