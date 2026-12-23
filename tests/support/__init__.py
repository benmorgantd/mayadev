"""What the tests share. A test file puts the tests folder on sys.path and imports from here; importing it also puts
py/scripts on the path.

- mayaenv: standalone Maya, the QApplication and the RigModules plugin in a mayapy test.
- rigs: rig templates, skeletons and built rigs.
- projects: temporary folders and a temporary projects root.
- guicheck: the manual checks in a GUI Maya (tests/gui).
"""

import os
import sys

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(TESTS)
SCRIPTS = os.path.join(REPO, "py", "scripts")
TOOLS = os.path.join(REPO, "toolsets")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
