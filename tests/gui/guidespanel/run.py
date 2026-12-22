"""Runs check.py, the Guides tab docked in a GUI Maya, and reports its log. A manual check: it opens Maya.

Needs RIGMODULES_PLUGIN (a RigModules.mll with setRigGuidePlacement, copied here so a build isn't locked) and RIGMODULES_PYTHON
(RigModules' python folder, which holds rigmodules and mayalaunch). Writes screenshots of the window to GUIDES_PANEL_SHOTS
(default: a folder named guidespanel_shots in the temp folder). Exits 1 on a failed check, an exception, or a Maya that never
finished.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from support import guicheck  # noqa: E402


if __name__ == "__main__":
    sys.exit(guicheck.run(HERE, "guides_panel_gui_", shots=("GUIDES_PANEL_SHOTS", "guidespanel_shots")))
