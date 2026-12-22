"""Rig templates and skeletons for the tests that build rigs, and the GUI checks. Nothing here imports Maya: the
builders take `cmds`, with the RigModules plugin loaded."""

import json


def _template(name, modules):
    return {"rigVersion": 1, "rigTemplateName": name, "rigName": "game", "rigAuthor": "tests", "rigModules": modules}


def spine_template(name):
    """A rig "game" with one FK spine over the joints spine1 and spine2."""
    return _template(name, [
        {"moduleType": "FkChain", "name": "spine_00_M_MOD", "shapeType": "Box",
         "moduleArgs": {"joints": [["Center", "spine1"], ["Center", "spine2"]]}},
    ])


def spine_arm_template(name):
    """spine_template with a left arm under the spine's end, mirrored to the right."""
    template = spine_template(name)
    template["rigModules"].append(
        {"moduleType": "FkChain", "name": "arm_00_L_MOD", "side": "Left", "shapeType": "Circle", "mirror": True,
         "moduleArgs": {"joints": [["Left", "arm"]]}, "parentStructure": {"start": "spine_00_M_MOD.end"}})
    return template


def write_json(path, data):
    """Writes data to path as JSON and returns the path."""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    return path


def spine_skeleton(cmds, name="{usage}_00_M_JNT"):
    """The two-joint chain spine_template is built on. `name` may use {usage} and {index}."""
    joints = []
    for index, usage in enumerate(("spine1", "spine2")):
        if joints:
            cmds.select(joints[-1], replace=True)
        else:
            cmds.select(clear=True)
        joint = cmds.joint(name=name.format(usage=usage, index=index), position=(0, index * 2, 0))
        cmds.rigJointMarkup(joint, usage=usage, side="Center", export=True, skin=True)
        joints.append(joint)
    return joints


def spine_arm_skeleton(cmds, namespace):
    """A spine and a left and right arm for spine_arm_template, in a new namespace."""
    cmds.namespace(add=namespace)
    cmds.select(clear=True)
    spine1 = cmds.joint(name=f":{namespace}:spine1_00_M_JNT", position=(0, 10, 0))
    cmds.rigJointMarkup(spine1, usage="spine1", side="Center", export=True, skin=True)
    spine2 = cmds.joint(name=f":{namespace}:spine2_00_M_JNT", position=(0, 12, 0))
    cmds.rigJointMarkup(spine2, usage="spine2", side="Center", export=True, skin=True)
    joints = [spine1, spine2]
    for side, x in (("Left", 2), ("Right", -2)):
        cmds.select(spine2, replace=True)
        joint = cmds.joint(name=f":{namespace}:arm_00_{side[0]}_JNT", position=(x, 12, 0))
        cmds.rigJointMarkup(joint, usage="arm", side=side, export=True, skin=True)
        joints.append(joint)
    return joints


def build_spine_arm_rig(cmds, asset_id, template):
    """Builds the template file on a new spine_arm_skeleton, in the namespace of the asset's name."""
    name = asset_id.split("\\")[-1]
    joints = spine_arm_skeleton(cmds, f"skel_{name}")
    cmds.createRigFromTemplate(*joints, template=template, asset=asset_id, namespace=name)
    cmds.select(clear=True)
