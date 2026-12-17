"""What RigModules says a rig template may contain: module types and their `moduleArgs`, child plugs and sockets, control shapes,
constraint types, solver settings and the naming rule. Everything here is read from the plugin's `cmds.getRigTemplateSchema`, once, so a
module or an argument added to RigModules shows up in the editor with no change here.

With no plugin loaded there is no schema: `available()` is False, every list is empty, a module's arguments are JSON text and nothing is
checked. There is no copy to fall back on, because a copy is what goes out of date.

`validate` runs RigModules' own read-phase checks on a template's text (`cmds.validateRigTemplate`).
"""

from __future__ import annotations

import collections.abc
import dataclasses
import functools
import json
import re

JOINT, JOINTS, BOOL, INT, FLOAT, CHOICE, VECTOR3, NAME, NAMES, JSON = (
    "joint", "joints", "bool", "int", "float", "choice", "vector3", "name", "names", "json")

UNLIMITED = 1_000_000          # the schema's largest `maximum` for a joint list means no limit
SHAPE_DEFAULT = "Box"          # the control shape a module has when `shapeType` is left out
HIDDEN_SHAPES = ("Axis",)      # the marker locators' shape, not offered for a module's controls
_PORT_CACHE_SIZE = 512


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


@dataclasses.dataclass(frozen=True)
class Port:
    name: str
    outgoing: bool                  # a socket (True) gives a matrix to a child plug; a child plug (False) takes one
    role: str                       # chain, control, bind, ik, aim, matrix or other: the colour in the graph
    tag: str                        # a word or two for what it is: `ik control`, `bind joint 3`
    matrix_only: bool = False       # a plug with no control, which only says where a matrix comes from
    slot_only: bool = False         # a plug whose control takes slot drivers and refuses a plug constraint (a TwoBoneIk's pole and settings control)


@dataclasses.dataclass(frozen=True)
class Problem:
    where: str
    message: str


_schema: dict | None = None
_schema_command: collections.abc.Callable[..., str] | None = None
_validate_command: collections.abc.Callable[[str], str] | None = None


def set_commands(schema_command: collections.abc.Callable[..., str] | None, validate_command: collections.abc.Callable[[str], str] | None) -> None:
    """Gives the schema the two plugin commands, as functions that return the command's JSON text: `schema_command(module_type=None,
    module_args=None)` (getRigTemplateSchema) and `validate_command(template_text)` (validateRigTemplate). `bmaya.maya.rigtemplate` does it,
    because core imports no Maya. With none set, the schema is unavailable."""
    global _schema_command, _validate_command
    _schema_command, _validate_command = schema_command, validate_command
    use(None)


def use(schema: dict | None) -> None:
    """Replaces the schema, for a test. None forgets it, so the next read asks the plugin again."""
    global _schema
    _schema = schema
    _info.cache_clear()


def reset() -> None:
    use(None)


def _read() -> dict:
    global _schema
    if _schema is None:
        if _schema_command is None:
            return {}
        try:
            loaded = json.loads(_schema_command())
        except (AttributeError, RuntimeError, ValueError):
            return {}
        _schema = loaded if isinstance(loaded, dict) else {}
    return _schema


def available() -> bool:
    return bool(_read())


def _names(key: str) -> tuple[str, ...]:
    return tuple(str(name) for name in _read().get(key, []))


def module_types() -> tuple[str, ...]:
    return tuple(_read().get("modules", {}))


def module_version(module_type: str) -> int | None:
    version = _read().get("modules", {}).get(module_type, {}).get("moduleVersion")
    return version if isinstance(version, int) else None


def constraint_types() -> tuple[str, ...]:
    return _names("constraintTypes")


def control_shapes() -> tuple[str, ...]:
    return tuple(shape for shape in _names("controlShapes") if shape not in HIDDEN_SHAPES)


def solver_values(key: str) -> tuple[str, ...]:
    """`modes`, `kernels` or `metrics` of a pose solver; the first is the default."""
    return tuple(str(name) for name in _read().get("poseSolver", {}).get(key, []))


def remap_interps() -> tuple[str, ...]:
    return _names("remapInterps")


def sides() -> tuple[str, ...]:
    return _names("sides")


def layout_module() -> str:
    return str(_read().get("layoutModule", "layout_00_M_MOD"))


def name_pattern() -> re.Pattern | None:
    """The rule every joint, control, module and constraint name follows, or None with no schema (nothing is checked then)."""
    pattern = _read().get("naming", {}).get("pattern")
    return _compiled(pattern) if isinstance(pattern, str) else None


@functools.lru_cache(maxsize=4)
def _compiled(pattern: str) -> re.Pattern:
    return re.compile(pattern)


def channel_name_pattern() -> re.Pattern | None:
    """The rule a remap channel's name follows, or None with no schema."""
    pattern = _read().get("naming", {}).get("remapChannelPattern")
    return _compiled(pattern) if isinstance(pattern, str) else None


def name_form() -> str:
    return str(_read().get("naming", {}).get("form", ""))


def key_set(section: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(required keys, optional keys) of a template section: `module`, `constraint`, `remapChannel` and the others."""
    keys = _read().get("keySets", {}).get(section, {})
    return tuple(keys.get("required", [])), tuple(keys.get("optional", []))


def _spec(item: dict) -> ArgSpec:
    kind = str(item.get("kind", JSON))
    minimum, maximum = item.get("minimum"), item.get("maximum")
    counts = kind == JOINTS
    return ArgSpec(key=str(item["key"]), kind=kind, required=bool(item.get("required", False)), default=item.get("default"),
                   minimum=None if counts else minimum, maximum=None if counts else maximum, choices=tuple(item.get("choices", ())),
                   min_count=int(minimum or 0) if counts else 0,
                   max_count=int(maximum) if counts and maximum is not None and maximum < UNLIMITED else None, tip=str(item.get("tip", "")))


def spec_for(module_type: str) -> tuple[ArgSpec, ...]:
    """The moduleArgs of a module type; an unknown type, or no schema, has none, so every key shows as JSON."""
    return tuple(_spec(item) for item in _read().get("modules", {}).get(module_type, {}).get("args", []))


def missing_required(module_type: str, args: dict) -> list[str]:
    return [spec.key for spec in spec_for(module_type) if spec.required and spec.key not in args]


@dataclasses.dataclass(frozen=True)
class Control:
    """One control a module has with some arguments, from getRigTemplateSchema."""
    side: str
    usage: str
    kind: str                       # plug (on a child plug of its own, takes a plug constraint), slot (takes drivers on its module, with or without a plug) or derived (a driver only)
    plug: str = ""                  # the child plug of a plug control, or of a slot control that has one (a TwoBoneIk's pole)
    driver: str = ""                # its name in the module's driver catalog
    driver_from_joint: bool = False  # the build names it from a joint's name in the skeleton, so `driver` is the name the joint's usage gives


@dataclasses.dataclass(frozen=True)
class ModuleInfo:
    """What the plugin says a module of one type and args has: its ports, controls and driver catalog names. `controls` and `drivers` are None
    for a plugin that does not list them."""
    ports: tuple[Port, ...] = ()
    controls: tuple[Control, ...] | None = None
    controls_complete: bool = True   # False when the module has more controls than listed (an FkHierarchy has one per joint under its root)
    drivers: tuple[str, ...] | None = None


@functools.lru_cache(maxsize=_PORT_CACHE_SIZE)
def _info(module_type: str, args_text: str) -> ModuleInfo:
    if module_type not in _read().get("modules", {}):
        return ModuleInfo()
    if _schema_command is None:
        return ModuleInfo()
    try:
        result = json.loads(_schema_command(module_type, args_text))
        listed = result.get("ports", [])
        found = tuple(Port(str(port["name"]), port.get("side") == "socket", str(port.get("role", "other")), str(port.get("tag", "")),
                           bool(port.get("matrixOnly", False)), bool(port.get("slotOnly", False))) for port in listed)
        controls = None
        if isinstance(result.get("controls"), list):
            controls = tuple(Control(str(item["side"]), str(item["usage"]), str(item.get("kind", "derived")), str(item.get("plug", "")),
                                     str(item.get("driver", "")), bool(item.get("driverFromJoint", False))) for item in result["controls"])
        drivers = tuple(str(name) for name in result["drivers"]) if isinstance(result.get("drivers"), list) else None
        return ModuleInfo(found, controls, bool(result.get("controlsComplete", True)), drivers)
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        return ModuleInfo()


def _args_text(module_args: dict | None) -> str:
    try:
        return json.dumps(module_args if isinstance(module_args, dict) else {}, sort_keys=True)
    except (TypeError, ValueError):
        return "{}"


def ports(module_type: str, module_args: dict | None = None) -> tuple[Port, ...]:
    """Every child plug and socket a module of this type has with these arguments, plugs first, in the module's own order. The plugin
    works them out, because they follow the arguments (a Ribbon's form, a chain's joint count)."""
    return _info(module_type, _args_text(module_args)).ports


def controls(module_type: str, module_args: dict | None = None) -> tuple[Control, ...]:
    """The controls a module of this type has with these arguments, in the plugin's order. Empty with no schema, or when the plugin does
    not list them; `controls_complete` says whether the list is all of them."""
    return _info(module_type, _args_text(module_args)).controls or ()


def controls_listed(module_type: str, module_args: dict | None = None) -> bool:
    """True when the plugin lists this module's controls at all, so the graph need not guess where a control sits."""
    return _info(module_type, _args_text(module_args)).controls is not None


def controls_complete(module_type: str, module_args: dict | None = None) -> bool:
    """False when the module has controls the list leaves out (an FkHierarchy's, which follow the skeleton), so a control may be typed."""
    return _info(module_type, _args_text(module_args)).controls_complete


def drivers(module_type: str, module_args: dict | None = None) -> tuple[str, ...] | None:
    """The names a constraint may follow on this module (`module.name`): every control's catalog name, then every socket. None when the
    plugin does not list them. A control's name is a guess when its `driver_from_joint` is set."""
    return _info(module_type, _args_text(module_args)).drivers


@dataclasses.dataclass(frozen=True)
class LockedPort:
    """A port the module has once an argument is on: an fkStyle Ribbon's endFollow exists only with `fkStyle`."""
    port: Port
    arg: str


def locked_ports(module_type: str, module_args: dict | None = None) -> tuple[LockedPort, ...]:
    """The ports a module does not have with these arguments but gets when one of its bool arguments is turned on, each with that
    argument. The plugin gives the ports of a set of arguments and nothing says why one is missing, so each unset bool is tried on."""
    args = module_args if isinstance(module_args, dict) else {}
    seen = {(port.outgoing, port.name) for port in ports(module_type, args)}
    found: list[LockedPort] = []
    for spec in spec_for(module_type):
        if spec.kind != BOOL or args.get(spec.key):
            continue
        for port in ports(module_type, {**args, spec.key: True}):
            if (port.outgoing, port.name) not in seen:
                seen.add((port.outgoing, port.name))
                found.append(LockedPort(port, spec.key))
    return tuple(found)


def port_names(module_type: str, module_args: dict | None = None) -> tuple[list[str], list[str]]:
    """(child plug names, socket names) of `ports`."""
    listed = ports(module_type, module_args)
    return [port.name for port in listed if not port.outgoing], [port.name for port in listed if port.outgoing]


def is_matrix_only(module_type: str, module_args: dict | None, plug: str) -> bool:
    """True for a child plug that has no control, so it can only name where its matrix comes from (matrixParentStructure)."""
    return any(port.matrix_only and port.name == plug and not port.outgoing for port in ports(module_type, module_args))


def validate(template_text: str) -> list[Problem] | None:
    """RigModules' read-phase checks on a template's text, errors then warnings (a warning's message starts `warning: `). None when
    the plugin is not loaded. It does not resolve joints or check constraints or loops, so a clean result is not a build."""
    if not available() or _validate_command is None:
        return None
    try:
        report = json.loads(_validate_command(template_text))
    except (AttributeError, RuntimeError, ValueError):
        return None
    problems = [Problem(str(item.get("where", "")), str(item.get("message", ""))) for item in report.get("errors", [])]
    problems += [Problem(str(item.get("where", "")), "warning: " + str(item.get("message", ""))) for item in report.get("warnings", [])]
    return problems
