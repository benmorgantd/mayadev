"""What the models of the Asset Editor's tabs share: a changed event, and reading the scene only while the tab shows."""

from __future__ import annotations

import bmaya.core.observable


class TabModel:
    """A tab's model. changed emits with no arguments after a read. A subclass reads the scene in refresh."""

    def __init__(self, selection_changed: bmaya.core.observable.Event) -> None:
        self.changed = bmaya.core.observable.Event()
        self.active = False
        selection_changed.connect(self._on_selection_changed)

    def set_active(self, active: bool) -> None:
        """A view calls it with True while the tab shows (and the model reads then), False when it hides."""
        self.active = active
        if active:
            self.refresh()
        else:
            self.end_scrub()   # a drag cut short by the tab hiding must not leave its undo chunk open

    def end_scrub(self) -> None:
        """Closes the undo chunk of a drag that is open. A model with drags overrides it."""

    def refresh(self) -> None:
        raise NotImplementedError

    def _on_selection_changed(self) -> None:
        if self.active:
            self.refresh()
