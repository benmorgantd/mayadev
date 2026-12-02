"""The widgets that load a published rig and look: PublishedLoader, a rig version dropdown, a look dropdown and a Load
button over a PublishedLoadModel, and the Load Published Rig window that holds one beside an asset and rig picker
(RigModules design/published-builds.md, D81). Qt only, no Maya (host.py docks the window).

The loader holds no asset logic and does not know where its target comes from: the Asset Editor points it at the asset,
rig and look it is on, and the active rig panel at the active rig's. A failed load goes to the log, where every tool's
errors go, and to the loader's status line.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

import bmaya.core.log
import bmaya.maya.publishedload
from bmaya.maya_ui import host
from bmaya.maya_ui.assetwidgets import AssetPicker, OwnerCombo

OBJECT_NAME = "bmayaLoadPublished"


class PublishedLoader(QtWidgets.QWidget):
    """Rig version and look dropdowns and a Load button. loaded emits the new rig root after a build."""

    loaded = QtCore.Signal(str)

    def __init__(self, model: bmaya.maya.publishedload.PublishedLoadModel,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        layout = QtWidgets.QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.rig_combo = QtWidgets.QComboBox()
        self.rig_combo.setToolTip("The rig publish to build, newest first. A rig publish is built from its own copies "
                                  "of the skeleton, template, shapes and markers.")
        self.look_combo = QtWidgets.QComboBox()
        self.look_combo.setToolTip("The look publish to put on the rig. Looks are published separately from rigs, so "
                                   "a rig publish never picks one.")
        self.load_button = QtWidgets.QPushButton("Load Published")
        self.load_button.clicked.connect(self.load)
        self.message_label = QtWidgets.QLabel()
        self.message_label.setWordWrap(True)
        layout.addWidget(QtWidgets.QLabel("Rig"), 0, 0)
        layout.addWidget(self.rig_combo, 0, 1)
        layout.addWidget(QtWidgets.QLabel("Look"), 1, 0)
        layout.addWidget(self.look_combo, 1, 1)
        layout.addWidget(self.load_button, 2, 0, 1, 2)
        layout.addWidget(self.message_label, 3, 0, 1, 2)
        layout.setColumnStretch(1, 1)
        self.rig_combo.activated.connect(self._on_rig_picked)
        self.look_combo.activated.connect(self._on_look_picked)
        self.model.changed.connect(self.reload)   # held weakly: a closed loader drops out
        self.reload()

    def reload(self) -> None:
        """Fills both dropdowns from the model, and enables Load only when the model says it can run."""
        model = self.model
        self.rig_combo.blockSignals(True)
        self.look_combo.blockSignals(True)
        self.rig_combo.clear()
        for choice in model.rig_publishes:
            self.rig_combo.addItem(choice.text, choice.id)
            if not choice.can_build:
                self.rig_combo.setItemData(self.rig_combo.count() - 1, choice.why_not, QtCore.Qt.ItemDataRole.ToolTipRole)
        self.rig_combo.setCurrentIndex(max(0, self.rig_combo.findData(model.rig_publish)) if model.rig_publish else -1)
        self.look_combo.clear()
        for choice in model.looks:
            self.look_combo.addItem(choice.text)   # the combo's index is the index in model.looks
            if not choice.can_build:
                self.look_combo.setItemData(self.look_combo.count() - 1, choice.why_not, QtCore.Qt.ItemDataRole.ToolTipRole)
        current = model.look_choice
        self.look_combo.setCurrentIndex(model.looks.index(current) if current in model.looks else -1)
        self.rig_combo.blockSignals(False)
        self.look_combo.blockSignals(False)
        blocked = model.blocked
        self.rig_combo.setEnabled(bool(model.rig_publishes))
        self.look_combo.setEnabled(bool(model.looks))
        self.load_button.setEnabled(not blocked)
        self.load_button.setToolTip(blocked or "Build the chosen rig publish wearing the chosen look publish")
        self.message_label.setText(blocked)
        self.message_label.setVisible(bool(blocked))

    def load(self) -> None:
        """Builds the chosen publishes. An error goes to the log and the status line and never reaches Qt."""
        try:
            rig_root = self.model.load()
        except (RuntimeError, ValueError, OSError) as error:   # AssetError and AssetIdError are among them
            bmaya.core.log.error(str(error))
            self.message_label.setText(str(error))
            self.message_label.setVisible(True)
            return
        self.loaded.emit(rig_root)

    def _on_rig_picked(self, index: int) -> None:
        self.model.choose_rig_publish(self.rig_combo.itemData(index))

    def _on_look_picked(self, index: int) -> None:
        choice = self.model.looks[index]
        self.model.choose_look(choice.look, choice.publish)


class LoadPublishedWindow(QtWidgets.QWidget):
    """A window to load a published rig of any asset: an asset and rig picker above a PublishedLoader."""

    def __init__(self, session: bmaya.maya.publishedload.LoadPublishedSession,
                 parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Load Published Rig")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.session = session
        layout = QtWidgets.QVBoxLayout(self)
        self.picker = AssetPicker()
        self.picker.asset_picked.connect(lambda asset_id: self._run(lambda: self.session.set_asset(asset_id)))
        layout.addWidget(self.picker)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Rig"))
        self.rig_picker = OwnerCombo()
        self.rig_picker.owner_picked.connect(lambda name: self._run(lambda: self.session.set_rig(name)))
        row.addWidget(self.rig_picker, 1)
        self.refresh_button = QtWidgets.QPushButton("Refresh")
        self.refresh_button.setToolTip("Read the asset list and the publishes again")
        self.refresh_button.clicked.connect(lambda: self._run(self.session.refresh))
        row.addWidget(self.refresh_button)
        layout.addLayout(row)
        self.loader = PublishedLoader(session.model)
        layout.addWidget(self.loader)
        layout.addStretch(1)
        self.status_label = QtWidgets.QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.loader.loaded.connect(lambda rig_root: self.status_label.setText(f"Built {rig_root}"))
        self.session.changed.connect(self.reload)
        self.reload()

    def _run(self, command) -> None:
        self.status_label.setText("")
        try:
            command()
        except (RuntimeError, ValueError, OSError) as error:
            bmaya.core.log.error(str(error))
            self.status_label.setText(str(error))

    def reload(self) -> None:
        self.picker.set_ids(self.session.asset_ids, self.session.asset_id)
        self.rig_picker.set_names(self.session.rigs, self.session.rig, "none")


def show_window() -> QtWidgets.QWidget:
    """Opens the Load Published Rig window, floating above Maya's."""
    return host.show(LoadPublishedWindow(bmaya.maya.publishedload.LoadPublishedSession(), parent=host.parent_window()),
                     object_name=OBJECT_NAME, width=420, height=260)
