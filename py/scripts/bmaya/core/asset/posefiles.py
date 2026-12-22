"""The pose solvers' files of an asset (RigModules D98): which file belongs to a solver and how it stands.

Plain Python with no Maya, no Qt. The Asset Editor's Poses row and the Pose Solvers editor both ask here, so the file a
solver uses and its state are worked out in one place.

A pose file is `*.rigposes.json` in the asset's `poses` folder (the `poses` file type), shared by the rigs of the asset.
Which file a solver uses, in this order:

    1. the `poseFile` of its entry in the rig's template (a path from the asset folder, as the template writes it)
    2. `<poses folder>/<solver name>.rigposes.json`, for a solver the template has no entry or `poseFile` for
    3. a solver the template mirrors (`"mirror": true`) is the other side's copy: it uses its source's file and is
       never written, because the file holds the source side and the mirror reflects it on read

The state is worked out each time from the files and the scene's solvers, and never stored.

    entries = template_solvers(template_path)
    report = assess(asset_folder, poses_folder, solvers, entries)      # solvers: SolverData, one per scene solver
    report.summary, report.has_problem, report.files                    # the Poses row's text, red or not, a line each
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
from collections.abc import Iterable, Sequence

SUFFIX = ".rigposes.json"
TOLERANCE = 1.0e-6   # two floats this close are the same number: a file is written with fewer digits than the scene holds

# The states of one solver's file.
NO_FILE = "noFile"          # no file and the template names none: nothing saved yet
MISSING = "missing"         # the template names a file that is not on disk: a build from this template fails
MATCHES = "matches"         # the file holds what the scene's solver holds
DIFFERS = "differs"         # the scene's solver was edited since the file was saved (or the file was edited since)
STALE = "stale"             # the file names drivers or targets the solver does not have
UNREADABLE = "unreadable"   # the file is not a pose file
MIRRORED = "mirrored"       # the solver is a template mirror copy: it uses its source's file and is not saved
PROBLEMS = (MISSING, STALE, UNREADABLE)

_SIDE = re.compile(r"_([LR])_")

STATE_TEXT = {NO_FILE: "not saved", MISSING: "file missing", MATCHES: "saved", DIFFERS: "scene differs", STALE: "file is stale",
              UNREADABLE: "file unreadable", MIRRORED: "mirrored"}


class PoseFileError(ValueError):
    """A file that is not a pose file."""


@dataclasses.dataclass(frozen=True)
class TemplateSolver:
    """What a rig template's `poseSolvers` entry says about a solver: its poseFile ('' for none) and whether it is mirrored."""

    name: str
    pose_file: str = ""
    mirror: bool = False


@dataclasses.dataclass(frozen=True)
class SolverData:
    """A solver of the scene, as the comparison needs it. node is what commands take (`hero_body:shoulderFix_00_L_CON`), name is
    without the namespace. poses are the entries as a pose file holds them: name, drivers, fixups, combo, controlPose."""

    node: str
    name: str
    drivers: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    poses: tuple[dict, ...] = ()


@dataclasses.dataclass(frozen=True)
class SolverFile:
    """One solver's file and its state. relative is the path as a template's poseFile writes it (from the asset folder, with
    `/`). source is "template", "default" or "mirror" (where the path came from). detail says why for a state that is a
    problem, and is "" otherwise. poses and modified are None when the file is not there or not readable."""

    node: str
    name: str
    relative: str
    path: str
    source: str
    state: str
    detail: str = ""
    poses: int | None = None
    modified: float | None = None

    @property
    def writes(self) -> bool:
        """Whether Save writes this file: every solver but a mirror copy."""
        return self.state != MIRRORED

    @property
    def loads(self) -> bool:
        """Whether Load can read this file now: it is there and is a pose file."""
        return self.state in (MATCHES, DIFFERS, STALE)

    def line(self) -> str:
        text = f"{self.name}: {STATE_TEXT[self.state]}"
        if self.poses is not None:
            text += f", {self.poses} poses"
        if self.detail:
            text += f" ({self.detail})"
        return text


@dataclasses.dataclass(frozen=True)
class PoseFilesReport:
    """Every solver of a rig, with the template's solvers the scene lacks. summary is one line for a row's status."""

    files: tuple[SolverFile, ...]
    not_in_scene: tuple[str, ...] = ()   # solvers the template lists that the scene does not have

    @property
    def has_problem(self) -> bool:
        return any(file.state in PROBLEMS for file in self.files)

    @property
    def summary(self) -> str:
        if not self.files:
            return "no pose solvers in the scene"
        counts = {state: sum(1 for file in self.files if file.state == state) for state in STATE_TEXT}
        parts = [f"{counts[state]} {STATE_TEXT[state]}" for state in (MATCHES, DIFFERS, NO_FILE, MISSING, STALE, UNREADABLE, MIRRORED)
                 if counts[state]]
        noun = "solver" if len(self.files) == 1 else "solvers"
        return f"{len(self.files)} {noun}: " + ", ".join(parts)

    @property
    def detail(self) -> str:
        """One line per solver, for a tooltip."""
        lines = [file.line() for file in self.files]
        if self.not_in_scene:
            lines.append("In the template, not in the scene: " + ", ".join(self.not_in_scene))
        return "\n".join(lines)


# ---- paths ----------------------------------------------------------------------------------------------

def default_relative(poses_relative: str, solver_name: str) -> str:
    """The template-style path of a solver's default file: `poses/shoulderFix_00_L_CON.rigposes.json`."""
    return f"{poses_relative.replace(os.sep, '/').strip('/')}/{solver_name}{SUFFIX}"


def relative_to(asset_folder: str, path: str) -> str:
    """path as a template's poseFile writes it: from the asset folder, with `/`. A path outside it stays absolute."""
    relative = os.path.relpath(path, asset_folder)
    return path.replace(os.sep, "/") if relative.startswith(os.pardir) else relative.replace(os.sep, "/")


def resolve(asset_folder: str, pose_file: str) -> str:
    """A template's poseFile as a path: relative from the asset folder, as RigModules resolves it."""
    return os.path.normpath(os.path.join(asset_folder, pose_file))


def twin_name(name: str) -> str | None:
    """The other side's solver name (`_L_` and `_R_` swapped), or None for a solver with no side."""
    match = _SIDE.search(name)
    if match is None:
        return None
    return name[:match.start()] + ("_R_" if match.group(1) == "L" else "_L_") + name[match.end():]


# ---- the template ---------------------------------------------------------------------------------------

def template_solvers(template_path: str) -> dict[str, TemplateSolver]:
    """The `poseSolvers` entries of a rig template by solver name. Nothing is written. A template that is missing or is not
    JSON gives {}: the template is checked when it is saved, and the row says what it can without it."""
    try:
        with open(template_path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    entries = data.get("poseSolvers") if isinstance(data, dict) else None
    found: dict[str, TemplateSolver] = {}
    for entry in entries if isinstance(entries, list) else ():
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            pose_file = entry.get("poseFile")
            found[entry["name"]] = TemplateSolver(entry["name"], pose_file if isinstance(pose_file, str) else "",
                                                  entry.get("mirror") is True)
    return found


# ---- reading a file -------------------------------------------------------------------------------------

def read(path: str) -> dict:
    """A pose file's content. Raises PoseFileError for a file that is not valid JSON or has no list of poses, and OSError
    when it can't be read."""
    with open(path, encoding="utf-8-sig") as handle:
        try:
            data = json.load(handle)
        except ValueError as error:
            raise PoseFileError(f"it is not valid JSON ({error})") from error
    if not isinstance(data, dict) or not isinstance(data.get("poses"), list) or not all(
            isinstance(pose, dict) and isinstance(pose.get("name"), str) for pose in data["poses"]):
        raise PoseFileError("it has no list of named poses")
    for pose in data["poses"]:
        for key, shape in (("drivers", dict), ("fixups", dict), ("controlPose", dict), ("combo", list)):
            if pose.get(key) is not None and not isinstance(pose[key], shape):
                raise PoseFileError(f"pose {pose['name']!r} has a {key} that is not {'an object' if shape is dict else 'a list'}")
    return data


def named_ids(poses: Iterable[dict]) -> tuple[set[str], set[str]]:
    """(the driver ids, the target ids) the poses name: the keys of each pose's `drivers` and `fixups`."""
    drivers: set[str] = set()
    targets: set[str] = set()
    for pose in poses:
        if not isinstance(pose, dict):
            continue
        if isinstance(pose.get("drivers"), dict):   # a file that is not shaped so is a pose file's own problem, not a crash here
            drivers.update(pose["drivers"])
        if isinstance(pose.get("fixups"), dict):
            targets.update(pose["fixups"])
    return drivers, targets


def same(a: object, b: object) -> bool:
    """Whether two pose values are equal, numbers within TOLERANCE. A missing key, an empty object and an empty list are the same
    as each other only where the caller normalises them (see normalise)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= TOLERANCE
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[key], b[key]) for key in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def normalise(pose: dict) -> dict:
    """A pose with the keys a pose file may leave out filled in, so a file and the scene's solver compare by content."""
    return {"name": pose["name"], "drivers": pose.get("drivers") or {}, "fixups": pose.get("fixups") or {},
            "combo": list(pose.get("combo") or ()), "controlPose": pose.get("controlPose") or {}}


def poses_same(scene: Sequence[dict], stored: Sequence[dict]) -> bool:
    """Whether the scene's poses and a file's are the same poses in the same order."""
    return len(scene) == len(stored) and all(same(normalise(a), normalise(b)) for a, b in zip(scene, stored))


# ---- the state of one solver, and of a rig ---------------------------------------------------------------

def _state(solver: SolverData, path: str, named_in_template: bool) -> tuple[str, str, int | None, float | None]:
    """(state, detail, pose count, modified) of a solver's file at path."""
    if not os.path.exists(path):
        return (MISSING, "the template names it, and a build fails without it", None, None) if named_in_template else (NO_FILE, "", None, None)
    modified = os.path.getmtime(path)
    try:
        data = read(path)
    except (PoseFileError, OSError) as error:
        return UNREADABLE, str(error), None, modified
    stored = data["poses"]
    drivers, targets = named_ids(stored)
    lacking = sorted((drivers - set(solver.drivers)) | (targets - set(solver.targets)))
    if lacking:
        return STALE, "names " + ", ".join(lacking) + " which the solver does not have", len(stored), modified
    return (MATCHES if poses_same(solver.poses, stored) else DIFFERS), "", len(stored), modified


def solver_file(asset_folder: str, poses_relative: str, solver: SolverData, entries: dict[str, TemplateSolver]) -> SolverFile:
    """The file of one solver and its state. poses_relative is the poses folder below the asset (`poses`)."""
    entry = entries.get(solver.name)
    source_name = next((name for name, other in entries.items() if other.mirror and twin_name(name) == solver.name), None)
    if entry is None and source_name is not None:
        # A template mirror copy exists only in the scene: its source's file, and never written.
        source_entry = entries[source_name]
        relative = source_entry.pose_file or default_relative(poses_relative, source_name)
        return SolverFile(solver.node, solver.name, relative.replace("\\", "/"), resolve(asset_folder, relative), "mirror", MIRRORED,
                          f"reflects {source_name}")
    if entry is not None and entry.pose_file:
        relative, origin = entry.pose_file.replace("\\", "/"), "template"
    else:
        relative, origin = default_relative(poses_relative, solver.name), "default"
    path = resolve(asset_folder, relative)
    state, detail, count, modified = _state(solver, path, origin == "template")
    return SolverFile(solver.node, solver.name, relative, path, origin, state, detail, count, modified)


def to_save(files: Iterable[SolverFile], solvers: Iterable[SolverData]) -> list[SolverFile]:
    """The files Save writes: each solver with poses whose file is not already what the scene holds, and never a mirror copy."""
    with_poses = {solver.node for solver in solvers if solver.poses}
    return [file for file in files if file.writes and file.state != MATCHES and file.node in with_poses]


def to_load(files: Iterable[SolverFile]) -> list[SolverFile]:
    """The files Load reads: each readable file the scene's solver does not already match."""
    return [file for file in files if file.loads and file.state != MATCHES]


def assess(asset_folder: str, poses_relative: str, solvers: Iterable[SolverData],
           entries: dict[str, TemplateSolver]) -> PoseFilesReport:
    """Every scene solver's file and state, and the template's solvers the scene lacks (a mirrored one's twin is the scene's
    own copy, so it is not counted as lacking)."""
    solvers = list(solvers)
    files = tuple(solver_file(asset_folder, poses_relative, solver, entries) for solver in solvers)
    present = {solver.name for solver in solvers}
    absent = tuple(name for name in entries if name not in present)
    return PoseFilesReport(files, absent)


def poses_folder_files(folder: str) -> list[str]:
    """The pose files in the poses folder, sorted."""
    if not os.path.isdir(folder):
        return []
    return sorted(name for name in os.listdir(folder) if name.endswith(SUFFIX))
