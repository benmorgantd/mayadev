"""The Pose Solvers editor window (RigModules D98): author a rig's pose solver poses. Qt only; the model is
bmaya.core.posesolvers.PoseSolverSession and bmaya.maya.posesolvers makes the one that talks to Maya.

Top to bottom in the docked window: the menu bar (Tools: Select Target Controls, Save, Load, Mirror and Copy Poses, Solver Settings, Copy template entry, Create from file, Check and the prints; Help:
the markdown docs), the toolbar (the rig's namespace, New solver, Ghosts, Zero, Refresh), the solver list, the pose list with a live weight bar per pose and its buttons, and the detail of the selected pose.
The window reads the session on a timer while it shows, so the weight bars move as the rig does and an undo shows.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.asset.posefiles
import bmaya.core.log
import bmaya.core.nodenames
import bmaya.core.posesolvers
import bmaya.core.prompts
from bmaya.maya_ui import filtercombo, helpmenu, host, menuactions, theme, widgets

OBJECT_NAME = "bmayaPoseSolvers"
POLL_MS = 400   # the weight bars move at about 2.5 fps: enough to read a weight, and one getRigPoseSolver per solver each tick
BAR_STEPS = 1000
FILE_FILTER = "Pose files (*.rigposes.json);;All files (*)"
SOLVER_LIST_FILTER = "Pose solver lists or templates (*.json)"
ROOT_NAMESPACE_LABEL = "(root)"
KIND_LABELS = {bmaya.core.posesolvers.BASE: "Base", bmaya.core.posesolvers.COMBO: "Combo", bmaya.core.posesolvers.UNDEFINED: "Undefined"}
NAME_ROLE = QtCore.Qt.ItemDataRole.UserRole
HELP_TIP_CAPTURE = {
    None: "Select a pose, or Add one, to capture it.",
    bmaya.core.posesolvers.UNDEFINED: ("1. Pose the rig at this pose (the drivers). 2. Pose the target's control, as you would to animate it "
                                       "(Tools > Select Target Controls). 3. Capture stores the drivers' location and the control's offset together, "
                                       "and puts the control back to rest."),
    bmaya.core.posesolvers.BASE: ("To refine: Go to Pose (double click), pose the target's control again, Capture. Capture reads the drivers as they "
                                  "are now and adds the control's offset to the stored fixup."),
    bmaya.core.posesolvers.COMBO: ("Pose the rig at the combination, pose a target's control if the parents leave an error, Capture. A combo stores "
                                   "only the fixup on top of its parents."),
}
CAPTURE_TEXT = {None: "Capture", bmaya.core.posesolvers.UNDEFINED: "Capture location", bmaya.core.posesolvers.BASE: "Capture again",
                bmaya.core.posesolvers.COMBO: "Capture combo"}


def _tree(columns: list[str]) -> QtWidgets.QTreeWidget:
    tree = QtWidgets.QTreeWidget()
    tree.setColumnCount(len(columns))
    tree.setHeaderLabels(columns)
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    return tree


class NewSolverDialog(QtWidgets.QDialog):
    """Asks for a new pose solver: its name, mode, drivers and targets. It checks them with the session before it closes, so
    a bad name or id shows here and nothing reaches Maya. values() is what the session's create_solver takes.

    The pickers list the active rig's sockets, control channels and the child plugs that have a control and no solver yet
    (`getRigPoseSolverCandidates`), and are editable: an id the rig does not list can be typed, and Check or Create says what
    RigModules would refuse. Once a target is chosen, the matrix driver picker offers only the drivers that would not make a
    dependency cycle with the targets, and the target picker leaves out the plugs the drivers (and their spaces) already depend on;
    a muted line says which were left out and why.

    With `solver` (the selected solver's SolverInfo) it edits that solver instead: the name and mode are fixed, the lists start as the
    solver's, its own targets are free to keep, and values() is what PoseSolverSession.edit_solver takes."""

    def __init__(self, session: bmaya.core.posesolvers.PoseSolverSession, parent: QtWidgets.QWidget | None = None,
                 solver: bmaya.core.posesolvers.SolverInfo | None = None) -> None:
        super().__init__(parent)
        theme.apply(self)
        self.editing = solver is not None
        self.setWindowTitle(f"Edit Pose Solver: {solver.name}" if solver else "New Pose Solver")
        # No setMinimumWidth or setMinimumSize here: a dialog with an explicit minimum size stops its layout from setting the
        # dialog's minimum, so the dialog could be made (and opened) shorter than its rows need, clipping the combos and buttons.
        self.session = session
        self.solver = solver
        namespace = solver.namespace if solver else session.create_namespace()
        self.choices = session.edit_choices() if solver else session.choices(namespace)
        self._name_edited = False
        self.drivers: list[bmaya.core.posesolvers.DriverSpec] = []

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.name_edit = QtWidgets.QLineEdit(solver.name if solver else bmaya.core.posesolvers.default_solver_name(session.taken_names()))
        self.name_edit.setToolTip("<camelCaseName>_<##>_<L|R|M>_CON, such as shoulderFix_00_L_CON. It names the solver node and its template entry.")
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(list(bmaya.core.posesolvers.MODES))
        self.mode_combo.setToolTip("matrix: drivers are sockets or controls, measured as motion since rest. float: drivers are control channels.")
        form.addRow("Name", self.name_edit)
        form.addRow("Mode", self.mode_combo)
        layout.addLayout(form)

        layout.addWidget(QtWidgets.QLabel("Drivers"))
        self.driver_list = QtWidgets.QListWidget()
        self.driver_list.setMinimumHeight(90)
        layout.addWidget(self.driver_list, 1)   # takes the extra height when the dialog is made taller
        row = QtWidgets.QHBoxLayout()
        self.source_combo = self._combo("A control or a bind joint (socket) such as armFk_00_L_MOD.start (matrix), or a control channel such as "
                                        "armFk_00_L_CTRL.rotateZ (float). Type to filter.")
        self.space_combo = self._combo("Optional, matrix mode only. The driver's motion is measured in the frame of this control or socket, such as "
                                       "spine_00_M_MOD.end: the pose then holds when the spine moves. Left empty, it is measured from the driver's rest in the world.")
        self.space_combo.lineEdit().setPlaceholderText("measure relative to (optional)")
        self.add_driver_button = widgets.command_button("Add driver", "plus", "Add this driver to the solver.")
        self.remove_driver_button = widgets.command_button("", "minus", "Remove the selected driver.")
        row.addWidget(self.source_combo, 2)
        row.addWidget(self.space_combo, 2)
        row.addWidget(self.add_driver_button)
        row.addWidget(self.remove_driver_button)
        layout.addLayout(row)

        layout.addWidget(QtWidgets.QLabel("Targets"))
        self.target_list = QtWidgets.QListWidget()
        self.target_list.setMinimumHeight(90)
        layout.addWidget(self.target_list, 1)   # takes the extra height when the dialog is made taller
        row = QtWidgets.QHBoxLayout()
        self.target_combo = self._combo("A child plug that has a control and gets a fixup, such as deltoidHelper_00_L_MOD.start. A plug has one solver at most. Type to filter.")
        self.add_target_button = widgets.command_button("Add target", "plus", "Add this child plug to the solver.")
        self.remove_target_button = widgets.command_button("", "minus", "Remove the selected target.")
        row.addWidget(self.target_combo, 1)
        row.addWidget(self.add_target_button)
        row.addWidget(self.remove_target_button)
        layout.addLayout(row)
        # What the pickers leave out (plugs a solver has already, and what would make a dependency cycle, with the reason for each) is
        # long on a big rig: one line and an icon here, the full text in a dialog, so it never pushes the dialog's rows out of view.
        self.notice = widgets.NoticeBar("Left out of the lists")
        layout.addWidget(self.notice)

        self.error_label = QtWidgets.QLabel()
        self.error_label.setWordWrap(True)
        layout.addWidget(self.error_label)
        self.check_label = QtWidgets.QLabel()   # the dry run's answer: not an error, so not in the error colour
        self.check_label.setWordWrap(True)
        layout.addWidget(self.check_label)
        self.buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.check_button = self.buttons.addButton("Check", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.check_button.setToolTip("Dry run: test the name, drivers and targets against this rig without making the solver.")
        self.create_button = self.buttons.addButton("Apply" if solver else "Create", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.create_button.setProperty("primary", True)
        layout.addWidget(self.buttons)

        self._refresh_targets()
        self.name_edit.textEdited.connect(self._on_name_edited)
        self.mode_combo.currentTextChanged.connect(self._on_mode)
        self.add_driver_button.clicked.connect(self.add_driver)
        # Type, Tab to take the first match, Enter to add (the combo keeps focus after Tab and uses Enter up).
        self.source_combo.lineEdit().returnPressed.connect(self.add_driver)
        self.space_combo.lineEdit().returnPressed.connect(self.add_driver)
        self.target_combo.lineEdit().returnPressed.connect(self.add_target)
        self.remove_driver_button.clicked.connect(self.remove_driver)
        self.add_target_button.clicked.connect(self.add_target)
        self.remove_target_button.clicked.connect(self.remove_target)
        self.check_button.clicked.connect(self.check)
        self.buttons.accepted.connect(self.try_accept)
        self.buttons.rejected.connect(self.reject)
        if solver:
            self.name_edit.setEnabled(False)
            self.name_edit.setToolTip("An edit keeps the solver's name. To rename it, make a new solver.")
            self.mode_combo.setCurrentText(solver.mode)
            self.mode_combo.setEnabled(False)
            self.mode_combo.setToolTip("An edit keeps the solver's mode. To change it, make a new solver.")
        self._on_mode(self.mode_combo.currentText())
        for spec in solver.driver_specs if solver else ():
            self._append_driver(spec)
        for target in solver.targets if solver else ():
            self.target_list.addItem(target)
        if solver:
            self._refresh_sources()
            self._refresh_targets()
        # Open at the size the rows need (the layout's own minimum keeps it from being made smaller), and a bit more so the
        # driver and target lists show several entries.
        hint = self.sizeHint()
        self.resize(max(self.DEFAULT_WIDTH, hint.width()), max(self.DEFAULT_HEIGHT, hint.height()))

    DEFAULT_WIDTH = 560
    DEFAULT_HEIGHT = 600

    @staticmethod
    def _combo(tip: str) -> filtercombo.FilterCombo:
        combo = filtercombo.FilterCombo()
        combo.setToolTip(tip)
        return combo

    @property
    def mode(self) -> str:
        return self.mode_combo.currentText()

    @property
    def targets(self) -> list[str]:
        return [self.target_list.item(i).text() for i in range(self.target_list.count())]

    def _on_name_edited(self) -> None:
        self._name_edited = True

    def _on_mode(self, mode: str) -> None:
        """Float drivers are control channels with no space, and the driver list of the other mode is dropped."""
        is_matrix = mode == bmaya.core.posesolvers.MATRIX
        self.drivers = []
        self.driver_list.clear()
        self._refresh_sources()
        self.space_combo.clear()
        if is_matrix:
            self.space_combo.addItems(self.choices.sockets)
            self.space_combo.setCurrentIndex(-1)
        self.space_combo.setEnabled(is_matrix)

    def _refresh_sources(self) -> None:
        """The driver picker's list: control channels (float), or the sockets and controls that would not make a dependency cycle
        with the targets chosen so far (matrix; all of them while there is no target)."""
        is_matrix = self.mode == bmaya.core.posesolvers.MATRIX
        items = self.choices.channels
        blocked: dict[str, str] = {}
        if is_matrix:
            allowed = self.session.driver_candidates(self.targets, self.solver.namespace if self.solver else None)
            items = tuple(item for item in self.choices.sockets if allowed is None or item in allowed)
            blocked = self.session.blocked_drivers(self.targets, self.solver.namespace if self.solver else None)
        self.source_combo.clear()
        self.source_combo.addItems(items)
        self.source_combo.setCurrentIndex(-1)
        self._blocked_drivers = blocked
        self._show_left_out()

    def _refresh_targets(self) -> None:
        """The target picker's list: the plugs that have a control, no other solver, and that none of the drivers (or their spaces) depend
        on. What the drivers rule out is kept for the muted line."""
        self._blocked_targets: dict[str, str] = {}
        namespace = self.solver.namespace if self.solver else self.session.create_namespace()
        offered: tuple[str, ...] = ()
        if namespace is not None and self.choices.targets:
            try:
                found, _ = self.session.candidates(namespace, drivers=[driver.source for driver in self.drivers],
                                                   spaces=[driver.space for driver in self.drivers if driver.space],
                                                   solver=self.solver.node if self.solver else "",
                                                   mode=bmaya.core.posesolvers.FLOAT if self.mode == bmaya.core.posesolvers.FLOAT else "")
            except RuntimeError:
                found = self.choices.targets
            offered = tuple(target.id for target in found if not target.solver and not target.loops_with)
            self._blocked_targets = {target.id: target.reason for target in found if not target.solver and target.loops_with}
        typed = self.target_combo.currentText()   # an id typed and not added yet survives the list changing
        self.target_combo.clear()
        self.target_combo.addItems(offered)
        self.target_combo.setCurrentIndex(-1)
        self.target_combo.setEditText(typed)
        self._show_left_out()

    def _show_left_out(self) -> None:
        taken = self.choices.taken_plugs
        cycle = [f"{driver}: {reason}" for driver, reason in getattr(self, "_blocked_drivers", {}).items()]
        cycle += [f"{target}: {reason}" for target, reason in getattr(self, "_blocked_targets", {}).items()]
        sections = []
        counts = []
        if taken:
            sections.append("Already corrected by a solver (a plug has one solver at most):\n" + "\n".join(
                f"{plug} ({bmaya.core.nodenames.split_node(solver)[1]})" for plug, solver in taken.items()))
            counts.append(f"{len(taken)} already have a solver")
        if cycle:
            sections.append("Left out because they would make a dependency cycle:\n" + "\n".join(cycle))
            counts.append(f"{len(cycle)} would make a dependency cycle")
        self.notice.set_notice(f"Left out of the lists: {', '.join(counts)}." if counts else "", "\n\n".join(sections))

    def _append_driver(self, spec: bmaya.core.posesolvers.DriverSpec) -> None:
        self.drivers.append(spec)
        text = f"{spec.source}   (relative to {spec.space})" if spec.space else spec.source
        self.driver_list.addItem(f"{text}   (weight {spec.weight:g})" if spec.weight != 1.0 else text)

    def add_driver(self) -> None:
        source = self.source_combo.currentText().strip()
        space = self.space_combo.currentText().strip() if self.space_combo.isEnabled() else ""
        if not source:
            return
        self._append_driver(bmaya.core.posesolvers.DriverSpec(source, space))
        self.source_combo.setCurrentIndex(-1)
        self.source_combo.clearEditText()
        self.space_combo.setCurrentIndex(-1)
        self.space_combo.clearEditText()
        self._refresh_targets()

    def remove_driver(self) -> None:
        row = self.driver_list.currentRow()
        if row >= 0:
            del self.drivers[row]
            self.driver_list.takeItem(row)
            self._refresh_targets()

    def add_target(self) -> None:
        target = self.target_combo.currentText().strip()
        if not target:
            return
        self.target_list.addItem(target)
        self._refresh_sources()
        self.target_combo.setCurrentIndex(-1)
        self.target_combo.clearEditText()
        if not self.editing and not self._name_edited and self.target_list.count() == 1:
            self.name_edit.setText(bmaya.core.posesolvers.suggest_solver_name(target, self.session.taken_names()))

    def remove_target(self) -> None:
        row = self.target_list.currentRow()
        if row >= 0:
            self.target_list.takeItem(row)
            self._refresh_sources()

    def values(self) -> dict:
        """The arguments of PoseSolverSession.create_solver, or with a solver to edit, of edit_solver."""
        if self.editing:
            return {"drivers": list(self.drivers), "targets": self.targets}
        return {"name": self.name_edit.text(), "mode": self.mode, "drivers": list(self.drivers), "targets": self.targets}

    def check(self) -> bmaya.core.posesolvers.CheckReport:
        """The dry run: shows what creating (or applying) would refuse (in red) or note, and changes nothing. Does not close the dialog."""
        self.add_driver()
        self.add_target()
        report = self.session.check_edit(**self.values()) if self.editing else self.session.check_entry(**self.values())
        widgets.show_message(self.error_label, "\n".join(report.errors), True)
        self.check_label.setText("\n".join(f"Note: {note}" for note in report.notes) if report.ok and report.notes
                                 else "No problems found." if report.ok else "")
        return report

    def try_accept(self) -> None:
        """Closes with the choices when the session accepts them, else shows what is wrong and stays open."""
        self.add_driver()
        self.add_target()
        report = self.session.check_edit(**self.values()) if self.editing else None
        try:
            if report is not None:
                if not report.ok:
                    raise bmaya.core.posesolvers.PoseSolverError("\n".join(report.errors))
            else:
                self.session.build_entry(**self.values())
        except RuntimeError as error:   # PoseSolverError is one
            widgets.show_message(self.error_label, str(error), True)
            return
        widgets.show_message(self.error_label, "", True)
        self.accept()


class SolverSettingsDialog(QtWidgets.QDialog):
    """The selected solver's kernel and radius. values() is what PoseSolverSession.set_settings takes. They set the scene's node only:
    a rebuild from the template reads the template's `kernel` and `radius` keys."""

    def __init__(self, session: bmaya.core.posesolvers.PoseSolverSession, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        theme.apply(self)
        current = session.settings()
        self.setWindowTitle(f"Solver Settings: {session.solver.name}")
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.kernel_combo = QtWidgets.QComboBox()
        self.kernel_combo.addItems(list(current.kernels))
        self.kernel_combo.setCurrentText(current.kernel)
        self.kernel_combo.setToolTip("How a pose's weight falls off with distance. gaussian is the smooth default; linear reaches zero at the radius.")
        self.radius_spin = QtWidgets.QDoubleSpinBox()
        self.radius_spin.setRange(0.0, bmaya.core.posesolvers.MAX_RADIUS)
        self.radius_spin.setDecimals(3)
        self.radius_spin.setSingleStep(0.1)
        self.radius_spin.setSpecialValueText("auto")
        self.radius_spin.setValue(current.radius)
        self.radius_spin.setToolTip("The distance over which a pose has influence. auto (0) is the mean nearest-pose distance times 1.5. "
                                    "Larger blends poses more; smaller makes each pose act only near itself.")
        form.addRow("Kernel", self.kernel_combo)
        form.addRow("Radius", self.radius_spin)
        layout.addLayout(form)
        note = QtWidgets.QLabel("This changes the solver in the scene. To keep it, set `kernel` and `radius` on the solver in the rig template.")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = buttons.addButton("Apply", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {"kernel": self.kernel_combo.currentText(), "radius": self.radius_spin.value()}


class PoseSolversWindow(QtWidgets.QWidget):
    """The window over a PoseSolverSession. Errors go to the log and the status line, never to Qt."""

    def __init__(self, session: bmaya.core.posesolvers.PoseSolverSession, parent: QtWidgets.QWidget | None = None,
                 prompter: bmaya.core.prompts.Prompter | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pose Solvers")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.session = session
        self._prompter = prompter
        self._loading = False
        self.bars: dict[str, QtWidgets.QProgressBar] = {}
        # A docked window is destroyed with its workspace control, often with no closeEvent: the ghosts go either way.
        self.destroyed.connect(lambda *args: session.close())

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self._build_menu_bar(layout)

        toolbar = QtWidgets.QHBoxLayout()
        self.namespace_combo = QtWidgets.QComboBox()
        self.namespace_combo.setToolTip("The rig whose pose solvers are listed. It follows the active rig until you pick one.")
        self.new_button = widgets.command_button("New solver", "plus", "Make a pose solver on this rig: a name, drivers and targets. It lives in the scene only; Copy template entry gives the JSON to paste into the rig template.")
        self.ghosts_button = widgets.command_button("Ghosts", "eye", "Optional. Show the ghosts and the pose display (the weight bars). To author a fixup, pose the target's own control and Capture: a ghost you move is read too, but not together with its control. Hidden when the window closes.")
        self.ghosts_button.setCheckable(True)
        self.zero_button = widgets.command_button("Zero", None, "Put every control of this rig back to rest (the bind pose), in one undo step.")
        self.refresh_button = widgets.command_button("", "rotate", "Read the scene again.")
        toolbar.addWidget(self.namespace_combo, 1)
        for button in (self.new_button, self.ghosts_button, self.zero_button, self.refresh_button):
            toolbar.addWidget(button)
        layout.addLayout(toolbar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        layout.addWidget(splitter, 1)

        self.solver_tree = _tree(["Solver", "Mode", "Status"])
        self.solver_tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.solver_tree.setMinimumHeight(70)
        solver_box = QtWidgets.QWidget()
        solver_layout = QtWidgets.QVBoxLayout(solver_box)
        solver_layout.setContentsMargins(0, 0, 0, 0)
        solver_layout.addWidget(self.solver_tree, 1)
        self.empty_label = QtWidgets.QLabel("This rig has no pose solvers. New solver makes one, or Tools > Create Solvers from File builds one from a solver list (poses/<name>.rigsolver.json, saved with its poses). Poses load into a solver, so make it first.")
        self.empty_label.setProperty("muted", True)
        self.empty_label.setWordWrap(True)
        solver_layout.addWidget(self.empty_label)
        self.file_label = QtWidgets.QLabel()
        self.file_label.setWordWrap(True)
        self.file_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        solver_layout.addWidget(self.file_label)
        self.note_row = QtWidgets.QWidget()
        note_layout = QtWidgets.QHBoxLayout(self.note_row)
        note_layout.setContentsMargins(0, 0, 0, 0)
        self.note_label = QtWidgets.QLabel()
        self.note_label.setWordWrap(True)
        self.note_label.setProperty("muted", True)
        self.copy_entry_button = widgets.command_button("Copy template entry", None, "Put the solver's poseSolvers entry (JSON) on the clipboard, to paste into the rig template.")
        note_layout.addWidget(self.note_label, 1)
        note_layout.addWidget(self.copy_entry_button)
        solver_layout.addWidget(self.note_row)
        splitter.addWidget(solver_box)

        pose_box = QtWidgets.QWidget()
        pose_layout = QtWidgets.QVBoxLayout(pose_box)
        pose_layout.setContentsMargins(0, 0, 0, 0)
        self.pose_tree = _tree(["Pose", "Kind", "Weight"])
        self.pose_tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.pose_tree.setMinimumHeight(110)
        pose_layout.addWidget(self.pose_tree, 1)
        row = QtWidgets.QHBoxLayout()
        self.add_button = widgets.command_button("Add", "plus", "Add an undefined pose slot (weight 0). Capture it with the rig posed.")
        self.combo_button = widgets.command_button("Combo", "plus", "Add a combo of the 2 to 4 base poses selected, captured with the rig posed at the combination.")
        self.rename_button = widgets.command_button("Rename", "pencil", "Rename the pose (F2). Combos that name it follow.")
        self.remove_button = widgets.command_button("Remove", "minus", "Remove the selected poses.")
        self.mirror_button = widgets.command_button("Mirror to", "mirror", "Copy the pose to the other side's solver, reflected across X.")
        for button in (self.add_button, self.combo_button, self.rename_button, self.remove_button, self.mirror_button):
            row.addWidget(button)
        pose_layout.addLayout(row)
        splitter.addWidget(pose_box)

        detail_box = QtWidgets.QWidget()
        detail_layout = QtWidgets.QVBoxLayout(detail_box)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_title = QtWidgets.QLabel()
        detail_layout.addWidget(self.detail_title)
        self.detail_tree = _tree(["", "Value"])
        self.detail_tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.detail_tree.setMinimumHeight(70)
        detail_layout.addWidget(self.detail_tree, 1)
        row = QtWidgets.QHBoxLayout()
        self.go_button = widgets.command_button("Go to Pose", "pose", "Set the controls to the pose stored with it. Nothing is keyed. Double click a pose does the same.")
        self.capture_button = widgets.command_button("Capture", "target", "Pose the target's control, then Capture: stores the drivers as they are now as the pose's location and the control's offset as its fixup, and puts the control back to rest. A locked, keyed or driven channel that is off rest refuses it.")
        self.capture_button.setProperty("primary", True)
        row.addWidget(self.go_button)
        row.addWidget(self.capture_button)
        detail_layout.addLayout(row)
        self.capture_hint = QtWidgets.QLabel()
        self.capture_hint.setWordWrap(True)
        self.capture_hint.setProperty("muted", True)
        detail_layout.addWidget(self.capture_hint)
        splitter.addWidget(detail_box)
        splitter.setSizes([110, 220, 160])

        self.status_label = QtWidgets.QLabel()
        self.status_label.setProperty("muted", True)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.namespace_combo.activated.connect(self._on_namespace)
        self.new_button.clicked.connect(self._on_new)
        self.copy_entry_button.clicked.connect(self._on_copy_entry)
        self.ghosts_button.clicked.connect(self._on_ghosts)
        self.zero_button.clicked.connect(self._on_zero)
        self.refresh_button.clicked.connect(lambda: self.run(self.session.refresh))
        self.solver_tree.itemSelectionChanged.connect(self._on_solver_selected)
        self.pose_tree.itemSelectionChanged.connect(self._on_poses_selected)
        self.pose_tree.itemDoubleClicked.connect(lambda *args: self._on_go())
        self.solver_tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.solver_tree.customContextMenuRequested.connect(self._on_solver_menu)
        self.pose_tree.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.pose_tree.customContextMenuRequested.connect(self._on_pose_menu)
        self.rename_shortcut = QtGui.QShortcut(QtGui.QKeySequence("F2"), self.pose_tree)
        self.rename_shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        self.rename_shortcut.activated.connect(self._on_rename)
        self.add_button.clicked.connect(self._on_add)
        self.combo_button.clicked.connect(self._on_combo)
        self.rename_button.clicked.connect(self._on_rename)
        self.remove_button.clicked.connect(self._on_remove)
        self.mirror_button.clicked.connect(self._on_mirror)
        self.go_button.clicked.connect(self._on_go)
        self.capture_button.clicked.connect(self._on_capture)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self._on_tick)
        self.session.changed.connect(self.reload)
        self.session.selection_changed.connect(self.reload_selection)
        self.session.weights_changed.connect(self.reload_weights)
        self.reload()
        host.delete_at_maya_exit(self, self._release_for_maya_exit)

    def _release_for_maya_exit(self) -> None:
        """Maya is exiting: stop polling, hide the ghosts while the scene is still there, and let go of the dialogs."""
        self.timer.stop()
        self.session.close()
        for name in ("new_dialog", "edit_dialog", "settings_dialog"):
            dialog = getattr(self, name, None)
            if dialog is not None:
                setattr(self, name, None)
                dialog.close()
                dialog.deleteLater()

    def _build_menu_bar(self, layout: QtWidgets.QVBoxLayout) -> None:
        """Tools holds what is needed now and then (files, prints, creating from a file), Help opens the docs."""
        self.menu_bar = QtWidgets.QMenuBar(self)
        layout.setMenuBar(self.menu_bar)
        self.tools_menu = menuactions.add_menu(self.menu_bar, "Tools")
        add = lambda text, callback, tip: menuactions.add_action(self.tools_menu, text, callback, tip)
        self.select_controls_action = add("Select Target Controls", self._on_select_controls,
                                          "Select the controls of the selected solver's targets, to pose them before Capture.")
        self.tools_menu.addSeparator()
        self.edit_solver_action = add("Edit Solver Drivers and Targets...", self._on_edit_solver,
                                      "Add or remove the selected solver's drivers and targets. The solver is rebuilt in place: poses for ids it keeps stay, a pose made with other drivers is listed to capture again. One undo step.")
        self.delete_solver_action = add("Delete Solver...", self._on_delete_solver,
                                        "Delete the selected solver with its fixups, ghosts and display, and put each corrected control back as it was. One undo step.")
        self.tools_menu.addSeparator()
        self.save_asset_action = add("Save Poses to Asset", self._on_save_asset,
                                     "Write the selected solver's poses to its file in the asset's poses folder: the rig template's poseFile, else poses/<solver>.rigposes.json, and the solver's definition beside it (<solver>.rigsolver.json) so a new scene can build it again. The old poses folder is kept as a local version (not undoable).")
        self.load_asset_action = add("Load Poses from Asset", self._on_load_asset,
                                     "Replace the selected solver's poses with its file in the asset's poses folder. Needs the solver in the scene: after a new scene make it first (Create Solvers from File). One undo step.")
        self.save_action = add("Save Poses As...", self._on_save, "Write the selected solver's poses to a pose file you choose, with its definition beside it (<name>.rigsolver.json). Not undoable.")
        self.load_action = add("Load Poses From...", self._on_load, "Replace the selected solver's poses with a pose file you choose. Needs the solver in the scene: a pose file holds poses, not the solver.")
        self.tools_menu.addSeparator()
        self.mirror_solver_action = add("Mirror All Poses to Twin", self._on_mirror_solver,
                                        "Copy every pose to the other side's solver, reflected across X, in one undo step.")
        self.copy_poses_action = add("Copy Poses to Solver...", self._on_copy_poses,
                                     "Copy the selected poses (all when none is selected) to a solver you choose with the same mode and number of drivers and targets, reflected across X.")
        self.settings_action = add("Solver Settings...", self._on_settings, "Change the selected solver's kernel and radius (the scene's node only).")
        self.tools_menu.addSeparator()
        self.copy_entry_action = add("Copy Template Entry", self._on_copy_entry,
                                     "Put the poseSolvers entry of the solver made here (JSON) on the clipboard, to paste into the rig template.")
        self.create_file_action = add("Create Solvers from File...", self._on_create_from_file,
                                      "Build solvers on this rig from a JSON file: a rig template, a list of poseSolvers entries, or the <name>.rigsolver.json saved beside a pose file. Not a pose file itself. Scene only.")
        self.tools_menu.addSeparator()
        self.check_solver_action = add("Check Solver", self._on_check_solver,
                                       "Test the selected solver's drivers and targets against this rig and its status. Changes nothing.")
        self.print_solver_action = add("Print Solver", self._on_print_solver, "Log the selected solver's mode, drivers, targets, status and weights.")
        self.print_remap_action = add("Print Remap", self._on_print_remap, "Log a rigRemap node's channels as the template's JSON (the ramp as sculpted now).")
        self.help_menu = helpmenu.add_help_menu(self.menu_bar, self.help_links())

    @staticmethod
    def help_links() -> list[helpmenu.HelpLink]:
        return [helpmenu.HelpLink("Pose Solvers editor", helpmenu.mayadev_doc("pose-solvers.md")),
                helpmenu.HelpLink("RigModules: pose solver", helpmenu.rigmodules_doc("pose-solver.md")),
                helpmenu.HelpLink("RigModules: remap", helpmenu.rigmodules_doc("remap.md")),
                helpmenu.HelpLink("RigModules: template keys", helpmenu.rigmodules_doc("templates.md")),
                helpmenu.HelpLink("RigModules: commands", helpmenu.rigmodules_doc("commands.md"))]

    # --- showing the session

    @property
    def prompter(self) -> bmaya.core.prompts.Prompter:
        return self._prompter or bmaya.core.prompts.current()

    def reload(self) -> None:
        """Shows the namespaces, the solvers, the poses and the detail. Setting a widget here is not the user changing it."""
        self._loading = True
        try:
            session = self.session
            self.namespace_combo.clear()
            for namespace in session.namespaces:
                self.namespace_combo.addItem(namespace or ROOT_NAMESPACE_LABEL, namespace)
            self.namespace_combo.setCurrentIndex(max(self.namespace_combo.findData(session.namespace), 0))

            self.solver_tree.clear()
            current = None
            for info in session.solver_infos():
                item = QtWidgets.QTreeWidgetItem([info.name, info.mode, info.status or "ok"])
                item.setData(0, NAME_ROLE, info.node)
                if info.has_problem:
                    for column in range(3):
                        item.setForeground(column, QtGui.QBrush(QtGui.QColor(theme.DARK.error)))
                    item.setToolTip(2, f"{info.status}: the pose file does not match this solver's drivers and targets, or the solve failed.")
                self.solver_tree.addTopLevelItem(item)
                if session.solver and info.node == session.solver.node:
                    current = item
            if current is not None:
                self.solver_tree.setCurrentItem(current)
            self.empty_label.setVisible(self.solver_tree.topLevelItemCount() == 0)
            self.show_file()
            self.new_button.setEnabled(session.create_namespace() is not None)
            created = session.created
            self.note_row.setVisible(created is not None)
            if created is not None:
                self.note_label.setText(f"{bmaya.core.nodenames.split_node(created.node)[1]} exists in this scene only: a rebuild "
                                        "from the template loses it. Copy its entry and paste it into the rig template's poseSolvers.")

            self.pose_tree.clear()
            self.bars = {}
            solver = session.solver
            for pose in solver.poses if solver else ():
                item = QtWidgets.QTreeWidgetItem([pose.name, KIND_LABELS[pose.kind], ""])
                item.setData(0, NAME_ROLE, pose.name)
                self.pose_tree.addTopLevelItem(item)
                bar = QtWidgets.QProgressBar()
                bar.setRange(0, BAR_STEPS)
                bar.setTextVisible(True)
                bar.setFormat("%v")
                self.pose_tree.setItemWidget(item, 2, bar)
                self.bars[pose.name] = bar
                if pose.name in session.selected:
                    item.setSelected(True)
            self.reload_weights()
        finally:
            self._loading = False
        self.reload_selection()

    def show_file(self) -> None:
        """The selected solver's pose file in the asset: where it is and how it stands. Red for a file that is missing, stale
        or unreadable. Read when the window reloads, not on the 400 ms tick."""
        file = self.session.asset_file()
        self.file_info = file
        self.file_label.setVisible(file is not None)
        if file is None:
            return
        text = f"Pose file: {file.relative} ({bmaya.core.asset.posefiles.STATE_TEXT[file.state]}"
        text += f", {file.poses} poses" if file.poses is not None else ""
        text += f": {file.detail}" if file.detail else ""
        self.file_label.setText(text + ")")
        problem = file.state in bmaya.core.asset.posefiles.PROBLEMS
        self.file_label.setProperty("muted", not problem)
        theme.set_flag(self.file_label, "error", problem)
        self.file_label.setToolTip(file.path)

    def reload_weights(self) -> None:
        solver = self.session.solver
        for pose in solver.poses if solver else ():
            bar = self.bars.get(pose.name)
            if bar is not None:
                bar.setValue(round(min(max(pose.weight, 0.0), 1.0) * BAR_STEPS))
                bar.setFormat(f"{pose.weight:.2f}")

    def reload_selection(self) -> None:
        """The detail and the buttons for the selected poses."""
        session = self.session
        solver, pose = session.solver, session.pose
        selected = session.selected
        self.detail_tree.clear()
        self.detail_title.setText("")
        if solver is not None and pose is not None:
            self.detail_title.setText(f"{pose.name}  ({KIND_LABELS[pose.kind]})")
            if pose.kind == bmaya.core.posesolvers.COMBO:
                drivers = {}   # a combo has no location of its own: its weight is its parents' product
            else:
                drivers = {key: bmaya.core.posesolvers.format_values(value) for key, value in pose.drivers.items()}
            self._group("Drivers", drivers)
            self._group("Combo parents", {parent: "" for parent in pose.combo})
            self._group("Fixups", {key: bmaya.core.posesolvers.format_values(value) for key, value in pose.fixups.items()})
            self.detail_tree.expandAll()
            self.detail_tree.resizeColumnToContents(0)
        has_solver = solver is not None
        base_selected = [name for name in selected if solver and solver.pose(name) and solver.pose(name).kind == bmaya.core.posesolvers.BASE]
        twin = session.twin()
        self.save_action.setEnabled(has_solver)
        self.load_action.setEnabled(has_solver)
        file = getattr(self, "file_info", None)
        self.save_asset_action.setEnabled(bool(has_solver and file is not None and file.writes and solver.poses))
        self.load_asset_action.setEnabled(bool(has_solver and file is not None and file.loads))
        self.print_solver_action.setEnabled(has_solver)
        self.check_solver_action.setEnabled(has_solver)
        self.select_controls_action.setEnabled(has_solver)
        self.settings_action.setEnabled(has_solver)
        self.edit_solver_action.setEnabled(has_solver)
        self.delete_solver_action.setEnabled(has_solver)
        self.mirror_solver_action.setEnabled(bool(has_solver and solver.poses and twin is not None))
        self.copy_poses_action.setEnabled(bool(has_solver and solver.poses))
        self.copy_entry_action.setEnabled(session.created is not None)
        self.create_file_action.setEnabled(session.create_namespace() is not None)
        self.zero_button.setEnabled(session.create_namespace() is not None)
        self.ghosts_button.setEnabled(bool(session.namespaces))
        self.ghosts_button.setChecked(session.ghosts_visible)
        self.add_button.setEnabled(has_solver)
        self.combo_button.setEnabled(bool(has_solver and len(base_selected) == len(selected) and
                                          bmaya.core.posesolvers.MIN_COMBO_PARENTS <= len(selected) <= bmaya.core.posesolvers.MAX_COMBO_PARENTS))
        self.rename_button.setEnabled(len(selected) == 1)
        self.remove_button.setEnabled(bool(selected))
        self.mirror_button.setEnabled(bool(pose is not None and twin is not None and len(selected) == 1))
        self.mirror_button.setText(f"Mirror to {bmaya.core.nodenames.split_node(twin)[1]}" if twin else "Mirror to")
        self.mirror_button.setToolTip("Copy the pose to the other side's solver, reflected across X." if twin else
                                      "Needs the other side's solver (_L_ and _R_ in the names) in the scene.")
        self.capture_button.setEnabled(pose is not None and len(selected) == 1)
        kind = pose.kind if pose is not None and len(selected) == 1 else None
        self.capture_button.setText(CAPTURE_TEXT[kind])
        hint = HELP_TIP_CAPTURE[kind]
        self.capture_hint.setText(hint)
        self.go_button.setEnabled(bool(pose is not None and pose.can_go_to and len(selected) == 1))
        self.go_button.setToolTip("Set the controls to the pose stored with it. Nothing is keyed." if pose is None or pose.can_go_to
                                  else "This pose has no stored control pose: capture it with the rig posed first.")

    def _group(self, title: str, rows: dict[str, str]) -> None:
        if not rows:
            return
        parent = QtWidgets.QTreeWidgetItem([title, ""])
        font = parent.font(0)
        font.setBold(True)
        parent.setFont(0, font)
        self.detail_tree.addTopLevelItem(parent)
        for key, value in rows.items():
            parent.addChild(QtWidgets.QTreeWidgetItem([key, value]))

    # --- the user's actions

    def run(self, action, *args, **kwargs):
        """Runs a session call. A refusal or a Maya error goes to the log and the status line. Returns the result, or None."""
        try:
            result = action(*args, **kwargs)
            self._set_status("", False)
            return result
        except (RuntimeError, OSError) as error:   # PoseSolverError is a RuntimeError; a file that cannot be read or written is an OSError
            bmaya.core.log.error(str(error))
            self.show_error(str(error))
            return None

    def _set_status(self, text: str, error: bool) -> None:
        """The status line: its text, and the error colour on or off (applied, so a red line does not stay red)."""
        widgets.show_message(self.status_label, text, error)

    def show_error(self, text: str) -> None:
        """The status line in the error colour."""
        self._set_status(text, True)

    def say(self, text: str) -> None:
        self._set_status(text, False)

    def selected_names(self) -> list[str]:
        return [item.data(0, NAME_ROLE) for item in self.pose_tree.selectedItems()]

    def _on_tick(self) -> None:
        self.run(self.session.poll)

    def _on_namespace(self, index: int) -> None:
        self.run(self.session.select_namespace, self.namespace_combo.itemData(index))

    def _on_ghosts(self, checked: bool) -> None:
        if checked:
            self.run(self.session.show_ghosts)
        else:
            self.run(self.session.hide_ghosts)
        self.ghosts_button.setChecked(self.session.ghosts_visible)

    def _on_solver_selected(self) -> None:
        if self._loading:
            return
        items = self.solver_tree.selectedItems()
        if items and (self.session.solver is None or items[0].data(0, NAME_ROLE) != self.session.solver.node):
            self.run(self.session.select_solver, items[0].data(0, NAME_ROLE))

    def _on_poses_selected(self) -> None:
        if not self._loading:
            self.session.select_poses(self.selected_names())

    def make_new_solver_dialog(self) -> NewSolverDialog:
        return NewSolverDialog(self.session, parent=self)

    def _on_new(self) -> None:
        """Opens the New Solver dialog (not blocking); accepting it makes the solver."""
        self.new_dialog = self.make_new_solver_dialog()
        self.new_dialog.accepted.connect(lambda: self.create_solver_from(self.new_dialog))
        self.new_dialog.open()

    def create_solver_from(self, dialog: NewSolverDialog) -> None:
        created = self.run(self.session.create_solver, **dialog.values())
        if created:
            self.say(f"Created {created.node}. It is in this scene only: copy its template entry to keep it.")

    def make_edit_solver_dialog(self) -> NewSolverDialog:
        return NewSolverDialog(self.session, parent=self, solver=self.session.solver)

    def _on_edit_solver(self) -> None:
        """Opens the dialog on the selected solver (not blocking); accepting it rebuilds the solver with the new lists."""
        if self.session.solver is None:
            return
        self.edit_dialog = self.make_edit_solver_dialog()
        self.edit_dialog.accepted.connect(lambda: self.edit_solver_from(self.edit_dialog))
        self.edit_dialog.open()

    def edit_solver_from(self, dialog: NewSolverDialog) -> None:
        result = self.run(self.session.edit_solver, **dialog.values())
        if result is not None:
            self.say(result.text)
            if result.recapture:
                bmaya.core.log.warning(f"{result.name}: capture again {', '.join(result.recapture)}: their drivers are not the ones they were made with.")

    def _on_delete_solver(self) -> None:
        solver = self.session.solver
        if solver is None:
            return
        poses = f" and its {len(solver.poses)} pose(s)" if solver.poses else ""
        if self.prompter.confirm("Delete Solver", f"Delete {solver.name}{poses}? Its targets go back to following their parents. "
                                 "It stays in the rig template, so a rebuild brings it back. Undo brings it back here.", "Delete"):
            names = self.run(self.session.delete_solver)
            if names:
                self.say(f"Deleted {solver.name}.")

    def _on_solver_menu(self, position: QtCore.QPoint) -> None:
        """Right click on the solver list: New, Edit and Delete, on the solver under the cursor."""
        item = self.solver_tree.itemAt(position)
        if item is not None:
            self.solver_tree.setCurrentItem(item)
        menu = QtWidgets.QMenu(self)
        menuactions.add_action(menu, "New Solver...", self._on_new, "Make a pose solver on this rig.").setEnabled(self.new_button.isEnabled())
        has_solver = item is not None and self.session.solver is not None
        menuactions.add_action(menu, "Edit Drivers and Targets...", self._on_edit_solver, "Add or remove this solver's drivers and targets.").setEnabled(has_solver)
        menuactions.add_action(menu, "Delete Solver...", self._on_delete_solver, "Delete this solver and put its targets back.").setEnabled(has_solver)
        menu.exec(self.solver_tree.viewport().mapToGlobal(position))

    def _on_pose_menu(self, position: QtCore.QPoint) -> None:
        """Right click on the pose list: the buttons below it, on the pose under the cursor."""
        item = self.pose_tree.itemAt(position)
        if item is not None and not item.isSelected():
            self.pose_tree.setCurrentItem(item)
        menu = QtWidgets.QMenu(self)
        for button, callback in ((self.add_button, self._on_add), (self.combo_button, self._on_combo), (self.rename_button, self._on_rename),
                                 (self.remove_button, self._on_remove), (self.mirror_button, self._on_mirror), (self.go_button, self._on_go),
                                 (self.capture_button, self._on_capture)):
            menuactions.add_action(menu, button.text(), callback, button.toolTip()).setEnabled(button.isEnabled())
        menu.exec(self.pose_tree.viewport().mapToGlobal(position))

    def _on_zero(self) -> None:
        count = self.run(self.session.zero)
        if count is not None:
            self.say(f"Zeroed {count} control(s).")

    def _on_select_controls(self) -> None:
        controls = self.run(self.session.select_target_controls)
        if controls:
            self.say(f"Selected {len(controls)} target control(s): pose them, then Capture.")

    def _on_check_solver(self) -> None:
        report = self.run(self.session.check_solver)
        if report is not None:
            solver = self.session.solver
            text = f"{solver.name}: {report.text}"
            if report.ok:
                bmaya.core.log.info(text)
                self.say(text)
            else:
                self.run(self._fail, text)   # the log and the status line, in the error colour

    @staticmethod
    def _fail(text: str) -> None:
        raise bmaya.core.posesolvers.PoseSolverError(text)

    def _on_mirror_solver(self) -> None:
        names = self.run(self.session.mirror_solver)
        if names:
            self.say(f"Mirrored {len(names)} pose(s) to {self.session.solver.name}.")

    def _on_copy_poses(self) -> None:
        if self.session.solver is None:
            return
        nodes = self.session.compatible_solvers()
        if not nodes:
            self.run(self._fail, "There is no other solver with this one's mode and number of drivers and targets.")
            return
        names = [bmaya.core.nodenames.split_node(node)[1] for node in nodes]
        chosen = self.prompter.choose("Copy Poses", "Copy to solver (reflected across X):", names)
        if chosen not in names:
            return
        poses = self.selected_names() or None
        done = self.run(self.session.mirror_poses, poses, nodes[names.index(chosen)])
        if done:
            self.say(f"Copied {', '.join(done)} to {chosen}, reflected across X.")

    def make_settings_dialog(self) -> SolverSettingsDialog:
        return SolverSettingsDialog(self.session, parent=self)

    def _on_settings(self) -> None:
        """Opens the settings dialog (not blocking); applying it sets the kernel and radius."""
        if self.session.solver is None:
            return
        try:
            self.settings_dialog = self.make_settings_dialog()
        except RuntimeError as error:   # the node has no such attribute (an older plugin)
            self.run(self._fail, str(error))
            return
        self.settings_dialog.accepted.connect(lambda: self.apply_settings_from(self.settings_dialog))
        self.settings_dialog.open()

    def apply_settings_from(self, dialog: SolverSettingsDialog) -> None:
        settings = self.run(self.session.set_settings, **dialog.values())
        if settings:
            radius = "auto" if not settings.radius else f"{settings.radius:g}"
            self.say(f"Set the kernel to {settings.kernel} and the radius to {radius} (scene only: set them in the template to keep them).")

    def _on_print_solver(self) -> None:
        text = self.run(self.session.report)
        if text:
            bmaya.core.log.info(text)
            self.say(text)

    def _on_print_remap(self) -> None:
        nodes = self.session.remap_nodes()
        if not nodes:
            self.run(self._no_remaps)
            return
        names = [bmaya.core.nodenames.split_node(node)[1] for node in nodes]
        node = nodes[0] if len(nodes) == 1 else None
        if node is None:
            chosen = self.prompter.choose("Print Remap", "Remap:", names)
            node = nodes[names.index(chosen)] if chosen in names else None
        if node:
            text = self.run(self.session.remap_report, node)
            if text:
                bmaya.core.log.info(text)
                self.say(text)

    def _no_remaps(self) -> None:
        raise bmaya.core.posesolvers.PoseSolverError("This rig has no remap node.")

    def _on_create_from_file(self) -> None:
        file = self.prompter.ask_file("Create Pose Solvers", SOLVER_LIST_FILTER, save=False)
        if file:
            nodes = self.run(self.session.create_from_file, file)
            if nodes:
                text = f"Created {', '.join(bmaya.core.nodenames.split_node(node)[1] for node in nodes)}. They are in this scene only."
                found = self.session.asset_file()
                if found is not None and found.loads:
                    text += f" Its poses are in {found.relative}: Tools > Load Poses from Asset puts them in."
                self.say(text)

    def _on_copy_entry(self) -> None:
        created = self.session.created
        if created is None:
            return
        QtWidgets.QApplication.clipboard().setText(self.session.created_text())
        self.say(f"Copied the poseSolvers entry of {created.node} to the clipboard.")

    def _on_add(self) -> None:
        name = self.prompter.ask_text("Add Pose", "Name of the new pose (an empty slot: capture it with the rig posed):")
        if name:
            self.run(self.session.add_pose, name)

    def _on_combo(self) -> None:
        parents = self.selected_names()
        name = self.prompter.ask_text("Add Combo Pose", f"Name of the combo of {', '.join(parents)}.\nPose the rig at the combination first: it is captured now.")
        if name:
            self.run(self.session.add_pose, name, parents)

    def _on_rename(self) -> None:
        pose = self.session.pose
        if pose is None or len(self.session.selected) != 1:
            return
        name = self.prompter.ask_text("Rename Pose", f"New name for {pose.name}:", pose.name)
        if name:
            self.run(self.session.rename_pose, name, pose.name)

    def _on_remove(self) -> None:
        names = self.selected_names()
        if names and self.prompter.confirm("Remove Poses", f"Remove {', '.join(names)}? Undo brings them back.", "Remove"):
            self.run(self.session.remove_poses, names)

    def _on_mirror(self) -> None:
        pose = self.session.pose
        twin = self.run(self.session.mirror_pose)
        if twin:
            self.say(f"Mirrored {pose.name} to {twin}.")

    def _on_go(self) -> None:
        count = self.run(self.session.go_to_pose)
        if count:
            skipped = self.session.skipped_plugs
            self.say(f"Set {count} control channel(s). Nothing is keyed."
                     + (f" {skipped} locked or driven channel(s) were skipped." if skipped else ""))

    def _on_capture(self) -> None:
        name = self.run(self.session.capture)
        if name:
            self.say(f"Captured {name}.")

    def _on_save_asset(self) -> None:
        file = self.session.asset_file()
        if file is not None and file.state in (bmaya.core.asset.posefiles.MATCHES, bmaya.core.asset.posefiles.DIFFERS, bmaya.core.asset.posefiles.STALE,
                                               bmaya.core.asset.posefiles.UNREADABLE) and not self.prompter.confirm(
                "Save Poses to Asset", f"Replace {file.relative}? The old poses folder is kept as a local version.", accept="Replace"):
            return
        path = self.run(self.session.save_to_asset)
        if path:
            self.say(f"Saved {path}.")

    def _on_load_asset(self) -> None:
        file = self.session.asset_file()
        if file is not None and file.state in (bmaya.core.asset.posefiles.DIFFERS, bmaya.core.asset.posefiles.STALE) and not self.prompter.confirm(
                "Load Poses from Asset", ("The poses in the scene were edited since the file was saved, and are replaced. " if file.state == bmaya.core.asset.posefiles.DIFFERS
                                          else f"The file {file.detail}: those ids are dropped. ") + "Ctrl + Z undoes the load.", accept="Load"):
            return
        result = self.run(self.session.load_from_asset)
        if result == bmaya.core.posesolvers.LOAD_ID_MISMATCH:
            self.show_error("Loaded, but the file's drivers and targets are not this solver's: ids it lacks were dropped and the solver reports idMismatch.")
        elif result:
            self.say("Loaded.")

    def _on_save(self) -> None:
        file = self.prompter.ask_file("Save Pose Solver Poses", FILE_FILTER, save=True, folder=self.session.default_folder())
        if file:
            path = self.run(self.session.save, file)
            if path:
                self.say(f"Saved {path}.")

    def _on_load(self) -> None:
        file = self.prompter.ask_file("Load Pose Solver Poses", FILE_FILTER, save=False, folder=self.session.default_folder())
        if not file:
            return
        result = self.run(self.session.load, file)
        if result == bmaya.core.posesolvers.LOAD_ID_MISMATCH:
            self.show_error("Loaded, but the file's drivers and targets are not this solver's: ids it lacks were dropped "
                            "and the solver reports idMismatch.")
        elif result:
            self.say("Loaded.")

    # --- showing and closing

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self.run(self.session.refresh)
        self.timer.start()

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        super().hideEvent(event)
        self.timer.stop()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.timer.stop()
        self.session.close()
        super().closeEvent(event)


def show_window(namespace: str | None = None) -> QtWidgets.QWidget:
    """Opens the Pose Solvers window, docked beside the Attribute Editor in a GUI Maya. namespace picks the rig it opens on (the
    Asset Editor's Poses row passes its rig's), and the window keeps it until the user picks another; None follows the active rig."""
    import bmaya.maya.posesolvers   # here, so the window's tests need no RigModules package

    session = bmaya.maya.posesolvers.make_session()
    if namespace and namespace in session.namespaces:
        session.select_namespace(namespace)
    window = PoseSolversWindow(session, parent=host.parent_window())
    return host.show(window, object_name=OBJECT_NAME, dock=True, width=420, height=760)
