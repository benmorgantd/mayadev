"""A fake `cmds` for the pose solver editor's tests: solvers held in a dict, the RigModules pose commands implemented as
docs/commands.md describes them, and every call recorded in `calls`. Plain Python, shared by the model and view tests."""

import json


def reason(driver, plug):
    return f"driver {driver} depends on {plug}'s child plug or is on its module, so a fixup there would make a dependency cycle"


class FakeSolver:
    def __init__(self, mode="matrix", status="ok", drivers=("armFk_00_L_MOD.start",), targets=("deltoid_00_L_MOD.start",)):
        self.mode = mode
        self.status = status
        self.drivers = list(drivers)
        self.targets = list(targets)
        self.poses = []          # the pose file's entries
        self.weights = {}
        self.driver_specs = None   # [{source, space, weight}] once an edit or a test sets them; else derived from drivers


DEFAULT_PLUGS = ("a_00_L_MOD.start", "deltoid_00_L_MOD.start", "deltoidHelper_00_L_MOD.start", "elbowHelper_00_L_MOD.start",
                 "foot_00_L_MOD.start", "spine_00_M_MOD.start", "x_00_L_MOD.start")
DEFAULT_DRIVERS = ("armFk_00_L_MOD.start", "spine_00_M_MOD.end", "spine_00_M_MOD.spine_00_M")


class FakeCommands:
    def __init__(self):
        self.solvers = {}
        self.calls = []
        self.attrs = {}          # plug -> value
        self.locked = set()      # plugs setAttr refuses, as it does a locked or connected channel
        self.ghosts = []         # namespaces whose ghosts show
        self.chunks = []         # ("open", name) / ("close",)
        self.ghost_names = []    # ghost nodes showRigPoseSolvers makes, without namespace and _ghost
        self.remaps = {}         # remap node -> the channels getRigRemap returns
        self.fail_with = None    # a RuntimeError message the next pose command raises
        self.plugs = list(DEFAULT_PLUGS)     # the child plugs that have a control (getRigPoseSolverCandidates)
        self.driver_ids = list(DEFAULT_DRIVERS)   # the matrix drivers the query offers when targets are given
        self.downstream = {}     # plug id -> the driver ids that depend on it (a fixup there would be a cycle)
        self.candidates_fail = None   # a RuntimeError message getRigPoseSolverCandidates raises
        self.selection = []      # what select() was last given

    def add_solver(self, node, **kwargs):
        self.solvers[node] = FakeSolver(**kwargs)
        return self.solvers[node]

    def _record(self, command, /, *args, **flags):
        self.calls.append((command, args, flags))
        if self.fail_with:
            message, self.fail_with = self.fail_with, None
            raise RuntimeError(message)

    def called(self, name):
        return [(args, flags) for call, args, flags in self.calls if call == name]

    # scene
    def ls(self, pattern=None, type=None):
        if type == "rigControlNode":
            return [f"{ns}:{name}_ghost" for ns in self.ghosts for name in self.ghost_names] if pattern else []
        if type == "rigRemap":
            return list(self.remaps)
        return list(self.solvers) if type == "rigPoseSolver" else []

    def getRigRemap(self, node):
        return json.dumps(self.remaps[node])

    def objExists(self, plug):
        return plug in self.attrs

    def attributeQuery(self, name, node=None, listEnum=False):
        return ["gaussian:inverseQuadratic:linear"] if name == "kernel" else ["Circle:Sphere:Pivot"]

    def getAttr(self, plug):
        return self.attrs.get(plug, 0 if plug.endswith((".kernel", ".radius")) else 1)

    def setAttr(self, plug, value):
        self.calls.append(("setAttr", (plug, value), {}))
        if plug in self.locked:
            raise RuntimeError(f"setAttr: The attribute '{plug}' is locked or connected and cannot be modified.")
        self.attrs[plug] = value

    def undoInfo(self, openChunk=False, closeChunk=False, chunkName=""):
        self.chunks.append(("open", chunkName) if openChunk else ("close",))

    # RigModules
    def getRigPoseSolver(self, node):
        if node not in self.solvers:
            raise RuntimeError(f"No object matches name: {node}")
        solver = self.solvers[node]
        return json.dumps({"name": node, "mode": solver.mode, "status": solver.status,
                           "drivers": [{"source": d} for d in solver.drivers], "targets": list(solver.targets),
                           "driverSpecs": solver.driver_specs or [{"source": d, "space": "", "weight": 1.0} for d in solver.drivers],
                           "weights": solver.weights, "poses": {"version": 1, "poses": solver.poses}})

    def select(self, nodes, replace=False):
        self.calls.append(("select", (nodes,), {"replace": replace}))
        self.selection = list(nodes)

    def getRigPoseSolverCandidates(self, namespace=None, driver=None, target=None, space=None, solver=None, mode=None):
        self.calls.append(("getRigPoseSolverCandidates", (), {"namespace": namespace, "driver": driver, "target": target,
                                                              "space": space, "solver": solver, "mode": mode}))   # a read: fail_with is for the pose commands
        if self.candidates_fail:
            raise RuntimeError(self.candidates_fail)
        owner = {plug: node.rpartition(":")[2] for node, other in self.solvers.items() if node != solver for plug in other.targets}
        asked = list(driver or []) + list(space or [])
        targets = []
        for plug in sorted(self.plugs):
            loops = [d for d in asked if d in self.downstream.get(plug, ())]
            targets.append({"id": plug, "control": f"{namespace}:{plug.partition('.')[0][:-4]}_CTRL", "solver": owner.get(plug, ""),
                            "loopsWith": loops, "reason": "; ".join(reason(d, plug) for d in loops)})
        result = {"targets": targets}
        if target:
            blocked = {d: plug for plug in target for d in self.downstream.get(plug, ())}
            modules = {plug.partition(".")[0] for plug in target}
            result["drivers"] = [d for d in self.driver_ids if d not in blocked and d.partition(".")[0] not in modules]
            result["blockedDrivers"] = [{"id": d, "target": plug, "reason": reason(d, plug)} for d, plug in blocked.items()]
        return json.dumps(result)

    def deleteRigPoseSolver(self, node):
        self._record("deleteRigPoseSolver", node)
        if node not in self.solvers:
            raise RuntimeError(f"No object matches name: {node}")
        del self.solvers[node]
        return [node]

    def editRigPoseSolver(self, node, drivers=None, target=None):
        self._record("editRigPoseSolver", node, drivers=drivers, target=target)
        solver = self.solvers[node]
        old_drivers = list(solver.drivers)
        if drivers is not None:
            specs = json.loads(drivers)
            solver.drivers = [d["source"] for d in specs]
            solver.driver_specs = specs
        if target is not None:
            solver.targets = list(target)
        recapture = [p["name"] for p in solver.poses if p.get("drivers")] if solver.drivers != old_drivers else []
        return json.dumps({"name": node, "warnings": [], "recapture": recapture, "droppedDrivers": [], "droppedTargets": []})

    def setRigPose(self, node, pose=None, capture=False, combo=None, fixups=None, controlPose=None, fromControls=False):
        self._record("setRigPose", node, pose=pose, capture=capture, combo=combo, fixups=fixups, controlPose=controlPose,
                     fromControls=fromControls)
        solver = self.solvers[node]
        existing = next((p for p in solver.poses if p["name"] == pose), None)
        if existing and not capture:
            raise RuntimeError(f"{pose} is already a pose")
        if combo and not capture:
            raise RuntimeError("combo needs capture")
        entry = existing or {"name": pose}
        if existing is None:
            solver.poses.append(entry)
        if capture:
            if combo:
                entry["combo"] = list(combo)
                entry["fixups"] = {solver.targets[0]: {"translate": [0, 0.1, 0]}}
            else:
                entry["drivers"] = {solver.drivers[0]: {"rotate": [0, 0, 90]}}
                entry["controlPose"] = {"armFk_00_L_CTRL": {"rotateZ": 90}}
        solver.weights[pose] = 1.0 if capture else 0.0
        return pose

    def removeRigPose(self, node, pose=None):
        self._record("removeRigPose", node, pose=pose)
        solver = self.solvers[node]
        if any(pose in p.get("combo", []) for p in solver.poses):
            raise RuntimeError("a combo names it")
        solver.poses = [p for p in solver.poses if p["name"] != pose]
        solver.weights.pop(pose, None)

    def renameRigPose(self, node, pose=None, name=None):
        self._record("renameRigPose", node, pose=pose, name=name)
        solver = self.solvers[node]
        for entry in solver.poses:
            if entry["name"] == pose:
                entry["name"] = name
            if pose in entry.get("combo", []):
                entry["combo"] = [name if c == pose else c for c in entry["combo"]]
        solver.weights[name] = solver.weights.pop(pose, 0.0)
        return name

    def mirrorRigSolverPose(self, node, pose=None, toSolver=None):
        self._record("mirrorRigSolverPose", node, pose=pose, toSolver=toSolver)
        source = next(p for p in self.solvers[node].poses if p["name"] == pose)
        target = self.solvers[toSolver]
        target.poses = [p for p in target.poses if p["name"] != pose] + [json.loads(json.dumps(source))]
        return pose

    def saveRigSolverPoses(self, node, file=None):
        self._record("saveRigSolverPoses", node, file=file)
        return file

    def loadRigSolverPoses(self, node, file=None):
        self._record("loadRigSolverPoses", node, file=file)
        return "idMismatch" if "other" in file else "ok"

    def createRigPoseSolvers(self, solvers=None, namespace=None, templateFile=None):
        self._record("createRigPoseSolvers", solvers=solvers, namespace=namespace, templateFile=templateFile)
        made = []
        for entry in json.loads(solvers):
            node = f"{namespace}:{entry['name']}" if namespace else entry["name"]
            made_solver = self.add_solver(node, mode=entry.get("mode", "matrix"), status="", drivers=[d["source"] for d in entry["drivers"]],
                                          targets=entry["targets"])
            made_solver.driver_specs = [{"source": d["source"], "space": d.get("space", ""), "weight": d.get("weight", 1.0)}
                                        for d in entry["drivers"]]
            made.append(node)
        return made

    def showRigPoseSolvers(self, namespace=None):
        self._record("showRigPoseSolvers", namespace=namespace)
        if namespace not in self.ghosts:
            self.ghosts.append(namespace)
        return [f"{namespace}:ghost"]

    def hideRigPoseSolvers(self, namespace=None):
        self._record("hideRigPoseSolvers", namespace=namespace)
        if namespace in self.ghosts:
            self.ghosts.remove(namespace)
        return []
