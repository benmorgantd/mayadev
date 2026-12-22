"""What the Guides tab's properties panel shows for the selected guides, and which RigModules command an edit calls
(RigModules D93, design/guide-pin-types.md). No Maya, no Qt.

The guides are the dicts getRigGuides returns (name, kind, side, jointCount, placement, fit, shapeCount ...). field_views says,
for each field, its value over the selection (one value, or mixed), whether it shows and whether it can be edited. plan_edit
turns one edit into the commands to call, one per guide it applies to: a joint count is a loop of setRigGuideJointCount, a
placement a loop of setRigGuidePlacement, so the panel holds no guide rule. The commands refuse what they must (a Right
guide that follows its Left one, a chain of two joints), and the report of a refusal is shown, never decided here.
"""

from __future__ import annotations

import dataclasses
import json

import bmaya.core.constants
from bmaya.core.fieldset import FieldSpec, FieldState, combine

KINDS = ("point", "chain", "limb", "aim", "marker")
PLACEMENTS = ("pins", "curve")
FITS = ("cv", "through")
FIELDS = (
    FieldSpec("name", "Name", "text", tip="The full name, <name>_##_<L|R|M>_GDE. Only one guide is renamed at a time. "
                                          "Its nodes and its Right guide are renamed with it."),
    FieldSpec("kind", "Type", "choice", KINDS, tip="Fixed when the guide is made"),
    FieldSpec("side", "Side", "choice", bmaya.core.constants.SIDES, tip="Fixed when the guide is made: it is part of the name"),
    FieldSpec("jointCount", "Joints", "int", tip="A chain's joint count. A chain keeps its length"),
    FieldSpec("startIndex", "Start index", "int",
              tip="The number of the chain's first joint (a ribbon half that continues another starts at 3). Only one guide at a time. "
                  "The guide and its nodes are renamed to match. Joints are never renumbered for you: two guides that make the "
                  "same joint show a warning"),
    FieldSpec("placement", "Placement", "choice", PLACEMENTS,
              tip="pins: a pin on every joint. curve: a few shape pins shape a curve the joints ride. Changing it shows how far each "
                  "joint moves before it is applied"),
    FieldSpec("fit", "Curve fit", "choice", FITS,
              tip="cv: the shape pins are control vertices, and the curve is pulled toward the pins between. through: the curve "
                  "passes through every shape pin"),
    FieldSpec("shapeCount", "Shape pins", "int", tip="A curve chain's shape pins, 2 or more and fewer than its joints"),
)
CHAIN_FIELDS = ("jointCount", "startIndex", "placement")
CURVE_FIELDS = ("fit", "shapeCount")
# An edit of these moves joints by the fit's error. It applies at once, and the panel says the average error afterwards.
PLACEMENT_FIELDS = ("placement", "fit", "shapeCount")
PLACEMENT_COMMAND = "setRigGuidePlacement"
START_INDEX_COMMAND = "setRigGuideStartIndex"
RENAMING_COMMANDS = ("renameRigGuide", START_INDEX_COMMAND)   # they return the guide's new name
MINIMUMS = {"jointCount": 2, "shapeCount": 2, "startIndex": 0}   # what a drag stops at
CLASH_MARK = "makes the joint"   # a getRigGuides warning: "makes the joint X that <guide> makes too"
AVERAGE_ERROR_FLAG = 0.001   # the tolerance the report flags above, as a fraction of the chain's length (RigModules' default)


@dataclasses.dataclass(frozen=True)
class FieldView:
    """How one field shows: its value over the selection, whether the row shows, and whether it can be edited."""

    state: FieldState = FieldState()
    visible: bool = True
    editable: bool = True


@dataclasses.dataclass(frozen=True)
class Call:
    """One command call: cmds.<command>(guide, **flags)."""

    command: str
    guide: str
    flags: dict


def _chains(guides: list[dict]) -> list[dict]:
    return [guide for guide in guides if guide["kind"] == "chain"]


def _curves(guides: list[dict]) -> list[dict]:
    return [guide for guide in _chains(guides) if guide.get("placement") == "curve"]


def field_views(guides: list[dict]) -> dict[str, FieldView]:
    """The views of every field for the selected guides. With none selected every field is hidden.

    A field of a chain (joints, placement) is the chains' values, and shows when any selected guide is a chain; the fit and
    the shape pins are the curve chains' and show when any is a curve. The name edits only with one guide selected."""
    if not guides:
        return {spec.name: FieldView(visible=False, editable=False) for spec in FIELDS}
    chains, curves = _chains(guides), _curves(guides)
    return {
        "name": FieldView(combine([guide["name"] for guide in guides]), True, len(guides) == 1),
        "kind": FieldView(combine([guide["kind"] for guide in guides]), True, False),
        "side": FieldView(combine([guide["side"] for guide in guides]), True, False),
        "jointCount": FieldView(combine([guide["jointCount"] for guide in chains]), bool(chains), True),
        # Only a plugin that reports the index shows it, and only one guide at a time can have it set.
        "startIndex": FieldView(combine([guide.get("startIndex") for guide in chains]),
                                bool(chains) and all("startIndex" in guide for guide in chains), len(chains) == 1),
        "placement": FieldView(combine([guide.get("placement", "pins") for guide in chains]), bool(chains), True),
        "fit": FieldView(combine([guide.get("fit") or "through" for guide in curves]), bool(curves), True),
        "shapeCount": FieldView(combine([guide.get("shapeCount") for guide in curves]), bool(curves), True),
    }


def selection_note(guides: list[dict]) -> str:
    """A line for what an edit leaves alone, or "" when it leaves nothing: the guides that are not chains, and the chains
    that are not curves, when the selection holds some that are."""
    if len(guides) < 2:
        return ""
    chains, curves = _chains(guides), _curves(guides)
    parts = []
    if chains and len(chains) < len(guides):
        parts.append(f"Joints and Placement change the {len(chains)} chain(s) of the {len(guides)} selected.")
    if curves and len(curves) < len(chains):
        parts.append(f"Curve fit and Shape pins change the {len(curves)} curve chain(s) of the {len(chains)} chains.")
    return " ".join(parts)


def plan_edit(guides: list[dict], field: str, value: object) -> list[Call]:
    """The commands an edit of field to value calls, one per guide it applies to and changes. A guide already at the
    value is left out, so an edit that changes nothing is an empty list."""
    if field == "name":
        if len(guides) == 1 and guides[0]["name"] != value:
            return [Call("renameRigGuide", guides[0]["name"], {"name": value})]
        return []
    if field == "jointCount":
        return [Call("setRigGuideJointCount", guide["name"], {"jointCount": value}) for guide in _chains(guides)
                if guide["jointCount"] != value]
    if field == "startIndex":
        chains = _chains(guides)
        return [Call(START_INDEX_COMMAND, guide["name"], {"startIndex": value}) for guide in chains
                if len(chains) == 1 and guide.get("startIndex") != value]
    if field == "placement":
        return [Call(PLACEMENT_COMMAND, guide["name"], {"placement": value}) for guide in _chains(guides)
                if guide.get("placement", "pins") != value]
    if field == "fit":
        return [Call(PLACEMENT_COMMAND, guide["name"], {"curveFit": value}) for guide in _curves(guides)
                if (guide.get("fit") or "through") != value]
    if field == "shapeCount":
        return [Call(PLACEMENT_COMMAND, guide["name"], {"shapeCount": value}) for guide in _curves(guides)
                if guide.get("shapeCount") != value]
    raise ValueError(f"Unknown guide field {field!r}.")


def clashes(guides: list[dict]) -> list[str]:
    """The joint-clash warnings of the guides ("<guide>: makes the joint X that <other> makes too")."""
    return [f"{guide['name']}: {warning}" for guide in guides for warning in guide.get("warnings", []) if CLASH_MARK in warning]


def new_clashes(before: list[dict], after: list[dict]) -> list[str]:
    """The clash warnings the guides have now that they did not have before an edit."""
    seen = {warning.split(": ", 1)[1] for warning in clashes(before)}
    return [text for text in clashes(after) if text.split(": ", 1)[1] not in seen]


def warning_text(guides: list[dict], limit: int = 4) -> str:
    """The warnings of the given guides as lines for the properties panel, the first `limit` and a count of the rest."""
    lines = [f"{guide['name']}: {warning}" for guide in guides for warning in guide.get("warnings", [])]
    if len(lines) > limit:
        lines = lines[:limit] + [f"and {len(lines) - limit} more (see the Guides list)"]
    return "\n".join(lines)


def exceeds_tolerance(report: dict) -> bool:
    """Whether the average joint error of a placement report is over the flag: the report's own flag when it has one, else
    the average error as a fraction of the chain's length."""
    if "exceedsTolerance" in report:
        return bool(report["exceedsTolerance"])
    length = report.get("chainLength") or 0.0
    return bool(length) and report.get("averageError", 0.0) / length > report.get("tolerance", AVERAGE_ERROR_FLAG)


def placement_summary(results: list[object]) -> str:
    """One line for the status bar after a placement change: how many guides changed and each one's average joint error, with
    !! on one over the tolerance. results are what setRigGuidePlacement returned (a JSON text each); anything else is skipped."""
    reports = []
    for result in results:
        try:
            report = json.loads(result)
        except (TypeError, ValueError):
            continue
        if isinstance(report, dict) and "averageError" in report:
            reports.append(report)
    changed = [report for report in reports if report.get("changed", True)]
    if not changed:
        return "Nothing changed."
    parts = []
    for report in changed:
        length = report.get("chainLength") or 0.0
        average = report["averageError"]
        percent = f" ({100.0 * average / length:.2g}%)" if length else ""
        parts.append(f"{'!! ' if exceeds_tolerance(report) else ''}{report.get('guide', '?')} {average:.3g}{percent}")
    return f"Changed {len(changed)} guide(s). Average joint error: " + ", ".join(parts)
