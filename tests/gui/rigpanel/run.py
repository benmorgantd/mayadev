"""Runs check.py, the active rig panel docked in a GUI Maya, and reports its log. A manual check: it opens Maya.

Needs RIGMODULES_PLUGIN (a RigModules.mll, copied here so a build isn't locked) and RIGMODULES_PYTHON (RigModules'
python folder, which holds rigmodules and mayalaunch). Exits 1 on a failed check, an exception, or a Maya that
never finished.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from support import guicheck, rigs  # noqa: E402

LIMB_TEMPLATE = {
    "rigVersion": 1, "rigTemplateName": "PanelGuiLimb", "rigName": "game", "rigAuthor": "tests",
    "rigModules": [
        {"moduleType": "TwoBoneIk", "name": "arm_00_L_MOD", "shapeType": "Box", "side": "Left",
         "moduleArgs": {"joints": [["Left", "upperArm"], ["Left", "lowerArm"], ["Left", "hand"]],
                        "controlName": "arm"},
         "parentStructure": {"start": "layout_00_M_MOD.end", "ik": "layout_00_M_MOD.end", "pole": "layout_00_M_MOD.end"}},
    ],
}
TEMPLATES = {"template": rigs.spine_arm_template("PanelGui"), "limb_template": LIMB_TEMPLATE}


if __name__ == "__main__":
    sys.exit(guicheck.run(HERE, "panel_gui_", TEMPLATES))
