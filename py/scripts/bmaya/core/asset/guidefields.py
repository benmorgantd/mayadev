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

from bmaya.core.fieldset import FieldSpec, FieldState, combine

KINDS = ("point", "chain", "limb", "aim", "marker")
SIDES = ("Center", "Left", "Right")
PLACEMENTS = ("pins", "curve")
FITS = ("cv", "through")
FIELDS = (
    FieldSpec("name", "Name", "text", tip="The full name, <name>_##_<L|R|M>_GDE. Only one guide is renamed at a time. "
                                          "Its nodes and its Right guide are renamed with it."),
    FieldSpec("kind", "Type", "choice", KINDS, tip="Fixed when the guide is made"),
    FieldSpec("side", "Side", "choice", SIDES, tip="Fixed when the guide is made: it is part of the name"),
    FieldSpec("jointCount", "Joints", "int", tip="A chain's joint count. A chain keeps its length"),
    FieldSpec("placement", "Placement", "choice", PLACEMENTS,
              tip="pins: a pin on every joint. curve: a few shape pins shape a curve the joints ride. Changing it shows how far each "
                  "joint moves before it is applied"),
    FieldSpec("fit", "Curve fit", "choice", FITS,
              tip="cv: the shape pins are control vertices, and the curve is pulled toward the pins between. through: the curve "
                  "passes through every shape pin"),
    FieldSpec("shapeCount", "Shape pins", "int", tip="A curve chain's shape pins, 2 or more and fewer than its joints"),
)
CHAIN_FIELDS = ("jointCount", "placement")
CURVE_FIELDS = ("fit", "shapeCount")
# An edit of these moves joints, so the panel shows the report of each guide and asks before it applies.
PREVIEWED_FIELDS = ("placement", "fit", "shapeCount")
PLACEMENT_COMMAND = "setRigGuidePlacement"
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


@dataclasses.dataclass(frozen=True)
class Preview:
    """What setRigGuidePlacement would do to one guide: its report, or why it refused."""

    guide: str
    report: dict | None = None
    error: str | None = None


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


def exceeds_tolerance(report: dict) -> bool:
    """Whether the average joint error of a placement report is over the flag: the report's own flag when it has one, else
    the average error as a fraction of the chain's length."""
    if "exceedsTolerance" in report:
        return bool(report["exceedsTolerance"])
    length = report.get("chainLength") or 0.0
    return bool(length) and report.get("averageError", 0.0) / length > report.get("tolerance", AVERAGE_ERROR_FLAG)


def describe_placement(previews: list[Preview]) -> str:
    """The preview of a placement change as text: for each guide what it becomes, how far each joint moves, the average
    error flagged when it is over the tolerance, the guides that move with it, and the guides the command refused."""
    changing = [preview for preview in previews if preview.report and preview.report.get("changed", True)]
    flagged = [preview for preview in changing if exceeds_tolerance(preview.report)]
    refused = [preview for preview in previews if preview.error]
    lines = []
    if changing:
        head = f"Change {len(changing)} chain(s)"
        lines.append(head + (f", {len(flagged)} with an average error over the tolerance." if flagged else "."))
    for preview in changing:
        report = preview.report
        flag = "!! " if exceeds_tolerance(report) else ""
        what = report["placement"] if report["placement"] == "pins" else f"curve ({report.get('fit')}, {report.get('shapeCount')} shape pins)"
        lines += ["", f"{flag}{preview.guide}: {what}, {report.get('jointCount')} joints"]
        errors = report.get("errors") or []
        length = report.get("chainLength") or 0.0
        average = report.get("averageError", 0.0)
        percent = f" ({100.0 * average / length:.3f}% of the chain's {length:.3g})" if length else ""
        lines.append(f"  average error {average:.4g}{percent}, largest {report.get('maxError', 0.0):.4g}")
        if flag:
            lines.append(f"  The average error is over the tolerance of {report.get('tolerance', AVERAGE_ERROR_FLAG)} of the chain's "
                         "length: the joints move more than a pin placement would. Applying is still allowed.")
        if errors:
            cells = [f"{index}: {error:.4g}" for index, error in enumerate(errors)]
            lines.append("  joint errors")
            lines += ["    " + "   ".join(cells[start:start + 6]) for start in range(0, len(cells), 6)]
        if report.get("movedChildren"):
            lines.append("  moves with it: " + ", ".join(report["movedChildren"]))
        if report.get("follower"):
            lines.append("  also changes: " + report["follower"])
    unchanged = [preview.guide for preview in previews if preview.report and not preview.report.get("changed", True)]
    if unchanged:
        lines += ["", "Already as asked: " + ", ".join(unchanged)]
    for preview in refused:
        lines += ["", f"Skipped {preview.guide}: {preview.error}"]
    return "\n".join(lines) or "Nothing would change."


def applicable(calls: list[Call], previews: list[Preview]) -> list[Call]:
    """The calls whose guide the command did not refuse and whose report changes something."""
    skipped = {preview.guide for preview in previews if preview.error or (preview.report and not preview.report.get("changed", True))}
    return [call for call in calls if call.guide not in skipped]
