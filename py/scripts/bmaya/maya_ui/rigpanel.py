"""The active rig panel: widgets bound to a RigPanelSession (RigModules design/active-rig-panel.md, D50).

The panel is a launcher and a state display, in folding sections: Rig, Select, Pose, and Space when the one selected
control has a space switch, and IK/FK when the selection names a two-bone IK limb. Every button is one call on the session. It doesn't list controls: Maya's Outliner does
that, so the Select section has one button per module and side instead. Qt only, no Maya (host.py docks it).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

import bmaya.core.log
import bmaya.core.nodenames
import bmaya.core.usage
import bmaya.maya.rigpanel
import bmaya.maya_ui.driver_picker
import bmaya.maya_ui.publishedload
from bmaya.maya_ui import host, theme
from bmaya.maya_ui.widgets import CollapsibleSection, FlowBox

OBJECT_NAME = "bmayaRigPanel"
EMPTY_TEXT = "There is no RigModules rig in the scene."
SLIDER_STEPS = 100   # a weight slider moves in hundredths
ADD_MODIFIERS = QtCore.Qt.KeyboardModifier.ControlModifier | QtCore.Qt.KeyboardModifier.ShiftModifier


def driver_text(space: bmaya.maya.rigpanel.SpaceState) -> str:
    """"Current Driver: World" for one driver at full weight, or "Current Drivers: World 0.40, Chest 0.60" for a blend (the
    drivers that weigh something)."""
    if space.current >= 0:
        return f"Current Driver: {space.labels[space.current]}"
    active = [f"{label} {weight:.2f}" for label, weight in zip(space.labels, space.weights) if weight > 0.0]
    return f"Current Drivers: {', '.join(active)}" if active else "Current Drivers: none"


def group_labels(groups: list[bmaya.maya.rigpanel.ControlGroup]) -> list[str]:
    """A button label for each group: its module's name, plus its side when two groups share the module name."""
    names = [bmaya.core.nodenames.leaf_name(group.module) for group in groups]
    return [f"{name} {group.side}" if names.count(name) > 1 else name for name, group in zip(names, groups)]


class RigPanel(QtWidgets.QWidget):
    """The panel's window. Reads the session's rigs, rig and groups whenever its changed event emits."""

    def __init__(self, session: bmaya.maya.rigpanel.RigPanelSession, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Active Rig")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.session = session
        # A docked panel is destroyed with its workspace control, often without a closeEvent. Its session then stops
        # following the tracker, or the next active rig change would call a deleted widget.
        self.destroyed.connect(session.close)
        self.buttons: dict[str, QtWidgets.QPushButton] = {}
        self.group_buttons: list[QtWidgets.QPushButton] = []
        self.driver_picker: bmaya.maya_ui.driver_picker.DriverPicker | None = None

        # The sections scroll, so a dock shorter than they are keeps every control at its natural height instead of squeezing them.
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contents = QtWidgets.QWidget()
        scroll.setWidget(contents)
        outer.addWidget(scroll)
        layout = QtWidgets.QVBoxLayout(contents)
        self.rig_section = CollapsibleSection("Rig")
        self.select_section = CollapsibleSection("Select")
        self.pose_section = CollapsibleSection("Pose")
        self.space_section = CollapsibleSection("Space")
        self.limb_section = CollapsibleSection("IK/FK")
        for section in (self.rig_section, self.select_section, self.pose_section, self.space_section,
                        self.limb_section):
            layout.addWidget(section)
        layout.addStretch(1)

        header = QtWidgets.QHBoxLayout()
        self.rig_label = QtWidgets.QLabel()
        self.rig_combo = QtWidgets.QComboBox()
        self.rig_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.rig_combo.setMinimumContentsLength(12)
        header.addWidget(self.rig_label, 1)
        header.addWidget(self.rig_combo, 1)
        header.addWidget(self._button("refresh", "Refresh", self.session.refresh, "Read the scene's rigs again"))
        self.rig_section.content_layout.addLayout(header)
        self.empty_label = QtWidgets.QLabel(EMPTY_TEXT)
        self.rig_section.content_layout.addWidget(self.empty_label)
        self.provenance_label = QtWidgets.QLabel()
        self.provenance_label.setWordWrap(True)
        self.provenance_label.setToolTip("Whether the active rig was built from the asset's working files or from "
                                         "published versions of the rig and look")
        self.rig_section.content_layout.addWidget(self.provenance_label)
        self.loader = bmaya.maya_ui.publishedload.PublishedLoader(session.published)
        self.rig_section.content_layout.addWidget(self.loader)

        select_row = FlowBox()
        select_row.addWidget(self._button("select_all", "All", self.session.select_all, "Select every control of the rig"))
        select_row.addWidget(self._button("select_mirrors", "Mirror", self.session.select_mirrors,
                                          "Select the controls on the other side of the selected ones", "mirror"))
        self.select_section.content_layout.addWidget(select_row)
        self.groups_layout = FlowBox()
        self.select_section.content_layout.addWidget(self.groups_layout)

        pose = FlowBox()
        commands = (
            ("zero", "Zero", self.session.zero, "Set the selected controls, or the whole rig, to rest", ""),
            ("mirror_left_to_right", "Mirror L>R", lambda: self.session.mirror(True), "Copy the left pose to the right", "mirror"),
            ("mirror_right_to_left", "Mirror R>L", lambda: self.session.mirror(False), "Copy the right pose to the left", "mirror"),
            ("flip", "Flip", self.session.flip, "Swap the pose with the other side", "mirror"),
            ("key_rig", "Key", self.session.key_rig, "Key every control of the rig", "key"),
            ("key_modules", "Key Module", self.session.key_modules, "Key the modules of the selected controls", "module"),
        )
        for name, text, command, tip, icon in commands:
            pose.addWidget(self._button(name, text, command, tip, icon))
        self.pose_section.content_layout.addWidget(pose)

        self.space_label = QtWidgets.QLabel()
        self.space_layout = FlowBox()
        self.space_key = QtWidgets.QCheckBox("Key")
        self.space_key.setToolTip("Key the control on the previous frame and on this one, so the animation holds "
                                  "the old space up to the switch")
        self.driver_label = QtWidgets.QLabel()
        self.weight_layout = QtWidgets.QFormLayout()
        self.add_driver_button = QtWidgets.QPushButton("Add Driver")
        self.add_driver_button.setToolTip("Add a driver at weight 0, so nothing moves")
        self.add_driver_button.clicked.connect(self._on_add_driver_clicked)
        self.remove_driver_button = QtWidgets.QPushButton("Remove Last")
        self.remove_driver_button.setToolTip("Remove the last driver. Only the last can go, and the first stays.")
        self.remove_driver_button.clicked.connect(
            lambda checked=False: self.run(self.session.remove_driver, "rig_panel.remove_driver"))
        driver_row = QtWidgets.QHBoxLayout()
        driver_row.addWidget(self.add_driver_button)
        driver_row.addWidget(self.remove_driver_button)
        self.space_section.content_layout.addWidget(self.space_label)
        self.space_section.content_layout.addWidget(self.driver_label)
        self.space_section.content_layout.addWidget(self.space_layout)
        self.space_section.content_layout.addLayout(self.weight_layout)
        self.space_section.content_layout.addLayout(driver_row)
        self.space_section.content_layout.addWidget(self.space_key)
        self.space_buttons: list[QtWidgets.QPushButton] = []
        self.weight_sliders: list[QtWidgets.QSlider] = []

        self.limb_label = QtWidgets.QLabel()
        self.limb_key = QtWidgets.QCheckBox("Key")
        self.limb_key.setToolTip("Key the limb's controls on the previous frame and on this one, so the animation "
                                 "holds the old mode up to the switch")
        limb_row = FlowBox()
        self.limb_buttons: dict[str, QtWidgets.QPushButton] = {}
        for mode in bmaya.maya.rigpanel.IK_FK_BLENDS:
            button = QtWidgets.QPushButton(mode)
            button.setCheckable(True)
            button.setToolTip(f"Switch the limb to {mode}. The limb stays where it is.")
            button.clicked.connect(lambda checked=False, mode=mode: self._on_limb_clicked(mode))
            limb_row.addWidget(button)
            self.limb_buttons[mode] = button
        self.limb_section.content_layout.addWidget(self.limb_label)
        self.limb_section.content_layout.addWidget(limb_row)
        self.limb_section.content_layout.addWidget(self.limb_key)

        self.rig_combo.currentIndexChanged.connect(self._on_rig_picked)
        self.session.changed.connect(self.reload)
        # reload_space deletes the sliders, so it never runs inside one of their own signals (a release writes the weights, the session
        # emits spaces_changed, and a rebuild there would delete the slider that is still being delivered: a crash in Qt). One
        # zero-delay timer runs it after the signal returns.
        self._reload_space_timer = QtCore.QTimer(self)
        self._reload_space_timer.setSingleShot(True)
        self._reload_space_timer.setInterval(0)
        self._reload_space_timer.timeout.connect(self.reload_space)
        self.session.spaces_changed.connect(self.queue_reload_space)
        self.session.limb_changed.connect(self.reload_limb)
        self.reload()
        self.reload_space()
        self.reload_limb()

    def _button(self, name: str, text: str, command: Callable[[], None], tip: str,
                icon: str = "") -> QtWidgets.QPushButton:
        button = QtWidgets.QPushButton(text)
        if icon:
            button.setIcon(theme.icon(icon))
        button.setToolTip(tip)
        button.clicked.connect(lambda checked=False: self.run(command, f"rig_panel.{name}"))
        self.buttons[name] = button
        return button

    def run(self, command: Callable[[], None], action: str = "") -> None:
        """Runs a session command, recorded as the usage action (bmaya.core.usage; none for a run that is not a
        person's). An error from Maya goes to the log, where every tool's errors go, and never reaches Qt."""
        try:
            bmaya.core.usage.call(action, command)
        except RuntimeError as error:
            bmaya.core.log.error(str(error))

    def reload(self) -> None:
        """Fills the rig picker and the group buttons from the session."""
        session = self.session
        self.rig_combo.blockSignals(True)   # filling it is not the user picking a rig
        self.rig_combo.clear()
        for rig in session.rigs:
            self.rig_combo.addItem(f"{rig.namespace}  ({rig.rig_name})", rig.rig_root)
        if session.rig is not None:
            self.rig_combo.setCurrentIndex(self.rig_combo.findData(session.rig.rig_root))
        self.rig_combo.blockSignals(False)
        many = len(session.rigs) > 1
        self.rig_combo.setVisible(many)
        self.rig_label.setVisible(not many)
        self.rig_label.setText(f"{session.rig.namespace}  ({session.rig.rig_name})" if session.rig else "")

        for button in self.group_buttons:
            self.groups_layout.removeWidget(button)
            button.deleteLater()
        self.group_buttons = []
        for index, (group, label) in enumerate(zip(session.groups, group_labels(session.groups))):
            button = QtWidgets.QPushButton(label)
            button.setIcon(theme.icon("module"))
            button.setToolTip(f"{group.module_type}, {group.side}, {len(group.controls)} control(s). "
                              "Ctrl or Shift adds to the selection.")
            button.clicked.connect(lambda checked=False, group=group: self._on_group_clicked(group))
            self.groups_layout.addWidget(button)
            self.group_buttons.append(button)

        has_rig = session.rig is not None
        self.provenance_label.setText(bmaya.maya.rigpanel.provenance(session.rig))
        self.provenance_label.setVisible(has_rig)
        self.empty_label.setVisible(not has_rig)
        self.select_section.body.setEnabled(has_rig)
        self.pose_section.body.setEnabled(has_rig)

    def queue_reload_space(self) -> None:
        """Rebuilds the Space section once the signal that asked for it has returned."""
        self._reload_space_timer.start()

    def reload_space(self) -> None:
        """Shows the Space section for the selected control's space switch, or hides it when there is none."""
        for button in self.space_buttons:
            self.space_layout.removeWidget(button)
            button.deleteLater()
        self.space_buttons = []
        while self.weight_layout.rowCount():
            self.weight_layout.removeRow(0)
        self.weight_sliders = []
        space = self.session.space
        self.space_section.setVisible(space is not None)
        if space is None:
            return
        self.space_label.setText(bmaya.core.nodenames.leaf_name(space.control))
        # A module-owned control with user drivers: the owned space's buttons below, the drivers as sliders, and a line that
        # says how the two combine. Adding and removing those drivers is a template edit, so the buttons stay hidden.
        user = space.user_drivers
        self.driver_label.setText(space.driver_note if user is not None else driver_text(space))
        self.driver_label.setVisible(space.blendable or user is not None)
        self.add_driver_button.setVisible(space.blendable)
        self.remove_driver_button.setVisible(space.blendable)
        self.remove_driver_button.setEnabled(len(space.labels) > 1)
        if space.blendable or user is not None:
            labels, weights = (space.labels, space.weights) if user is None else (user.labels, user.weights)
            for label, weight in zip(labels, weights):
                slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
                slider.setRange(0, SLIDER_STEPS)
                slider.setValue(round(weight * SLIDER_STEPS))
                slider.setToolTip(f"The weight of {label}, 0 to 1")
                slider.sliderReleased.connect(self._on_weights_changed)
                slider.valueChanged.connect(lambda value, slider=slider: None if slider.isSliderDown() else self._on_weights_changed())
                self.weight_layout.addRow(label, slider)
                self.weight_sliders.append(slider)
        for index, label in enumerate(space.labels):
            button = QtWidgets.QPushButton(label)
            button.setCheckable(True)
            button.setChecked(index == space.current)
            button.clicked.connect(lambda checked=False, label=label: self._on_space_clicked(label))
            self.space_layout.addWidget(button)
            self.space_buttons.append(button)

    def reload_limb(self) -> None:
        """Shows the IK/FK section for the selected limb, or hides it when the selection names none."""
        limb = self.session.limb
        self.limb_section.setVisible(limb is not None)
        if limb is None:
            return
        self.limb_label.setText(f"{bmaya.core.nodenames.leaf_name(limb.module)}: {limb.mode}" if limb.mode != "Blend"
                                else f"{bmaya.core.nodenames.leaf_name(limb.module)}: blend {limb.blend:.2f}")
        for mode, button in self.limb_buttons.items():
            button.setChecked(limb.mode == mode)

    def _on_limb_clicked(self, mode: str) -> None:
        self.run(lambda: self.session.set_ik_fk(mode, key=self.limb_key.isChecked()), f"rig_panel.ik_fk.{mode.lower()}")
        self.reload_limb()   # a refused switch puts the checked button back on the current mode

    def _on_space_clicked(self, label: str) -> None:
        self.run(lambda: self.session.set_space(label, key=self.space_key.isChecked()), "rig_panel.set_space")
        self.queue_reload_space()   # a refused switch puts the checked button back on the current space

    def _on_weights_changed(self) -> None:
        weights = [slider.value() / SLIDER_STEPS for slider in self.weight_sliders]
        self.run(lambda: self.session.set_weights(weights, key=self.space_key.isChecked()), "rig_panel.set_weights")
        self.queue_reload_space()   # a refused change puts the sliders back on the current weights

    def open_driver_picker(self, settings: QtCore.QSettings | None = None) -> bmaya.maya_ui.driver_picker.DriverPicker | None:
        """Opens the Add Driver picker for the selected control, or raises the one that is open. The picker holds its control
        while the selection moves, and reads the drivers once, when it opens. None when no control is selected."""
        space = self.session.space
        if space is None:
            return None
        picker = self.driver_picker
        if picker is not None and picker.control == space.control:
            picker.raise_()
            picker.activateWindow()
            return picker
        picker = bmaya.maya_ui.driver_picker.DriverPicker(self.session, space.control, parent=self, settings=settings)
        picker.destroyed.connect(self._on_picker_destroyed)
        self.driver_picker = picker
        picker.show()
        return picker

    def _on_picker_destroyed(self, *args) -> None:
        self.driver_picker = None
        self.queue_reload_space()   # the picker added drivers: the sliders show them

    def _on_add_driver_clicked(self) -> None:
        self.run(self.open_driver_picker, "rig_panel.add_driver")

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        """The session reads the selected control's space only while the panel is showing."""
        super().showEvent(event)
        self.session.watch_selection(True)

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        super().hideEvent(event)
        self.session.watch_selection(False)

    def _on_group_clicked(self, group: bmaya.maya.rigpanel.ControlGroup) -> None:
        """Selects the group's controls in Maya. Ctrl or Shift adds them to the selection."""
        add = bool(QtWidgets.QApplication.keyboardModifiers() & ADD_MODIFIERS)
        self.run(lambda: self.session.select_group(group, add), "rig_panel.select_group")

    def _on_rig_picked(self, index: int) -> None:
        rig_root = self.rig_combo.itemData(index)
        if rig_root:
            self.run(lambda: self.session.set_active(rig_root), "rig_panel.pick_rig")


def show_window() -> QtWidgets.QWidget:
    """Opens the active rig panel, docked beside the Attribute Editor in a GUI Maya."""
    return host.show(RigPanel(bmaya.maya.rigpanel.RigPanelSession(), parent=host.parent_window()),
                     object_name=OBJECT_NAME, dock=True)
