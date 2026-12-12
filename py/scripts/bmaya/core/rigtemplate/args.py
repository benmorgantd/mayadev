"""What each module type's `moduleArgs` take (RigModules `docs/modules.md`), so the editor can give each key the right field.

This is a stopgap copied from the docs. RigModules' planned schema command will say it from the C++ module definitions, and this
file goes away with it (the table and `spec_for` are the whole interface, so the inspector will not change). A key that is not
in the table is not lost: the inspector shows it as JSON text.
"""

from __future__ import annotations

import dataclasses
import re

JOINT, JOINTS, BOOL, INT, FLOAT, CHOICE, VECTOR3, NAME, NAMES, JSON = (
    "joint", "joints", "bool", "int", "float", "choice", "vector3", "name", "names", "json")


@dataclasses.dataclass(frozen=True)
class ArgSpec:
    key: str
    kind: str
    required: bool = False
    default: object = None          # what the module uses when the key is absent (shown as a hint)
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    min_count: int = 0              # JOINTS: the fewest and most selectors
    max_count: int | None = None
    tip: str = ""


def _anchor_rotation(key: str, other: str, tip: str) -> ArgSpec:
    return ArgSpec(key, CHOICE, default="full", choices=("full", other), tip=tip)


_RIBBON = (
    ArgSpec("joints", JOINTS, required=True, min_count=2, max_count=64, tip="The bind joints, root to tip."),
    ArgSpec("controlCount", INT, default=3, minimum=2, maximum=8, tip="How many ik controls, the start and end included (1 to 6 interior controls when anchored)."),
    ArgSpec("controlName", NAME, tip="The base of the control names, camelCase. Defaults to the first joint's usage."),
    ArgSpec("startAimBlend", FLOAT, default=0.0, minimum=0, maximum=1, tip="1 aims the start down the ribbon on every build."),
    ArgSpec("endAimBlend", FLOAT, default=0.0, minimum=0, maximum=1),
    ArgSpec("fkStyle", BOOL, default=False, tip="Adds an fk chain under the ik controls."),
    ArgSpec("fkControlCount", INT, default=None, minimum=2, maximum=8, tip="Needs fkStyle. Defaults to controlCount."),
    ArgSpec("twistRamp", JSON, tip="[position, share] pairs: how much of the fk chain's roll each ik control takes. Needs fkStyle or anchorJoints."),
    ArgSpec("anchorJoints", JOINTS, min_count=3, max_count=3, tip="The anchored form: the start, mid and end frames another module's sockets carry."),
    _anchor_rotation("startAnchorRotation", "swing", "What the curve takes from the start anchor. Needs anchorJoints."),
    _anchor_rotation("endAnchorRotation", "twist", "What the curve takes from the end anchor. Needs anchorJoints."),
    ArgSpec("bendSoftness", FLOAT, default=1.0, minimum=0, maximum=1, tip="0 is a sharp corner, 1 the smooth curve. Needs anchorJoints."),
)

MODULE_ARGS: dict[str, tuple[ArgSpec, ...]] = {
    "FkChain": (ArgSpec("joints", JOINTS, required=True, min_count=1, tip="Joint selectors in chain order, root first."),),
    "FkHierarchy": (
        ArgSpec("root", JOINT, required=True, tip="The top joint. Its control is the module's one child plug."),
        ArgSpec("terminators", JOINTS, tip="Joints that end a branch. With none, the walk goes to every leaf."),
    ),
    "SingleJoint": (
        ArgSpec("joint", JOINT, required=True, tip="The joint the last control drives."),
        ArgSpec("leadControls", NAMES, tip="Names of the controls above the joint's own, top first, each in camelCase."),
    ),
    "Aim": (
        ArgSpec("aim", JOINT, required=True, tip="The joint that aims."),
        ArgSpec("target", JOINT, required=True, tip="Where the target control is placed."),
        ArgSpec("up", JOINT, required=True, tip="Where the up control is placed."),
    ),
    "TwoBoneIk": (
        ArgSpec("joints", JOINTS, required=True, min_count=3, max_count=3, tip="Root, mid and end."),
        ArgSpec("controlName", NAME, tip="The base of the IK, pole, settings and IK start control names. An arm wants arm."),
        ArgSpec("poleOffset", VECTOR3, tip="World-space offset of the pole control from the mid joint."),
        ArgSpec("settingsOffset", VECTOR3, tip="World-space offset of the settings control from the end joint."),
        ArgSpec("ikFkBlend", FLOAT, default=1.0, minimum=0, maximum=1, tip="0 is FK, 1 is IK. An arm usually wants 0."),
        ArgSpec("ikOrientToWorld", BOOL, default=False, tip="Puts the IK handle on world axes."),
        ArgSpec("ikAlignToPole", BOOL, default=False, tip="Needs ikOrientToWorld. For feet."),
        ArgSpec("poleParentDefault", CHOICE, default="parent", choices=("parent", "ik"), tip="A leg usually wants ik."),
    ),
    "Ribbon": _RIBBON,
    "ReverseFoot": (
        ArgSpec("joints", JOINTS, required=True, min_count=3, max_count=3, tip="The ankle, the toe (the ball joint) and the toe tip."),
        ArgSpec("ikFkDriver", NAME, required=True, tip="The module whose ikFkBlend the foot follows, by module name alone."),
    ),
}

# Fields of the module entry itself, beside moduleArgs. The control shapes are RigModules docs/controls.md (Shapes); the schema command
# will list them too. `Axis` is the marker locators' shape and is not offered for a module's controls.
SHAPE_DEFAULT = "Box"
SHAPES = ("Box", "Sphere", "Cylinder", "Capsule", "Dome", "Diamond", "Pivot",
          "Circle", "Square", "Triangle", "PointedCircle", "HalfCircleArrow", "CircleArrow",
          "SingleArrow", "FourArrow", "CircleStick", "ArchedDoubleArrow")


# Child plugs and sockets a module type always has (RigModules docs/modules.md, "Child plugs" and "Sockets"), so the editor can offer them
# to connect before the template names them. Sockets that depend on the arguments (`index_<n>`, `bind_<n>`, a hierarchy's joints) show
# only when the template uses them. The schema command will give the full lists.
PORTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "FkChain": (("start",), ("start", "end")),
    "FkHierarchy": (("start",), ("start",)),
    "SingleJoint": (("start",), ("start", "end")),
    "Aim": (("aim", "target", "up"), ("aim", "target", "up")),
    "TwoBoneIk": (("start", "ik", "pole", "ikTarget"), ("start", "end", "ik", "pole", "settings")),
    "Ribbon": (("start", "end"), ("start", "end")),
    "ReverseFoot": (("ik", "ankle"), ("ankle",)),
}


def ports_of(module_type: str, module_args: dict | None = None) -> tuple[list[str], list[str]]:
    """(plugs, sockets) a module of this type offers. A Ribbon's plugs follow its form: the anchored one has start, mid, end and settings,
    one with fkStyle only start."""
    plugs, sockets = PORTS.get(module_type, ((), ()))
    plugs, sockets = list(plugs), list(sockets)
    if module_type == "Ribbon" and module_args:
        if "anchorJoints" in module_args:
            plugs, sockets = ["start", "mid", "end", "settings"], []
        elif module_args.get("fkStyle"):
            plugs = ["start"]
    return plugs, sockets


def all_ports(module_type: str, module_args: dict | None = None) -> tuple[list[str], list[str]]:
    """Every child plug and socket a module of this type can be connected through, for the menu a drop on the node's body offers. Unlike
    `ports_of` it lists the sockets that depend on the arguments: `index_<n>` and `bind_<n>` counted from the joints and control count."""
    args = module_args or {}
    plugs, sockets = ports_of(module_type, args)
    joints = len(args["joints"]) if isinstance(args.get("joints"), list) else 0
    if module_type == "FkChain":
        sockets += [f"index_{n}" for n in range(joints)]
    elif module_type == "SingleJoint":
        sockets += [f"index_{n}" for n in range(1 + len(args.get("leadControls") or []))]
    elif module_type == "TwoBoneIk":
        plugs += ["settings", "ikStart"]
        sockets += ["ikStart", "index_0", "index_1", "index_2"]
    elif module_type == "Ribbon":
        count = args["controlCount"] if isinstance(args.get("controlCount"), int) else 3   # the interior ik controls when anchored
        if args.get("fkStyle"):
            plugs += ["endFollow", "ikStart"]
        sockets += [f"index_{n}" for n in range(count)] + [f"bind_{n}" for n in range(joints)]
    return list(dict.fromkeys(plugs)), list(dict.fromkeys(sockets))


ROLES = ("chain", "control", "bind", "ik", "aim", "matrix", "other")   # what a port is, for its colour in the graph
FAMILY_PORT = re.compile(r"^(index|bind)_(\d+)$")
_ROLE_OF = {"start": "chain", "mid": "chain", "end": "chain", "ankle": "chain", "ik": "ik", "pole": "ik", "settings": "ik", "ikStart": "ik",
            "ikTarget": "matrix", "endFollow": "matrix", "aim": "aim", "target": "aim", "up": "aim"}
# A short word for what a port is, by name: a socket gives a joint or control to parent to, a plug takes a parent. A stopgap like the tables
# above, written from RigModules docs/modules.md; the schema command will give each port's own description.
_SOCKET_TAG = {"start": "first", "mid": "middle", "end": "last", "ik": "ik control", "pole": "pole control", "settings": "settings control",
               "ikStart": "ik start control", "ankle": "ankle", "aim": "aim", "target": "target control", "up": "up control"}
_PLUG_TAG = {"start": "parent", "mid": "anchor", "end": "anchor", "ik": "ik parent", "pole": "pole parent", "settings": "settings parent",
             "ikStart": "ik start parent", "ikTarget": "ik goal", "endFollow": "end follow", "ankle": "ankle", "aim": "aim", "target": "target parent",
             "up": "up parent"}
MATRIX_ONLY_TAG = "matrix only"


def port_role(name: str) -> str:
    """The kind of thing a port is, from its name: chain (start, mid, end), control (index_<n>), bind (bind_<n>), ik, aim, matrix (a plug
    with no control, which only says where a matrix comes from) or other."""
    family = FAMILY_PORT.match(name)
    return {"index": "control", "bind": "bind"}[family.group(1)] if family else _ROLE_OF.get(name, "other")


def port_tag(name: str, outgoing: bool, matrix_only: bool = False) -> str:
    """A word or two for what a port is, shown beside its name: `bind joint 3`, `control 0`, `ik control`, `parent`."""
    family = FAMILY_PORT.match(name)
    if family:
        return {"index": "control", "bind": "bind joint"}[family.group(1)] + f" {family.group(2)}"
    if matrix_only and not outgoing:
        return MATRIX_ONLY_TAG
    return (_SOCKET_TAG if outgoing else _PLUG_TAG).get(name, "")


def spec_for(module_type: str) -> tuple[ArgSpec, ...]:
    """The known moduleArgs of a module type; an unknown type has none, so every key shows as JSON."""
    return MODULE_ARGS.get(module_type, ())


def missing_required(module_type: str, args: dict) -> list[str]:
    return [spec.key for spec in spec_for(module_type) if spec.required and spec.key not in args]
