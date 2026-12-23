"""Temporary folders for a test case, removed when it ends, so a test never touches real assets or the machine's
version copies."""

import os
import shutil
import tempfile
import typing
from unittest import mock


class TempProjects(typing.NamedTuple):
    temp: str       # the temporary folder, for whatever else the test writes
    root: str       # the projects root inside it (RIGGING_PROJECT_DIR)
    versions: str   # the local versions folder (BMAYA_VERSIONS_DIR)
    project: object


def temp_dir(case, prefix):
    """A new temporary folder."""
    folder = tempfile.mkdtemp(prefix=prefix)
    case.addCleanup(shutil.rmtree, folder, True)
    return folder


def temp_projects(case, prefix, project=("shooter", "main"), root_env=True):
    """Points the projects root and the local versions folder into a new temporary folder, and creates one project.

    With root_env False, RIGGING_PROJECT_DIR is left alone, for tests that pass the root to what they call: code that fell back to the
    environment would then not find the temporary projects.
    """
    from bmaya.core.asset import Project

    temp = temp_dir(case, prefix)
    root = os.path.join(temp, "projects")
    versions = os.path.join(temp, "local_versions")
    environ = {"BMAYA_VERSIONS_DIR": versions}
    if root_env:
        environ["RIGGING_PROJECT_DIR"] = root
    patcher = mock.patch.dict(os.environ, environ)
    patcher.start()
    case.addCleanup(patcher.stop)
    return TempProjects(temp, root, versions, Project.create(os.path.join(root, *project)))
