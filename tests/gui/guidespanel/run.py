"""Runs check.py, the Guides tab docked in a GUI Maya, and reports its log. A manual check: it opens Maya.

Needs RIGMODULES_PLUGIN (a RigModules.mll with setRigGuidePlacement, copied here so a build isn't locked) and RIGMODULES_PYTHON
(RigModules' python folder, which holds rigmodules and mayalaunch). Writes screenshots of the window to GUIDES_PANEL_SHOTS
(default: a folder named guidespanel_shots in the temp folder). Exits 1 on a failed check, an exception, or a Maya that never
finished.
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MAYADEV = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
TIMEOUT = 240


def main() -> int:
    plugin = os.environ.get("RIGMODULES_PLUGIN", "")
    python_folder = os.environ.get("RIGMODULES_PYTHON", "")
    if not os.path.isfile(plugin) or not os.path.isdir(python_folder):
        print("Set RIGMODULES_PLUGIN to a RigModules.mll and RIGMODULES_PYTHON to RigModules' python folder.")
        return 2
    sys.path.insert(0, python_folder)
    import mayalaunch.gui
    import mayalaunch.process

    shots = os.environ.get("GUIDES_PANEL_SHOTS") or os.path.join(tempfile.gettempdir(), "guidespanel_shots")
    os.makedirs(shots, exist_ok=True)
    work = tempfile.mkdtemp(prefix="guides_panel_gui_")
    try:
        plugin_copy = os.path.join(work, "RigModules.mll")
        shutil.copy(plugin, plugin_copy)
        log = os.path.join(work, "check.log")
        env = mayalaunch.process.child_environment(extra={
            "BMAYA_USAGE_TRACKING": "0",   # a test run is not usage (bmaya.core.usage)
            "GP_LOG": log,
            "GP_WORK": work.replace("\\", "/"),
            "GP_SHOTS": shots.replace("\\", "/"),
            "GP_PLUGIN": plugin_copy.replace("\\", "/"),
            "RIGGING_PROJECT_DIR": os.path.join(work, "projects"),
            "BMAYA_VERSIONS_DIR": os.path.join(work, "local_versions"),
            "PYTHONPATH": os.pathsep.join([os.path.join(MAYADEV, "py", "scripts"), python_folder]),
        })
        result = mayalaunch.gui.run_gui(os.path.join(HERE, "check.py"), env=env, timeout=TIMEOUT)
        text = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
        print(text or "no log: Maya did not run the script")
        failed = "FAIL" in text or "EXCEPTION" in text or "finished" not in text or not result.ok
        print("FAILED" if failed else "OK", f"(exit {result.exit_code}, timed out {result.timed_out}); screenshots in {shots}")
        return 1 if failed else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
