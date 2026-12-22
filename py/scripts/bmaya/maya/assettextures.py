"""Reads a rig scene's shading into a textures.json and builds the shading from one (bmaya.core.asset.textures).

A look's model file holds meshes only. The textures sidecar says which image goes on which mesh and what it is for
(baseColor, normal, ...), keyed by meshId. save records it from the scene, and apply builds the shaders again from it,
every time a look is put on a rig, so a mesh never wears a shader the file doesn't describe. The shaders it builds are
tagged, and the next apply removes them first.

Only standardSurface is built and read. Each image of a material is one file node, however many slots read it. A colour
reads its outColor. A single value (roughness, metalness, opacity, occlusion) reads one channel of the image
(outColorR, outColorG, outColorB or outAlpha), through a remapValue when the slot inverts, scales or offsets it. A
normal map goes through a bump2d. Occlusion has no shader input: a multiplyDivide multiplies it into the base colour,
so it shows in the viewport. A network that is none of these (a colour correct, a ramp) is reported and left out, not
guessed at.
"""

from __future__ import annotations

import dataclasses
import os
import shutil

import maya.cmds as cmds

import bmaya.core.asset
import bmaya.core.asset.sourcecontrol
import bmaya.core.asset.textures
import bmaya.core.asset.versions
import bmaya.core.log
import bmaya.core.nodenames

from bmaya.core.asset.textures import Image, Material, MeshEntry, Slot, TextureMap, TexturesError
from bmaya.core.util.paths import forward_slashes

MATERIAL_TAG = "bmayaTextureMaterial"   # on every shading engine this module builds
BUILT_TYPES = ("standardSurface", "file", "place2dTexture", "bump2d", "remapValue", "multiplyDivide")

# slot -> the shader plug it feeds. Occlusion has none: it is multiplied into baseColor.
SHADER_PLUGS = {
    "baseColor": "baseColor",
    "emission": "emissionColor",
    "opacity": "opacity",
    "roughness": "specularRoughness",
    "metalness": "metalness",
    "normal": "normalCamera",   # through a bump2d in tangent space mode
}
# A slot's channel -> the file node output that carries it, and the names Maya may report an output by -> channel.
CHANNEL_PLUGS = {"r": "outColorR", "g": "outColorG", "b": "outColorB", "a": "outAlpha"}
PLUG_CHANNELS = {"outColorR": "r", "ocr": "r", "outColorG": "g", "ocg": "g", "outColorB": "b", "ocb": "b",
                 "outAlpha": "a", "oa": "a"}
PLACE_2D_PLUGS = ("coverage", "translateFrame", "rotateFrame", "mirrorU", "mirrorV", "stagger", "wrapU", "wrapV",
                  "repeatUV", "offset", "rotateUV", "noiseUV", "vertexUvOne", "vertexUvTwo", "vertexUvThree",
                  "vertexCameraOne")
EPSILON = 1e-6


@dataclasses.dataclass
class ApplyReport:
    """What apply did: the meshes it textured, the meshes of the scene the file has no entry for, the entries with no
    mesh in the scene, and the image files the file names that aren't in the textures folder."""

    applied: list[str] = dataclasses.field(default_factory=list)
    unlisted: list[str] = dataclasses.field(default_factory=list)
    orphans: list[str] = dataclasses.field(default_factory=list)
    missing_files: list[str] = dataclasses.field(default_factory=list)


# ---- reading the scene -----------------------------------------------------------------------


def read_scene(meshes: dict[str, str], textures_folder: str, copy_in: bool = False) -> TextureMap:
    """The shading of the meshes (meshId -> mesh transform) as a TextureMap. A mesh with no material, or none that has
    a texture in it, gets no entry. Every image must be inside textures_folder: with copy_in the ones outside are
    copied in (an existing file of the same name is never overwritten), otherwise they are an error that names them.
    Raises TexturesError, and changes nothing, when nothing could be recorded or a file is outside the folder."""
    texture_map = TextureMap()
    outside: dict[str, str] = {}
    by_shader: dict[str, str] = {}
    for mesh_id, mesh in sorted(meshes.items(), key=lambda item: item[1]):
        shader = _shader_of(mesh)
        if shader is None:
            continue
        material = _read_shader(shader, mesh, textures_folder, outside)
        if not material.slots:
            continue
        name = bmaya.core.nodenames.leaf_name(shader)
        if name in by_shader and by_shader[name] != shader:
            raise TexturesError(f"Two different shaders are both called {name!r}: {by_shader[name]} and {shader}. "
                                f"Rename one, because a material is found by name.")
        by_shader[name] = shader
        if texture_map.materials.setdefault(name, material) != material:
            raise TexturesError(f"The meshes that wear {shader} don't agree on its textures.")
        texture_map.meshes[mesh_id] = MeshEntry(bmaya.core.nodenames.leaf_name(mesh), name)
    if not texture_map.meshes:
        raise TexturesError("No marked mesh has a standardSurface material with a texture file on it, so there is "
                            "nothing to record.")
    if outside:
        if not copy_in:
            raise TexturesError(f"These texture files are outside {textures_folder}: "
                                + ", ".join(sorted(outside)) + ". Copy them in, or save with copy_in=True.")
        os.makedirs(textures_folder, exist_ok=True)
        for source in sorted(outside):
            _copy_in(source, os.path.join(textures_folder, outside[source]))
    bmaya.core.asset.textures.check(texture_map)
    return texture_map


def _shader_of(mesh: str) -> str | None:
    """The standardSurface on a mesh, or None. A mesh on other shaders is reported, and one on the default shading
    group has none."""
    shapes = cmds.listRelatives(mesh, shapes=True, type="mesh", noIntermediate=True, fullPath=True) or []
    engines = [engine for engine in dict.fromkeys(cmds.listConnections(shapes, type="shadingEngine") or [])
               if engine != "initialShadingGroup"]
    if not engines:
        return None
    if len(engines) > 1:
        bmaya.core.log.warning(f"{mesh} has {len(engines)} materials: only {engines[0]} is recorded.")
    shaders = cmds.listConnections(engines[0] + ".surfaceShader", source=True, destination=False) or []
    if not shaders:
        return None
    if cmds.nodeType(shaders[0]) != "standardSurface":
        bmaya.core.log.warning(f"{mesh} wears {shaders[0]} ({cmds.nodeType(shaders[0])}): only standardSurface is "
                               f"recorded, so it gets no textures.")
        return None
    return shaders[0]


def _read_shader(shader: str, mesh: str, textures_folder: str, outside: dict[str, str]) -> Material:
    """The images and slots of a standardSurface, in the shapes apply builds. Each file node is one image, however
    many slots read it."""
    reader = _SceneReader(shader, mesh)
    for slot in bmaya.core.asset.textures.SHADERS[bmaya.core.asset.textures.DEFAULT_SHADER]:
        reader.read(slot)
    images = {}
    for key, file_node in reader.nodes.items():
        spaces = reader.spaces.get(key) or ["sRGB"]
        images[key] = Image(_folder_relative(file_node, textures_folder, outside), spaces[0])
    return Material(bmaya.core.asset.textures.DEFAULT_SHADER, images, reader.slots)


class _SceneReader:
    """Reads the slots of one shader. nodes maps an image key to its file node, and spaces the colour space each
    image's slots need (the first of them is the image's)."""

    def __init__(self, shader: str, mesh: str):
        self.shader, self.mesh = shader, mesh
        self.slots: dict[str, Slot] = {}
        self.nodes: dict[str, str] = {}
        self.spaces: dict[str, list[str]] = {}

    def read(self, slot: str) -> None:
        if slot == "occlusion":
            return   # read with the base colour it is multiplied into
        kind = bmaya.core.asset.textures.SLOT_KINDS[slot]
        plug = f"{self.shader}.{SHADER_PLUGS[slot]}"
        source = self._source(plug + "R" if slot == "opacity" else plug)
        if source is None:
            return
        if kind == "color":
            if slot == "baseColor" and cmds.nodeType(source[0]) == "multiplyDivide":
                self._read_occlusion(source[0])
            else:
                self._color(slot, source)
        elif kind == "normal":
            self._normal(slot, source[0])
        else:
            self._scalar(slot, source)

    def _source(self, plug: str) -> tuple[str, str] | None:
        found = cmds.listConnections(plug, source=True, destination=False, plugs=True) or []
        return tuple(found[0].split(".", 1)) if found else None

    def _warn(self, slot: str, source: str) -> None:
        bmaya.core.log.warning(f"The {slot} of {self.shader} on {self.mesh} comes from {source} "
                               f"({cmds.nodeType(source)}), which is not one of the shapes a textures file builds, so "
                               f"it is not recorded.")

    def _image(self, slot: str, file_node: str, channel: str) -> str:
        """The key of the image a file node is, adding it the first time. A key is the node's name without the
        material's, or the slot's word when the node was named by hand."""
        key = next((key for key, node in self.nodes.items() if node == file_node), None)
        if key is None:
            prefix = bmaya.core.nodenames.leaf_name(self.shader) + "_"
            key = bmaya.core.nodenames.leaf_name(file_node)
            if not (key.startswith(prefix) and len(key) > len(prefix)):
                key = {value: word for word, value in bmaya.core.asset.textures.FILE_SLOTS.items()}[slot]
            else:
                key = key[len(prefix):]
            while key in self.nodes:
                key += "_"
            self.nodes[key] = file_node
        if channel != "a":   # alpha is never colour converted
            self.spaces.setdefault(key, []).append(bmaya.core.asset.textures.SHADERS["standardSurface"][slot])
        return key

    def _color(self, slot: str, source: tuple[str, str]) -> None:
        if cmds.nodeType(source[0]) != "file":
            return self._warn(slot, source[0])
        self.slots[slot] = Slot(self._image(slot, source[0], bmaya.core.asset.textures.RGB))

    def _normal(self, slot: str, bump: str) -> None:
        if cmds.nodeType(bump) != "bump2d":
            return self._warn(slot, bump)
        source = self._source(bump + ".bumpValue")
        if source is None or cmds.nodeType(source[0]) != "file":
            return self._warn(slot, source[0] if source else bump)
        self.slots[slot] = Slot(self._image(slot, source[0], bmaya.core.asset.textures.RGB))

    def _scalar(self, slot: str, source: tuple[str, str]) -> None:
        """A single value: a channel of a file node, straight or through the remapValue apply builds for an
        adjustment."""
        node, attribute = source
        invert, scale, offset = False, 1.0, 0.0
        if cmds.nodeType(node) == "remapValue":
            adjustment = _read_remap(node)
            inner = self._source(node + ".inputValue")
            if adjustment is None or inner is None:
                return self._warn(slot, node)
            (invert, scale, offset), (node, attribute) = adjustment, inner
        if cmds.nodeType(node) != "file" or attribute not in PLUG_CHANNELS:
            return self._warn(slot, node)
        channel = PLUG_CHANNELS[attribute]
        self.slots[slot] = Slot(self._image(slot, node, channel), channel, invert, scale, offset)

    def _read_occlusion(self, multiply: str) -> None:
        """The base colour is the multiplyDivide apply builds for occlusion: the colour image in input1, the
        occlusion channel in input2."""
        colour = self._source(multiply + ".input1")
        occlusion = self._source(multiply + ".input2X")
        if (cmds.getAttr(multiply + ".operation") != 1 or colour is None or occlusion is None
                or cmds.nodeType(colour[0]) != "file"
                or any(self._source(f"{multiply}.input2{axis}") != occlusion for axis in "YZ")):
            return self._warn("baseColor", multiply)
        self._color("baseColor", colour)
        self._scalar("occlusion", occlusion)


def _read_remap(node: str) -> tuple[bool, float, float] | None:
    """invert, scale and offset of a remapValue that is the straight 0 to 1 line apply builds, or None for any other.
    A range that falls is an inverted one."""
    if (abs(cmds.getAttr(node + ".inputMin")) > EPSILON or abs(cmds.getAttr(node + ".inputMax") - 1) > EPSILON
            or len(cmds.getAttr(node + ".value", multiIndices=True) or []) != 2
            or cmds.getAttr(node + ".value[0].value_Position") != 0 or cmds.getAttr(node + ".value[0].value_FloatValue") != 0
            or cmds.getAttr(node + ".value[1].value_Position") != 1 or cmds.getAttr(node + ".value[1].value_FloatValue") != 1):
        return None
    low, high = cmds.getAttr(node + ".outputMin"), cmds.getAttr(node + ".outputMax")
    if abs(high - low) < EPSILON:
        return None
    return (True, low - high, high) if low > high else (False, high - low, low)


def _folder_relative(file_node: str, textures_folder: str, outside: dict[str, str]) -> str:
    """The file node's image as a path relative to the textures folder, written with '/'. An image outside the folder
    goes into outside (source -> the name it would be copied in as), and its bare file name is returned."""
    path = os.path.normpath(cmds.getAttr(file_node + ".fileTextureName"))
    folder = os.path.normpath(textures_folder)
    relative = os.path.relpath(path, folder) if os.path.splitdrive(path)[0].lower() == os.path.splitdrive(folder)[0].lower() \
        else os.pardir
    if relative.startswith(os.pardir):
        name = os.path.basename(path)
        outside[path] = name
        return name
    return forward_slashes(relative)


def _copy_in(source: str, target: str) -> None:
    if not os.path.isfile(source):
        raise TexturesError(f"Can't copy {source} in: it isn't a file.")
    if os.path.exists(target):
        if os.path.samefile(source, target):
            return
        raise TexturesError(f"Can't copy {source} in: {target} is another file with the same name.")
    shutil.copy2(source, target)


def save_file(asset: bmaya.core.asset.Asset, look: str, texture_map: TextureMap) -> str:
    """Writes the look's textures.json. An existing one is kept as a local version and checked out first, and a new
    one is added to source control (only that file, never the images beside it). Returns the path."""
    path = bmaya.core.asset.textures.get_path(asset.path("textures", look))
    existing = os.path.exists(path)
    if existing:
        bmaya.core.asset.versions.version(path, asset.root)
        bmaya.core.asset.sourcecontrol.current().checkout(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bmaya.core.asset.textures.write(path, texture_map)
    if not existing:
        bmaya.core.asset.sourcecontrol.current().add(path)
    return path


# ---- building the shading --------------------------------------------------------------------


def apply(texture_map: TextureMap, meshes: dict[str, str], textures_folder: str, namespace: str = "") -> ApplyReport:
    """Builds the shading of the meshes (meshId -> mesh transform) from the map, in the namespace. The shaders this
    module built in the namespace before are removed first, so the result is only what the file says. A mesh with no
    entry keeps what it has, and is listed in the report. Nothing here fails for a missing image: the file node is
    still made, so the path is there to fix, and the report lists it."""
    report = ApplyReport()
    report.unlisted = sorted(bmaya.core.nodenames.leaf_name(mesh) for mesh_id, mesh in meshes.items() if mesh_id not in texture_map.meshes)
    report.orphans = sorted(entry.name for mesh_id, entry in texture_map.meshes.items() if mesh_id not in meshes)
    report.missing_files = bmaya.core.asset.textures.missing_files(texture_map, textures_folder)
    remove_materials(namespace)
    wanted = [mesh_id for mesh_id in texture_map.meshes if mesh_id in meshes]
    release_meshes([meshes[mesh_id] for mesh_id in wanted])
    current = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    if namespace:
        cmds.namespace(setNamespace=":" + namespace.strip(":"))
    try:
        engines = {name: _build_material(name, texture_map.materials[name], textures_folder)
                   for name in texture_map.materials_of(wanted)}
    finally:
        cmds.namespace(setNamespace=current)
    for mesh_id in wanted:
        cmds.sets(meshes[mesh_id], edit=True, forceElement=engines[texture_map.meshes[mesh_id].material])
        report.applied.append(meshes[mesh_id])
    return report


def remove_materials(namespace: str = "") -> list[str]:
    """Deletes the materials apply built in the namespace: each tagged shading engine with its shader and the file,
    place2dTexture, bump2d, remapValue and multiplyDivide nodes feeding it. A mesh on one falls back to the default
    shading group. Returns the shading engines removed."""
    pattern = f"{namespace.strip(':')}:*" if namespace else "*"
    engines = [engine for engine in cmds.ls(pattern, type="shadingEngine") or [] if cmds.attributeQuery(MATERIAL_TAG, node=engine, exists=True)]
    for engine in engines:
        built = [node for node in cmds.listHistory(engine) or [] if cmds.nodeType(node) in BUILT_TYPES]
        cmds.delete(engine)
        built = [node for node in built if cmds.objExists(node)]
        if built:
            cmds.delete(built)
    return engines


def release_meshes(meshes: list[str]) -> list[str]:
    """Puts each mesh on the default shading group, and deletes the shading engines that leaves empty with their shader
    and file nodes, so what the textures file builds replaces a material someone made by hand instead of sitting
    beside it. An engine another mesh still wears is kept. Returns the engines deleted."""
    engines = []
    for mesh in meshes:
        shapes = cmds.listRelatives(mesh, shapes=True, type="mesh", noIntermediate=True, fullPath=True) or []
        for engine in dict.fromkeys(cmds.listConnections(shapes, type="shadingEngine") or []):
            if engine != "initialShadingGroup":
                cmds.sets(mesh, edit=True, forceElement="initialShadingGroup")
                engines.append(engine)
    deleted = []
    for engine in dict.fromkeys(engines):
        if cmds.sets(engine, query=True):
            continue
        built = [node for node in cmds.listHistory(engine) or [] if cmds.nodeType(node) in BUILT_TYPES]
        cmds.delete(engine)
        built = [node for node in built if cmds.objExists(node)]
        if built:
            cmds.delete(built)
        deleted.append(engine)
    return deleted


def _build_material(name: str, material: Material, textures_folder: str) -> str:
    """One standardSurface and its shading engine, with a file node per image and the nodes each slot needs. Returns
    the shading engine."""
    shader = cmds.shadingNode(material.shader, asShader=True, name=name)
    engine = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
    cmds.addAttr(engine, longName=MATERIAL_TAG, attributeType="bool")
    cmds.connectAttr(shader + ".outColor", engine + ".surfaceShader")
    normal_image = material.slots["normal"].image if "normal" in material.slots else None
    files = {key: _build_file(f"{name}_{key}", os.path.join(textures_folder, *image.file.split("/")),
                              image.color_space, normal=key == normal_image)
             for key, image in material.images.items()}
    for slot, value in material.slots.items():
        if slot == "occlusion":
            continue   # multiplied into the base colour
        file_node = files[value.image]
        kind = bmaya.core.asset.textures.SLOT_KINDS[slot]
        if kind == "normal":
            bump = cmds.shadingNode("bump2d", asUtility=True, name=f"{name}_normalBump")
            cmds.setAttr(bump + ".bumpInterp", 1)   # tangent space normals
            cmds.connectAttr(f"{file_node}.outAlpha", bump + ".bumpValue")
            cmds.connectAttr(bump + ".outNormal", f"{shader}.{SHADER_PLUGS[slot]}")
        elif kind == "color":
            colour = f"{file_node}.outColor"
            if slot == "baseColor" and "occlusion" in material.slots:
                colour = _build_occlusion(name, material.slots["occlusion"], colour, files)
            cmds.connectAttr(colour, f"{shader}.{SHADER_PLUGS[slot]}")
        else:
            value_plug = _scalar_plug(name, slot, value, files)
            if slot == "opacity":   # a colour on the shader: the value goes in all three channels
                for axis in "RGB":
                    cmds.connectAttr(value_plug, f"{shader}.opacity{axis}")
            else:
                cmds.connectAttr(value_plug, f"{shader}.{SHADER_PLUGS[slot]}")
    if "emission" in material.slots:
        cmds.setAttr(shader + ".emission", 1)   # the emission colour does nothing at weight 0
    return engine


def _scalar_plug(name: str, slot: str, value: Slot, files: dict[str, str]) -> str:
    """The plug that carries a single value: the channel of its image, through a remapValue when it is adjusted
    (out = in * scale + offset, or (1 - in) * scale + offset when inverted)."""
    plug = f"{files[value.image]}.{CHANNEL_PLUGS[value.channel]}"
    if not value.adjusted:
        return plug
    remap = cmds.shadingNode("remapValue", asUtility=True, name=f"{name}_{slot}_adjust")
    low, high = value.offset, value.offset + value.scale
    cmds.setAttr(remap + ".outputMin", high if value.invert else low)
    cmds.setAttr(remap + ".outputMax", low if value.invert else high)
    cmds.connectAttr(plug, remap + ".inputValue")
    return remap + ".outValue"


def _build_occlusion(name: str, value: Slot, colour_plug: str, files: dict[str, str]) -> str:
    """The base colour times the occlusion in every channel. Occlusion has no shader input, so this is how it shows."""
    multiply = cmds.shadingNode("multiplyDivide", asUtility=True, name=f"{name}_occlusion")
    cmds.setAttr(multiply + ".operation", 1)
    cmds.connectAttr(colour_plug, multiply + ".input1")
    plug = _scalar_plug(name, "occlusion", value, files)
    for axis in "XYZ":
        cmds.connectAttr(plug, f"{multiply}.input2{axis}")
    return multiply + ".output"


def _build_file(name: str, path: str, color_space: str, normal: bool = False) -> str:
    """A file node and its place2dTexture. A normal map takes its alpha as luminance, which is what the bump2d reads;
    every other image's alpha is its own."""
    file_node = cmds.shadingNode("file", asTexture=True, name=name)
    place = cmds.shadingNode("place2dTexture", asUtility=True, name=name + "_place")
    for plug in PLACE_2D_PLUGS:
        cmds.connectAttr(f"{place}.{plug}", f"{file_node}.{plug}")
    cmds.connectAttr(place + ".outUV", file_node + ".uvCoord")
    cmds.connectAttr(place + ".outUvFilterSize", file_node + ".uvFilterSize")
    cmds.setAttr(file_node + ".fileTextureName", forward_slashes(path), type="string")
    cmds.setAttr(file_node + ".colorSpace", color_space, type="string")
    cmds.setAttr(file_node + ".alphaIsLuminance", normal)
    return file_node
