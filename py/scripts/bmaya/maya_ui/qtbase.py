"""Base classes for Qt windows and widgets (PySide6). Layouts are written in code: no Qt Designer files. Showing a
window once, docking it and finding Maya's main window are in host.py."""

from bmaya.core import log, progressmanager
from bmaya.maya_ui import host, theme

from PySide6 import QtWidgets, QtCore
import shiboken6


class SimpleWindow(QtWidgets.QMainWindow):
    def __init__(self, parent=None, title="Simple Widget"):
        super(SimpleWindow, self).__init__(parent=parent)

        assert isinstance(title, str)
        self.title = title

        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(self.title)

        self.widget = QtWidgets.QWidget()
        self.mainLayout = QtWidgets.QVBoxLayout()
        self.widget.setLayout(self.mainLayout)
        self.setCentralWidget(self.widget)
        theme.apply(self)


class Tree(QtWidgets.QTreeWidget):
    def __init__(self, parent=None):
        super(Tree, self).__init__(parent)

        self.setAlternatingRowColors(True)
        self.setMaximumHeight(200)

        self.setDragEnabled(True)
        self.setAcceptDrops(True)

        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)

    @property
    def items(self):
        iterator = QtWidgets.QTreeWidgetItemIterator(self)
        _items = []
        while iterator.value():
            _items.append(iterator.value())
            iterator += 1
        return _items

    @property
    def topLevelItems(self):
        _topLevelItems = []
        for i in self.items:
            if not i.parent():
                _topLevelItems.append(i)
        return _topLevelItems


class TreeItem(QtWidgets.QTreeWidgetItem):
    def __init__(self, parent=None):
        super(TreeItem, self).__init__(parent)

        self.setFlags(self.flags() | QtCore.Qt.ItemFlag.ItemIsEditable)
        self.setSizeHint(0, QtCore.QSize(50, 20))
        self.setFirstColumnSpanned(True)

        self.setText(0, "Tree Item")

    @property
    def parents(self):
        _parents = []
        item = self
        while item.parent():
            _parents.append(item.parent())
            item = item.parent()
        return _parents

    @property
    def children(self):
        _children = []
        childCount = self.childCount()
        for i in range(childCount):
            _children.append(self.child(i))
        return _children

    @property
    def name(self):
        return str(self.text(0))


class Dialog(QtWidgets.QDialog):
    def __init__(self, parent=None, windowTitle="Dialog"):
        parent = parent or host.parent_window()
        super(Dialog, self).__init__(parent)

        self.setWindowFlags(
            self.windowFlags() & ~QtCore.Qt.WindowType.WindowContextHelpButtonHint
        )
        self.mainLayout = QtWidgets.QVBoxLayout()
        self.setLayout(self.mainLayout)
        self.setWindowTitle(windowTitle)
        theme.apply(self)


class ProgressWindow(SimpleWindow):
    windowSize = QtCore.QSize(350, 75)

    def __init__(self, parent=None, title="Progress Tracker"):
        super(ProgressWindow, self).__init__(parent=parent, title=title)

        # UI Initialization
        self.statusTextWidget = QtWidgets.QLabel("Ready...")
        self.progressBarWidget = QtWidgets.QProgressBar()
        self.progressBarWidget.setRange(0, 100)

        self.mainLayout.addWidget(self.statusTextWidget)
        self.mainLayout.addWidget(self.progressBarWidget)

        self.setFixedSize(self.windowSize)
        self.setWindowFlags(
            QtCore.Qt.WindowType.Drawer | QtCore.Qt.WindowType.WindowStaysOnTopHint
        )

        # The manager holds this listener weakly, so whoever opens the window keeps a reference to it.
        self._refreshing = False
        self.manager = progressmanager.ProgressManager()
        self.manager.changed.connect(self.refresh_ui)
        self.refresh_ui()

    def refresh_ui(self) -> None:
        """Shows the manager's state. Called by the manager's changed Event."""
        # Maya may have deleted the C++ window, and processEvents below can bring a second change in mid-refresh
        if self._refreshing or not shiboken6.isValid(self):
            return
        self._refreshing = True
        try:
            self._show_state()
        finally:
            self._refreshing = False

    def _show_state(self) -> None:
        if not self.manager.active:
            if self.isVisible():
                self.hide()  # Or self.hide() depending on reuse preference
            return

        if not self.isVisible():
            self.show()

        # Update Progress Bar Range and Value
        if self.progressBarWidget.maximum() != self.manager.max_value:
            self.progressBarWidget.setMaximum(self.manager.max_value)

        self.progressBarWidget.setValue(self.manager.current_value)

        # Update Status Text
        clean_text = self.manager.status_text.replace("...", "") + "..."
        if self.statusTextWidget.text() != clean_text:
            self.statusTextWidget.setText(clean_text)
            log.info(self.manager.status_text)

        # Draws the change during a long task on the main thread. User input waits, so a click can't start another
        # task inside this one.
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
