"""The manual checks in a GUI Maya (tests/gui). Each folder has run.py, run with plain Python, and check.py, which
run.py starts in Maya through mayalaunch.run_gui.

run.py calls run(). check.py logs ok / FAIL lines with check(), and ends with start(steps, checks).
"""

import os
import shutil
import sys
import tempfile
import traceback

from support import SCRIPTS, TESTS
from support.rigs import write_json

TIMEOUT = 240
_IDLE = {"passes": 0}


# run.py's side

def run(folder, prefix, templates=None, shots=None):
    """Runs folder's check.py in a GUI Maya and reports its log. Returns the exit code: 1 on a failed check, an
    exception, or a Maya that never finished, 2 when the plugin or RigModules' python folder is not set.

    Args:
        folder: the folder of run.py and check.py.
        prefix: of the temporary work folder.
        templates: rig templates by name, written to the work folder. check.py reads one with template_path(name).
        shots: (environment variable, default folder name in the temp folder) for screenshots, or None.
    """
    plugin = os.environ.get("RIGMODULES_PLUGIN", "")
    python_folder = os.environ.get("RIGMODULES_PYTHON", "")
    if not os.path.isfile(plugin) or not os.path.isdir(python_folder):
        print("Set RIGMODULES_PLUGIN to a RigModules.mll and RIGMODULES_PYTHON to RigModules' python folder.")
        return 2
    sys.path.insert(0, python_folder)
    import mayalaunch.gui
    import mayalaunch.process

    shots_folder = ""
    if shots:
        shots_folder = os.environ.get(shots[0]) or os.path.join(tempfile.gettempdir(), shots[1])
        os.makedirs(shots_folder, exist_ok=True)
    work = tempfile.mkdtemp(prefix=prefix)
    try:
        for name, data in (templates or {}).items():
            write_json(os.path.join(work, name + ".json"), data)
        plugin_copy = os.path.join(work, "RigModules.mll")
        shutil.copy(plugin, plugin_copy)
        log_path = os.path.join(work, "check.log")
        env = mayalaunch.process.child_environment(extra={
            "BMAYA_USAGE_TRACKING": "0",   # a test run is not usage (bmaya.core.usage)
            "GUICHECK_LOG": log_path,
            "GUICHECK_WORK": work.replace("\\", "/"),
            "GUICHECK_SHOTS": shots_folder.replace("\\", "/"),
            "GUICHECK_PLUGIN": plugin_copy.replace("\\", "/"),
            "RIGGING_PROJECT_DIR": os.path.join(work, "projects"),
            "BMAYA_VERSIONS_DIR": os.path.join(work, "local_versions"),
            "PYTHONPATH": os.pathsep.join([SCRIPTS, python_folder, TESTS]),
        })
        result = mayalaunch.gui.run_gui(os.path.join(folder, "check.py"), env=env, timeout=TIMEOUT)
        text = open(log_path, encoding="utf-8").read() if os.path.exists(log_path) else ""
        print(text or "no log: Maya did not run the script")
        failed = "FAIL" in text or "EXCEPTION" in text or "finished" not in text or not result.ok
        where = f"; screenshots in {shots_folder}" if shots else ""
        print("FAILED" if failed else "OK", f"(exit {result.exit_code}, timed out {result.timed_out}){where}")
        return 1 if failed else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


# check.py's side, in Maya

def log(message):
    with open(os.environ["GUICHECK_LOG"], "a", encoding="utf-8") as handle:
        handle.write(str(message) + "\n")


def check(condition, message):
    log(("ok   " if condition else "FAIL ") + message)
    return condition


def template_path(name):
    return os.environ["GUICHECK_WORK"] + "/" + name + ".json"


def pump(milliseconds=400):
    """Runs Qt's events for a while."""
    from PySide6 import QtCore
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(milliseconds, loop.quit)
    loop.exec()


def shot(window, name):
    window.grab().save(os.path.join(os.environ["GUICHECK_SHOTS"], name + ".png"))


def start(steps, checks):
    """Runs steps() once Maya is idle, and checks() two idle passes after it, then quits Maya. steps() sets up and opens
    the window under test; its deferred work, such as the dock's restore, has run by checks()."""
    import maya.cmds as cmds
    import maya.utils

    def finish():
        log("finished")
        cmds.quit(force=True)

    def rest():
        if not _IDLE["passes"]:
            _IDLE["passes"] = 1
            maya.utils.executeDeferred(rest)   # one more idle pass: the dock's deferred restore has run by the next
            return
        try:
            checks()
        except Exception:
            log("EXCEPTION " + traceback.format_exc())
        finally:
            finish()

    def run_steps():
        try:
            steps()
            maya.utils.executeDeferred(rest)   # queued after the dock's own deferred restore, as after a menu click
        except Exception:
            log("EXCEPTION " + traceback.format_exc())
            finish()

    maya.utils.executeDeferred(run_steps)
