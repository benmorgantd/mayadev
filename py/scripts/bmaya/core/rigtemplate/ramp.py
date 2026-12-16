"""A remap channel's curve: `[position, value]` points, 2 to 32 of them, positions from 0 to 1 and strictly increasing (RigModules
`docs/remap.md`). The editor's ramp widget draws and edits with these functions, so they know no Qt.

`evaluate` follows the docs: the curve holds its first value before its first point and its last after its last, and the
interpolation shapes the segment after each point. `spline` is drawn as a Catmull-Rom curve through the points; the ramp control in
Maya has its own spline, so the editor's drawing of a spline is close to it and not exact.
"""

from __future__ import annotations

import math

from bmaya.core.rigtemplate import schema

DEFAULT_CURVE = [[0.0, 0.0], [1.0, 1.0]]
MIN_POINTS, MAX_POINTS = 2, 32
GAP = 1e-3   # the least distance between two positions


def interps() -> tuple[str, ...]:
    """The interpolation names RigModules takes, the default (left out of a template) first. Empty without the plugin."""
    return schema.remap_interps()


def default_interp() -> str:
    """The interpolation a template leaves out: the first one RigModules lists. Empty without the plugin."""
    names = interps()
    return names[0] if names else ""


def check(points: object) -> str | None:
    """What is wrong with a curve, or None. The message is for the user."""
    if not isinstance(points, list) or not all(isinstance(point, (list, tuple)) and len(point) == 2 for point in points):
        return "The curve is a list of [position, value] pairs."
    if not MIN_POINTS <= len(points) <= MAX_POINTS:
        return f"The curve needs {MIN_POINTS} to {MAX_POINTS} points, not {len(points)}."
    if not all(isinstance(number, (int, float)) and not isinstance(number, bool) and math.isfinite(number) for point in points for number in point):
        return "Every position and value must be a finite number."
    positions = [point[0] for point in points]
    if positions[0] < 0 or positions[-1] > 1:
        return "Positions run from 0 to 1."
    if any(later <= earlier for earlier, later in zip(positions, positions[1:])):
        return "Positions must increase strictly."
    return None


def evaluate(points: list, interp: str, x: float) -> float:
    """The curve's value at `x`."""
    if x <= points[0][0]:
        return float(points[0][1])
    if x >= points[-1][0]:
        return float(points[-1][1])
    index = next(i for i in range(len(points) - 1) if points[i][0] <= x <= points[i + 1][0])
    (x0, y0), (x1, y1) = points[index], points[index + 1]
    t = (x - x0) / (x1 - x0)
    if interp == "step":
        return float(y0)
    if interp == "smooth":
        t = (1 - math.cos(math.pi * t)) / 2
    elif interp == "spline":
        slope0 = _slope(points, index)
        slope1 = _slope(points, index + 1)
        h = x1 - x0
        t2, t3 = t * t, t * t * t
        return (2 * t3 - 3 * t2 + 1) * y0 + (t3 - 2 * t2 + t) * h * slope0 + (-2 * t3 + 3 * t2) * y1 + (t3 - t2) * h * slope1
    return y0 + (y1 - y0) * t


def _slope(points: list, index: int) -> float:
    """The Catmull-Rom tangent at a point: the slope between its neighbours (one-sided at the ends)."""
    before, after = points[max(index - 1, 0)], points[min(index + 1, len(points) - 1)]
    return (after[1] - before[1]) / (after[0] - before[0]) if after[0] != before[0] else 0.0


def insert_point(points: list, x: float, y: float) -> tuple[list, int]:
    """The curve with a point at (x, y), kept in order and a GAP from its neighbours, and the new point's index. Unchanged (and the nearest
    index) when it is full."""
    points = [list(point) for point in points]
    if len(points) >= MAX_POINTS:
        return points, min(range(len(points)), key=lambda i: abs(points[i][0] - x))
    x = min(max(x, 0.0), 1.0)
    index = sum(1 for point in points if point[0] < x)
    lower = points[index - 1][0] + GAP if index > 0 else 0.0
    upper = points[index][0] - GAP if index < len(points) else 1.0
    points.insert(index, [min(max(x, lower), upper), y])
    return points, index


def remove_point(points: list, index: int) -> list:
    """The curve without the point, unless that would leave fewer than the least."""
    points = [list(point) for point in points]
    if len(points) > MIN_POINTS and 0 <= index < len(points):
        del points[index]
    return points


def move_point(points: list, index: int, x: float, y: float) -> list:
    """The curve with one point moved. Its position stays between its neighbours' and inside 0 to 1, so the curve stays valid."""
    points = [list(point) for point in points]
    lower = points[index - 1][0] + GAP if index > 0 else 0.0
    upper = points[index + 1][0] - GAP if index < len(points) - 1 else 1.0
    points[index] = [min(max(x, lower), upper), y]
    return points
