"""Loads the RigModules plugin into the mayapy that runs a test. The Rig Template Editor reads its module, constraint and port lists from
the plugin (`bmaya.core.rigtemplate.schema`), so the tests of it need the plugin and skip without one.

The plugin is `RIGMODULES_PLUGIN` (a path to a `RigModules.mll`, `docs/setup.md`), or the name `RigModules` when it is on MAYA_PLUG_IN_PATH.
"""

import os
import unittest

_STATE = {"loaded": False}


def load() -> None:
    """Starts Maya standalone once, loads the plugin and makes the schema read it. Skips the test module when it cannot."""
    if not _STATE["loaded"]:
        try:
            import maya.cmds as cmds
            import maya.standalone
        except ImportError:
            raise unittest.SkipTest("needs mayapy")
        try:
            maya.standalone.initialize(name="python")
        except RuntimeError:
            pass   # already running
        try:
            cmds.loadPlugin(os.environ.get("RIGMODULES_PLUGIN", "RigModules"), quiet=True)
        except RuntimeError as error:
            raise unittest.SkipTest(f"needs the RigModules plugin (set RIGMODULES_PLUGIN to a RigModules.mll): {error}")
        _STATE["loaded"] = True
    import bmaya.maya.rigtemplate   # hands the plugin's commands to the schema
    from bmaya.core.rigtemplate import schema
    bmaya.maya.rigtemplate.connect_schema()
    schema.reset()
