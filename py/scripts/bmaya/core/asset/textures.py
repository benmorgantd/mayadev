"""textures.json: which texture goes on which mesh, and what each one is for.

The sidecar of a look's textures folder, as the weight files are the sidecar of its skeleton: a model file holds
meshes only, and Load Textures builds the shaders from this file every time a look is put on a rig, so the shading is
always valid whatever the scene held before.

    looks/default/textures/textures.json
    {
      "formatVersion": 2,
      "materials": {
        "gun_mat": {
          "shader": "standardSurface",
          "images": {"albedo": {"file": "gun_albedo.png", "colorSpace": "sRGB"},
                     "packed": {"file": "gun_packed.png", "colorSpace": "Raw"}},
          "slots": {"baseColor": {"image": "albedo"},
                    "occlusion": {"image": "packed", "channel": "r"},
                    "roughness": {"image": "packed", "channel": "g", "invert": true},
                    "metalness": {"image": "packed", "channel": "b"},
                    "opacity": {"image": "albedo", "channel": "a"}}
        }
      },
      "meshes": {"3f2a...": {"meshName": "gun_geo", "material": "gun_mat"}}
    }

A material has images (a file and the colour space it is read in) and slots (what each shader input reads). A slot
names an image and, for a single value such as roughness, which channel of it: one image can feed several slots, and
a packed image says where each value sits. A single value can be adjusted: inverted first, then multiplied by scale and
offset by offset (out = in * scale + offset, or (1 - in) * scale + offset with invert). Colour and normal slots read
the whole image (channel rgb) and take no adjustment.

A mesh is found by its meshId, as skin weights are, so a renamed mesh keeps its textures: meshName is only there for
a person reading the file. Meshes name a material and several can share one. An image's file is a path relative to the
textures folder, so a moved look still finds its files. Format 1 (one file per slot) is still read, and becomes
format 2 the next time it is written. Plain Python, no Maya.
"""

from __future__ import annotations

import dataclasses
import math
import os
import posixpath
import re
import shutil

from . import sourcecontrol, versions
from .project import ProjectError, read_json, write_json

FILE_NAME = "textures.json"
FORMAT_VERSION = 2

# The shaders Load Textures can build, and each one's slots with the colour space of the image that feeds it. Colour
# images are read as sRGB, and data images (a normal map, roughness) as raw values.
SHADERS = {
    "standardSurface": {
        "baseColor": "sRGB",
        "emission": "sRGB",
        "normal": "Raw",
        "roughness": "Raw",
        "metalness": "Raw",
        "opacity": "Raw",
        "occlusion": "Raw",
    },
}
DEFAULT_SHADER = "standardSurface"
COLOR_SPACES = ("sRGB", "Raw")

# What a slot holds: a colour (the whole image), a normal map (the whole image) or one value (a channel of the image).
SLOT_KINDS = {
    "baseColor": "color",
    "emission": "color",
    "normal": "normal",
    "roughness": "scalar",
    "metalness": "scalar",
    "opacity": "scalar",
    "occlusion": "scalar",
}
RGB = "rgb"
SCALAR_CHANNELS = ("r", "g", "b", "a")

# The image files a textures folder holds.
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".exr", ".hdr", ".psd", ".bmp", ".tx")

# The slot word in an image's file name, <asset>_<look>_<part>_<word>.<extension>, and the shader slot it feeds. A
# single-value word (rough, metal, ao) is a greyscale image read from its red channel.
FILE_SLOTS = {
    "albedo": "baseColor",
    "normal": "normal",
    "rough": "roughness",
    "metal": "metalness",
    "emission": "emission",
    "opacity": "opacity",
    "ao": "occlusion",
}
PACKED_WORD = "packed"   # an image that holds several single values, one per channel: see PACKINGS


@dataclasses.dataclass(frozen=True)
class Image:
    """One image file of a material and the colour space it is read in."""

    file: str
    color_space: str = "sRGB"


@dataclasses.dataclass(frozen=True)
class Slot:
    """What one shader input reads: an image of the material, and for a single value which channel of it, with an
    optional adjustment: out = in * scale + offset, or (1 - in) * scale + offset with invert."""

    image: str
    channel: str = RGB
    invert: bool = False
    scale: float = 1.0
    offset: float = 0.0

    @property
    def adjusted(self) -> bool:
        return self.invert or self.scale != 1 or self.offset != 0


# Where the values sit in a packed image, by the name of the layout. Each entry is a slot with its channel and
# adjustment, and its image is filled in when the packing is used. A packing only holds single values.
PACKINGS = {
    "orm": {"occlusion": Slot("", "r"), "roughness": Slot("", "g"), "metalness": Slot("", "b")},
    "gltf": {"roughness": Slot("", "g"), "metalness": Slot("", "b")},
    "metalSmooth": {"metalness": Slot("", "r"), "roughness": Slot("", "a", invert=True)},
}


class TexturesError(RuntimeError):
    """A textures.json that can't be read or doesn't make sense, or a scene whose shading can't be recorded."""


@dataclasses.dataclass(frozen=True)
class Material:
    """One shader: its type, its images by name, and the slots that read them."""

    shader: str = DEFAULT_SHADER
    images: dict[str, Image] = dataclasses.field(default_factory=dict)
    slots: dict[str, Slot] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class MeshEntry:
    """A mesh of the look, by name, and the material it wears."""

    name: str
    material: str


@dataclasses.dataclass
class TextureMap:
    """The whole file: materials by name and meshes by meshId."""

    materials: dict[str, Material] = dataclasses.field(default_factory=dict)
    meshes: dict[str, MeshEntry] = dataclasses.field(default_factory=dict)

    def materials_of(self, mesh_ids) -> list[str]:
        """The names of the materials the given meshIds wear, in file order, each once."""
        used = {self.meshes[mesh_id].material for mesh_id in mesh_ids if mesh_id in self.meshes}
        return [name for name in self.materials if name in used]

    def files(self) -> list[str]:
        """Every image file the map names, sorted, each once."""
        return sorted({image.file for material in self.materials.values() for image in material.images.values()})


def get_path(textures_folder: str) -> str:
    """Where the sidecar of a textures folder is."""
    return os.path.join(textures_folder, FILE_NAME)


def missing_files(texture_map: TextureMap, textures_folder: str) -> list[str]:
    """The image files the map names that aren't in the textures folder."""
    return [file for file in texture_map.files() if not os.path.isfile(os.path.join(textures_folder, *file.split("/")))]


def default_channel(slot: str) -> str:
    """The channel a slot reads when the image is one value per pixel: the whole image for a colour or a normal map,
    the red channel for a single value."""
    return "r" if SLOT_KINDS[slot] == "scalar" else RGB


def check(texture_map: TextureMap) -> None:
    """Raises TexturesError for anything Load Textures couldn't build: an unknown shader or slot, an image that isn't
    a plain relative path or is read in the wrong colour space for its slot, a slot naming an image the material
    doesn't have, a channel or adjustment the slot can't take, occlusion without a base colour, a mesh naming a
    material the file doesn't have."""
    for name, material in texture_map.materials.items():
        if not name or not isinstance(name, str):
            raise TexturesError(f"A material needs a name: {name!r}.")
        if material.shader not in SHADERS:
            raise TexturesError(f"The material {name!r} has the shader {material.shader!r}. "
                                f"Known shaders: {', '.join(SHADERS)}.")
        for key, image in material.images.items():
            _check_image(name, key, image)
        for slot, value in material.slots.items():
            if slot not in SHADERS[material.shader]:
                raise TexturesError(f"The material {name!r} has the slot {slot!r}, which {material.shader} doesn't "
                                    f"have. Its slots: {', '.join(SHADERS[material.shader])}.")
            _check_slot(name, material, slot, value)
        if "occlusion" in material.slots and "baseColor" not in material.slots:
            raise TexturesError(f"The material {name!r} has an occlusion slot and no baseColor: occlusion is "
                                f"multiplied into the base colour.")
    for mesh_id, entry in texture_map.meshes.items():
        if entry.material not in texture_map.materials:
            raise TexturesError(f"The mesh {entry.name!r} ({mesh_id}) wears the material {entry.material!r}, which the "
                                f"file doesn't have.")


def _check_image(material: str, key: str, image: object) -> None:
    where = f"The image {key!r} of the material {material!r}"
    if not key or not isinstance(key, str):
        raise TexturesError(f"The material {material!r} has an image with no name: {key!r}.")
    if not isinstance(image, Image):
        raise TexturesError(f"{where} needs a file and a colour space.")
    _check_file(where, image.file)
    if image.color_space not in COLOR_SPACES:
        raise TexturesError(f"{where} has the colour space {image.color_space!r}. Known: {', '.join(COLOR_SPACES)}.")


def _check_file(where: str, file: object) -> None:
    if not isinstance(file, str) or not file:
        raise TexturesError(f"{where} needs a file name, not {file!r}.")
    if "\\" in file or posixpath.isabs(file) or ":" in file or ".." in file.split("/"):
        raise TexturesError(f"{where} is {file!r}: use a path inside the textures folder, written with '/'.")


def _check_slot(material_name: str, material: Material, slot: str, value: object) -> None:
    where = f"The {slot} of the material {material_name!r}"
    if not isinstance(value, Slot):
        raise TexturesError(f"{where} needs an image, not {value!r}.")
    image = material.images.get(value.image)
    if image is None:
        raise TexturesError(f"{where} reads the image {value.image!r}, which the material doesn't have. "
                            f"Its images: {', '.join(material.images) or 'none'}.")
    scalar = SLOT_KINDS[slot] == "scalar"
    channels = SCALAR_CHANNELS if scalar else (RGB,)
    if value.channel not in channels:
        raise TexturesError(f"{where} reads the channel {value.channel!r}. Its channels: {', '.join(channels)}.")
    if not scalar and value.adjusted:
        raise TexturesError(f"{where} is a {SLOT_KINDS[slot]} and takes no invert, scale or offset.")
    if not isinstance(value.invert, bool):
        raise TexturesError(f"{where} needs invert to be true or false, not {value.invert!r}.")
    for label, number in (("scale", value.scale), ("offset", value.offset)):
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
            raise TexturesError(f"{where} needs {label} to be a number, not {number!r}.")
    if value.scale <= 0:
        raise TexturesError(f"{where} needs a scale above 0, not {value.scale!r}: invert flips the value.")
    if SLOT_KINDS[slot] == "normal" and any(other != slot and other_value.image == value.image
                                           for other, other_value in material.slots.items()):
        raise TexturesError(f"{where} reads the image {value.image!r}, which another slot reads too: a normal map "
                            f"is read on its own.")
    wanted = SHADERS[material.shader][slot]
    if image.color_space != wanted and value.channel != "a":   # alpha is never colour converted
        raise TexturesError(f"{where} reads the image {value.image!r} in {image.color_space}, and a {slot} is read in "
                            f"{wanted}. Use another image for it.")


# ---- the file ---------------------------------------------------------------------------------


def read(path: str) -> TextureMap:
    """Reads and checks a textures.json. Format 1 is migrated. Raises TexturesError for a file that can't be read or
    isn't valid."""
    try:
        data = read_json(path)
    except ProjectError as error:
        raise TexturesError(str(error)) from None
    if not isinstance(data, dict) or data.get("formatVersion") not in (1, FORMAT_VERSION):
        raise TexturesError(f"{path} is not a textures file of format {FORMAT_VERSION} (or 1).")
    unknown = set(data) - {"formatVersion", "materials", "meshes"}
    if unknown:
        raise TexturesError(f"{path} has keys this version doesn't know: {', '.join(sorted(unknown))}.")
    try:
        if data["formatVersion"] == 1:
            materials = {name: _migrate_material(value) for name, value in data.get("materials", {}).items()}
        else:
            materials = {name: _parse_material(value) for name, value in data.get("materials", {}).items()}
        meshes = {mesh_id: MeshEntry(value["meshName"], value["material"])
                  for mesh_id, value in data.get("meshes", {}).items()}
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise TexturesError(f"{path} is malformed: {error!r}.") from None
    texture_map = TextureMap(materials, meshes)
    try:
        check(texture_map)
    except TexturesError as error:
        raise TexturesError(f"{path}: {error}") from None
    return texture_map


_SLOT_KEYS = {"image", "channel", "invert", "scale", "offset"}
_IMAGE_KEYS = {"file", "colorSpace"}
_SLOT_WORDS = {slot: word for word, slot in FILE_SLOTS.items()}


def _parse_material(value: dict) -> Material:
    images = {}
    for key, image in value.get("images", {}).items():
        if set(image) - _IMAGE_KEYS:
            raise ValueError(f"image {key!r} has keys {sorted(set(image) - _IMAGE_KEYS)}")
        images[key] = Image(image["file"], image["colorSpace"])
    slots = {}
    for slot, spec in value.get("slots", {}).items():
        if set(spec) - _SLOT_KEYS:
            raise ValueError(f"slot {slot!r} has keys {sorted(set(spec) - _SLOT_KEYS)}")
        channel = spec.get("channel", default_channel(slot) if slot in SLOT_KINDS else RGB)
        slots[slot] = Slot(spec["image"], channel, spec.get("invert", False), spec.get("scale", 1.0),
                           spec.get("offset", 0.0))
    return Material(value["shader"], images, slots)


def _migrate_material(value: dict) -> Material:
    """A format 1 material (slot -> file) as format 2: one image per file, named after the word of the first slot that
    uses it, and a single value read from the red channel (what a greyscale image has in every channel)."""
    shader = value["shader"]
    images, slots, keys = {}, {}, {}
    for slot, file in value.get("slots", {}).items():
        if shader not in SHADERS or slot not in SHADERS[shader]:
            raise ValueError(f"slot {slot!r} of the shader {shader!r}")
        if file not in keys:
            keys[file] = _SLOT_WORDS.get(slot, slot)
            images[keys[file]] = Image(file, SHADERS[shader][slot])
        slots[slot] = Slot(keys[file], default_channel(slot))
    return Material(shader, images, slots)


def write(path: str, texture_map: TextureMap) -> None:
    """Checks the map and writes it, sorted so a diff shows only what changed."""
    check(texture_map)
    write_json(path, {
        "formatVersion": FORMAT_VERSION,
        "materials": {name: {"shader": material.shader,
                             "images": {key: {"file": image.file, "colorSpace": image.color_space}
                                        for key, image in sorted(material.images.items())},
                             "slots": {slot: _slot_data(value) for slot, value in sorted(material.slots.items())}}
                      for name, material in sorted(texture_map.materials.items())},
        "meshes": {mesh_id: {"meshName": entry.name, "material": entry.material}
                   for mesh_id, entry in sorted(texture_map.meshes.items())},
    })


def _slot_data(slot: Slot) -> dict:
    """A slot as it is written: only what isn't the default."""
    data = {"image": slot.image}
    if slot.channel != RGB:
        data["channel"] = slot.channel
    if slot.invert:
        data["invert"] = True
    if slot.scale != 1:
        data["scale"] = slot.scale
    if slot.offset != 0:
        data["offset"] = slot.offset
    return data


# ---- importing --------------------------------------------------------------------------------

MATERIAL_PART = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


def material_name(asset_name: str, look: str, part: str) -> str:
    """The material the import tool makes for a part of a look: <asset>_<look>_<part>, such as hero_default_body."""
    return f"{asset_name}_{look}_{part}"


def file_name(asset_name: str, look: str, part: str, word: str, extension: str) -> str:
    """The name an imported image gets: <asset>_<look>_<part>_<word><extension>, such as hero_default_body_albedo.png."""
    return f"{material_name(asset_name, look, part)}_{word}{extension.lower()}"


def _packing(packing) -> dict[str, Slot]:
    """The slots a packing sets: a PACKINGS name, or a dict of slot -> Slot. A Slot with no image reads the packed
    image; one can name another image of the material (the alpha of the albedo for opacity)."""
    if isinstance(packing, str):
        if packing not in PACKINGS:
            raise TexturesError(f"{packing!r} is not a packing. The packings: {', '.join(PACKINGS)}.")
        return dict(PACKINGS[packing])
    result = dict(packing or {})
    for slot, value in result.items():
        if SLOT_KINDS.get(slot) != "scalar":
            raise TexturesError(f"A packing sets single values ({', '.join(s for s, k in SLOT_KINDS.items() if k == 'scalar')}), "
                                f"not {slot!r}.")
        if not isinstance(value, Slot):
            raise TexturesError(f"The packing of {slot!r} needs a Slot, not {value!r}.")
    return result


ADJUSTMENTS = ("invert", "scale", "offset")


def _adjust(adjust, slots: dict[str, Slot]) -> dict[str, Slot]:
    """The slots with the given adjustments (slot -> {invert, scale, offset}) put on them. Only the keys given change."""
    result = dict(slots)
    for slot, changes in (adjust or {}).items():
        if slot not in result:
            raise TexturesError(f"There is no {slot} slot to adjust: give it an image first.")
        if SLOT_KINDS[slot] != "scalar":
            raise TexturesError(f"A {slot} takes no invert, scale or offset.")
        unknown = set(changes) - set(ADJUSTMENTS)
        if unknown:
            raise TexturesError(f"The adjustment of {slot!r} has {', '.join(sorted(unknown))}. Known: "
                                f"{', '.join(ADJUSTMENTS)}.")
        result[slot] = dataclasses.replace(result[slot], **changes)
    return result


def import_images(asset, look: str, part: str, sources: dict[str, str], meshes: dict[str, str],
                  packing=None, adjust=None) -> TextureMap:
    """Brings images into a look's textures folder under the naming convention (<asset>_<look>_<part>_<word>,
    FILE_SLOTS), and returns the look's TextureMap with them in it: the material <asset>_<look>_<part>, worn by the
    given meshes (meshId -> name). part names the material (body, head, ...): a look with several materials imports
    each under its own. sources maps a slot word (albedo, normal, rough, ao, ...) to an image file. The word packed is
    an image with several single values in its channels. Each word is the key of its image in the material.

    packing says which slots read which channel: a PACKINGS name (orm, gltf, metalSmooth) or a dict of slot -> Slot
    (a Slot with no image reads the packed image, and one can name another image of the material, such as
    Slot("albedo", "a") for opacity). A packing applies to the images the material has after the import, so it can
    point a slot at a channel of an image imported earlier. adjust maps a slot to the invert, scale or offset to put on
    it (only the keys given change), and works on a slot the material already has, so a later import can adjust
    without bringing an image.

    Every image is copied, never moved or renamed: the artist's own files are left where they are, even one that is
    already in the textures folder. A file the new name replaces, and the
    old file of the same word with another extension, are kept as local versions first. What the folder's existing
    textures.json holds stays: the other materials, the meshes that wear them, and this material's slots that the
    import doesn't set. An imported word takes over the slots it feeds, and a slot of the same material that read the
    image it replaces. A mesh given here moves to this material, and a material no mesh wears any more is dropped from
    the file (its image files stay). The file is not written (assettextures.save_file does). The whole result is
    checked before a file is touched, and raises TexturesError for a part that isn't a plain name, an unknown word,
    packing or slot, a file that isn't there or isn't an image, a slot reading an image the material doesn't have, or a
    textures.json that isn't valid."""
    if not MATERIAL_PART.match(part or ""):
        raise TexturesError(f"{part!r} is not a material name: use letters and digits, starting with a letter "
                            f"(body, head, prop).")
    folder = asset.path("textures", look)
    for word, source in sources.items():
        if word not in FILE_SLOTS and word != PACKED_WORD:
            raise TexturesError(f"{word!r} is not an image kind. The kinds: {', '.join((*FILE_SLOTS, PACKED_WORD))}.")
        if not os.path.isfile(source):
            raise TexturesError(f"The {word} image {source!r} is not a file.")
        if os.path.splitext(source)[1].lower() not in IMAGE_EXTENSIONS:
            raise TexturesError(f"The {word} image {source!r} is not an image type: {', '.join(IMAGE_EXTENSIONS)}.")
    if not (sources or packing or adjust):
        raise TexturesError("Pick at least one image, packing or adjustment.")
    if PACKED_WORD in sources and not packing:
        raise TexturesError(f"A packed image needs a packing: {', '.join(PACKINGS)}, or a dict of slot -> Slot.")
    packed_slots = _packing(packing) if packing else {}
    sidecar = get_path(folder)
    texture_map = read(sidecar) if os.path.isfile(sidecar) else TextureMap()

    name = material_name(asset.name, look, part)
    old = texture_map.materials.get(name, Material())
    images, slots = dict(old.images), dict(old.slots)
    targets = {}
    for word, source in sources.items():
        targets[word] = os.path.join(folder, file_name(asset.name, look, part, word, os.path.splitext(source)[1]))
        slots = {slot: value for slot, value in slots.items() if value.image != word}
        if word == PACKED_WORD:
            images[word] = Image(os.path.basename(targets[word]), "Raw")
        else:
            slot = FILE_SLOTS[word]
            images[word] = Image(os.path.basename(targets[word]), SHADERS[DEFAULT_SHADER][slot])
            slots[slot] = Slot(word, default_channel(slot))
    for slot, value in packed_slots.items():
        slots[slot] = dataclasses.replace(value, image=value.image or PACKED_WORD)
    slots = _adjust(adjust, slots)
    used = {value.image for value in slots.values()}
    texture_map.materials[name] = Material(DEFAULT_SHADER, {key: image for key, image in images.items() if key in used},
                                           slots)
    for mesh_id, mesh_name in meshes.items():
        texture_map.meshes[mesh_id] = MeshEntry(mesh_name, name)
    worn = {entry.material for entry in texture_map.meshes.values()} | {name}
    texture_map.materials = {key: value for key, value in texture_map.materials.items() if key in worn}
    check(texture_map)   # before a file is touched

    os.makedirs(folder, exist_ok=True)
    for word, source in sources.items():
        target = targets[word]
        if not (os.path.exists(target) and os.path.samefile(source, target)):
            _replace_file(asset, folder, source, target)
        prefix = file_name(asset.name, look, part, word, "")
        for other in os.listdir(folder):   # the same word saved before under another extension
            stem, extension = os.path.splitext(other)
            if stem == prefix and other != os.path.basename(target) and extension.lower() in IMAGE_EXTENSIONS:
                _remove_file(asset, os.path.join(folder, other))
    return texture_map


def _replace_file(asset, folder: str, source: str, target: str) -> None:
    existed = os.path.exists(target)
    if existed:
        versions.version(target, asset.root)
        sourcecontrol.current().checkout(target)
    shutil.copy2(source, target)   # a copy: the artist's original is never moved or deleted
    if not existed:
        sourcecontrol.current().add(target)


def _remove_file(asset, path: str) -> None:
    versions.version(path, asset.root)
    sourcecontrol.current().checkout(path)
    os.remove(path)
