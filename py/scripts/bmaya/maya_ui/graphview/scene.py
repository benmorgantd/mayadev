"""The graph scene: builds the items from a graph and a LayoutState, keeps edges attached, and turns every user change into a
(text, old state, new state) the window puts on its undo stack. The scene never undoes by itself: `apply_state` is how both
undo and redo reach it."""

from __future__ import annotations

import dataclasses

from PySide6 import QtCore, QtGui, QtWidgets

from bmaya.core.rigtemplate import graph as rig_graph
from bmaya.core.rigtemplate import layout
from bmaya.maya_ui import theme
from bmaya.maya_ui.graphview import items

MOVE_EPSILON = 0.01
DIMMED = 0.18


def port_use_lines(node: rig_graph.Node, outgoing: bool, name: str) -> list[str]:
    """What a port can be used for, one line per use, for its tooltip. The marks beside the port say the same."""
    lines: list[str] = []
    locked = node.locked.get((outgoing, name))
    if locked:
        lines.append(f"The module has this only with {locked} on. Connecting to it turns {locked} on.")
    port = node.port_info.get((outgoing, name))
    if port is not None and port.matrix_only:
        lines.append("It has no control, so it is a matrix, not a DAG parent." if outgoing else "It has no control: it only says where its matrix comes from.")
    wording = {rig_graph.DAG: ("Grey square: a DAG parent (parentStructure).", "Grey square: takes a DAG parent (parentStructure)."),
               rig_graph.MATRIX: ("Blue square: a matrix parent (matrixParentStructure; hold Shift to connect one).",
                                  "Blue square: takes a matrix parent (matrixParentStructure; a plug with a control needs Shift)."),
               rig_graph.CONSTRAINT: ("Amber diamond: a constraint driver (a constraint's drivers list).", "Amber diamond: a constraint target (the constraint's target).")}
    uses = items.uses_of(node, outgoing, name)
    for use in (rig_graph.DAG, rig_graph.MATRIX, rig_graph.CONSTRAINT):
        if use in uses and not (use == rig_graph.MATRIX and rig_graph.DAG in uses):   # a port with a DAG parent is a matrix parent too: one line says it
            lines.append(wording[use][0 if outgoing else 1])
    if rig_graph.DAG in uses:
        lines.append("Hold Shift when connecting for a matrix parent instead.")
    return lines


class GraphScene(QtWidgets.QGraphicsScene):
    userChanged = QtCore.Signal(str, object, object)   # text, old LayoutState, new LayoutState
    connectRequested = QtCore.Signal(str, str, str, str, bool)   # source module, its socket, target module, its plug, matrix (Shift held)
    connectRefused = QtCore.Signal(str)                          # why a drop made no connection
    commentEditRequested = QtCore.Signal(str)                    # a comment's id, double-clicked: the window asks for its new text

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.graph = rig_graph.Graph()
        self.state = layout.LayoutState()
        self.nodes: dict[str, items.NodeItem] = {}
        self.pill_for: dict[str, items.PillItem] = {}
        self.edges: list[items.EdgeItem] = []
        self.groups: dict[str, items.GroupItem] = {}
        self.comments: dict[str, items.CommentItem] = {}
        self.show_implicit = False
        self.show_constraint_edges = False
        self._applying = False
        self._connect: tuple[str, bool, str] | None = None   # (node id, outgoing, port) a connection is being dragged from
        self._rubber: QtWidgets.QGraphicsPathItem | None = None
        self.selectionChanged.connect(self.update_edges)

    # ---- building --------------------------------------------------------------------------

    def load(self, graph: rig_graph.Graph, state: layout.LayoutState | None) -> layout.LayoutState:
        """Shows a graph. With no state (or one that misses nodes) the missing positions come from `layout.auto_layout`. Returns
        the state in use."""
        items.rescale()   # the boxes follow the font, which follows the display scale
        self.blockSignals(True)   # clearing deselects every item, and nothing should react to items that are being deleted
        try:
            self.clear()
        finally:
            self.blockSignals(False)
        self.graph = graph
        self.nodes, self.pill_for, self.edges, self.groups, self.comments = {}, {}, [], {}, {}
        state = state.copy() if state else layout.LayoutState()
        for node in graph.placed_nodes():
            pills = graph.pills_for(node.id) if node.kind in (rig_graph.MODULE, rig_graph.LAYOUT) else []
            item = items.NodeItem(node, state.mode_of(node.id), pills, state.sizes.get(node.id), state.port_groups)
            self.addItem(item)
            self.nodes[node.id] = item
            for pill in item.pill_items:
                self.pill_for.setdefault(pill.node.id, pill)
        for edge in graph.edges:
            edge_item = items.EdgeItem(edge)
            self.addItem(edge_item)
            self.edges.append(edge_item)
        if any(node_id not in state.positions for node_id in self.nodes):
            fresh = self.auto_positions(state)
            for node_id, position in fresh.items():
                state.positions.setdefault(node_id, position)
        known = set(self.nodes) | {comment.id for comment in state.comments}
        state.groups = [group for group in state.groups if len([m for m in group.members if m in known]) > 1]
        for group in state.groups:
            group.members = [member for member in group.members if member in known]
        self.apply_state(state)
        return self.state

    def auto_positions(self, state: layout.LayoutState) -> dict[str, tuple[float, float]]:
        def size(node_id: str) -> tuple[float, float]:
            item = self.nodes[node_id]
            override = state.sizes.get(node_id)
            return (items.box_size(item.node, state.mode_of(node_id), override, state.port_groups)[0],
                    items.node_height(item.node, state.mode_of(node_id), len(item.pill_items), override, state.port_groups))
        return layout.auto_layout(self.graph, size, column_gap=items.COLUMN_GAP, gap=items.ROW_GAP)

    # ---- state -----------------------------------------------------------------------------

    def apply_state(self, state: layout.LayoutState) -> None:
        """Makes the scene look like `state`. Undo, redo and the first load all come here."""
        self._applying = True
        try:
            self.state = state.copy()
            for node_id, item in self.nodes.items():
                item.override = self.state.sizes.get(node_id)
                item.port_groups = dict(self.state.port_groups)
                item.set_mode(self.state.mode_of(node_id))
                if node_id in self.state.positions:
                    item.setPos(*self.state.positions[node_id])
            self._sync_comments()
            wanted = {group.name for group in self.state.groups}
            for name in [name for name in self.groups if name not in wanted]:
                self.removeItem(self.groups.pop(name))
            for group in self.state.groups:
                if group.name in self.groups:
                    self.groups[group.name].group = group
                    self.groups[group.name].set_collapsed(group.collapsed)
                else:
                    self.groups[group.name] = items.GroupItem(group)
                    self.addItem(self.groups[group.name])
            self._place_groups()
        finally:
            self._applying = False
        self.update_edges()
        self.setSceneRect(self.itemsBoundingRect().adjusted(-4000, -4000, 4000, 4000))

    def _sync_comments(self) -> None:
        """Makes the comment items the state's: the missing ones are made, the others change their text, tint, place and size."""
        wanted = {comment.id: comment for comment in self.state.comments}
        for comment_id in [comment_id for comment_id in self.comments if comment_id not in wanted]:
            self.removeItem(self.comments.pop(comment_id))
        for comment_id, comment in wanted.items():
            item = self.comments.get(comment_id)
            if item is None:
                item = self.comments[comment_id] = items.CommentItem(dataclasses.replace(comment))   # its own copy: a drag changes it before the state does
                self.addItem(item)
            else:
                item.comment = dataclasses.replace(comment)
            item.setPos(*comment.pos)
            item.refresh()

    def current_state(self) -> layout.LayoutState:
        state = self.state.copy()
        state.positions = {node_id: (item.x(), item.y()) for node_id, item in self.nodes.items()}
        state.sizes = {node_id: item.override for node_id, item in self.nodes.items() if item.override}
        state.modes = {node_id: mode for node_id, mode in state.modes.items() if node_id in self.nodes}   # what a vanished node left behind is dropped
        state.port_groups = {key: value for key, value in state.port_groups.items() if key.partition("/")[0] in self.nodes}
        for comment in state.comments:
            item = self.comments.get(comment.id)
            if item is not None:
                comment.pos, comment.size = (item.x(), item.y()), tuple(item.comment.size)
        return state

    def _item(self, member: str) -> items.NodeItem | items.CommentItem | None:
        """The item of a group's member: a node, or a comment."""
        return self.nodes.get(member) or self.comments.get(member)

    def _members_rect(self, group: layout.Group) -> QtCore.QRectF:
        rect = QtCore.QRectF()
        for member in group.members:
            item = self._item(member)
            if item is not None:
                rect = rect.united(item.scene_rect())
        return rect

    def _place_groups(self) -> None:
        for group in self.state.groups:
            item = self.groups[group.name]
            rect = self._members_rect(group)
            for member in group.members:
                self._item(member).setVisible(not group.collapsed)
            if group.collapsed:
                item.setPos(rect.topLeft())
            else:
                item.set_frame(rect)
            item.last_pos = item.pos()
        for member_id, item in list(self.nodes.items()) + list(self.comments.items()):
            if self.state.group_of(member_id) is None:
                item.setVisible(True)

    # ---- changes the user makes ------------------------------------------------------------

    def _emit(self, text: str, new: layout.LayoutState) -> None:
        self.userChanged.emit(text, self.state.copy(), new)

    def drag_finished(self) -> None:
        new = self.current_state()
        moved = any(abs(new.positions[key][0] - old[0]) > MOVE_EPSILON or abs(new.positions[key][1] - old[1]) > MOVE_EPSILON
                    for key, old in self.state.positions.items() if key in new.positions)
        resized = new.sizes != self.state.sizes
        for comment in new.comments:
            old_comment = self.state.comment(comment.id)
            if old_comment is not None:
                moved = moved or any(abs(a - b) > MOVE_EPSILON for a, b in zip(comment.pos, old_comment.pos))
                resized = resized or any(abs(a - b) > MOVE_EPSILON for a, b in zip(comment.size, old_comment.size))
        if moved or resized:
            self._emit("Resize node" if resized and not moved else "Move nodes", new)

    def node_moved(self, item: items.NodeItem) -> None:
        if self._applying:
            return
        self.update_edges()
        for group in self.state.groups:
            if not group.collapsed and item.node.id in group.members:
                self.groups[group.name].set_frame(self._members_rect(group))

    node_resized = node_moved

    def comment_moved(self, item: items.CommentItem) -> None:
        if self._applying:
            return
        for group in self.state.groups:
            if not group.collapsed and item.comment.id in group.members:
                self.groups[group.name].set_frame(self._members_rect(group))

    def set_hover_port(self, node_id: str, port: tuple[bool, str] | None) -> None:
        """Brightens the edges that end at the port under the cursor."""
        for edge_item in self.edges:
            edge = edge_item.edge
            hit = port is not None and ((port[0] and edge.source == node_id and edge.source_port == port[1])
                                        or (not port[0] and edge.target == node_id and edge.target_port == port[1]))
            edge_item.set_highlight(hit)

    # ---- connecting ------------------------------------------------------------------------

    def begin_connect(self, item: items.NodeItem, outgoing: bool, port: str) -> None:
        """A drag from a socket (outgoing) or a child plug starts a rubber band that follows the cursor."""
        self._connect = (item.node.id, outgoing, port)
        pen = QtGui.QPen(QtGui.QColor(theme.GRAPH_SELECT), 1.6, QtCore.Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        self._rubber = QtWidgets.QGraphicsPathItem()
        self._rubber.setPen(pen)
        self._rubber.setZValue(items.Z_EDGE + 1)
        self.addItem(self._rubber)
        self.update_connect(item.port_pos(outgoing, port))

    def update_connect(self, cursor: QtCore.QPointF) -> None:
        if self._connect is None or self._rubber is None:
            return
        node_id, outgoing, port = self._connect
        anchor = self.nodes[node_id].port_pos(outgoing, port)
        start, end = (anchor, cursor) if outgoing else (cursor, anchor)
        path = QtGui.QPainterPath(start)
        reach = max(40.0, abs(end.x() - start.x()) * 0.5)
        path.cubicTo(start.x() + reach, start.y(), end.x() - reach, end.y(), end.x(), end.y())
        self._rubber.setPath(path)
        self._light_drop(cursor)

    def _light_drop(self, cursor: QtCore.QPointF | None) -> None:
        """Lights what the dragged connection would connect to: the port under the cursor when it is of the right kind, else the module
        (a drop on it offers its ports in a list). `cursor` None puts every light out."""
        node_id, outgoing, port = self._connect if self._connect is not None else ("", False, "")
        target = None
        if cursor is not None:
            target = next((item for item in self.items(cursor) if isinstance(item, items.NodeItem) and item.node.id != node_id), None)
        hit = target.port_at(target.mapFromScene(cursor)) if target is not None else None
        for item in self.nodes.values():
            if item is target:
                item.set_drop(hit if hit is not None and hit[0] != outgoing else None, hit is None or hit[0] == outgoing)
            elif item.node.id == node_id and cursor is not None:
                item.set_drop(None, False, (outgoing, port))
            else:
                item.set_drop(None, False)

    def finish_connect(self, drop: QtCore.QPointF, matrix: bool) -> None:
        """Ends the drag. Dropped on a child plug (from a socket) or a socket (from a child plug) of another module, it asks for the
        connection; anywhere else it says why nothing happened."""
        if self._connect is None:
            return
        node_id, outgoing, port = self._connect
        self._light_drop(None)
        self._connect = None
        if self._rubber is not None:
            self.removeItem(self._rubber)
            self._rubber = None
        target = next((item for item in self.items(drop) if isinstance(item, items.NodeItem)), None)
        if target is None:
            self.connectRefused.emit("Drop on a module: on one of its ports, or on the node itself to pick the port from a list.")
            return
        if target.node.id == node_id:
            self.connectRefused.emit("A module cannot be its own parent.")
            return
        hit = target.port_at(target.mapFromScene(drop))
        if hit is not None and hit[0] != outgoing:
            name = hit[1]
        else:
            # Not on a port of the right kind: offer every port of the module that fits, the ones that are not drawn too (bind_3).
            choices = target.node.plug_choices if outgoing else target.node.socket_choices
            if not choices:
                self.connectRefused.emit(f"{target.node.id} has no {'child plugs' if outgoing else 'sockets'} to connect.")
                return
            name = self.port_chooser(choices, f"{'Child plug' if outgoing else 'Socket'} of {target.node.id}")
            if name is None:
                return
        if outgoing:
            self.connectRequested.emit(node_id, port, target.node.id, name, matrix)
        else:
            self.connectRequested.emit(target.node.id, name, node_id, port, matrix)

    @staticmethod
    def port_chooser(names: list[str], title: str) -> str | None:
        """Asks which port, from a menu at the cursor. A test replaces this."""
        menu = QtWidgets.QMenu()
        menu.addSection(title)
        actions = []
        for name in names:
            action = QtGui.QAction(name, menu)   # built explicitly: addAction(text) returns a deleted object in a GUI Maya
            menu.addAction(action)
            actions.append(action)
        chosen = menu.exec(QtGui.QCursor.pos())
        return chosen.text() if chosen is not None else None

    def describe_port(self, node_id: str, outgoing: bool, name: str) -> str:
        """The tooltip of a port: what it is, and what the template connects to it."""
        lines = [f"{'Socket' if outgoing else 'Child plug'} {name} of {node_id}",
                 "Other modules take their parent from a socket." if outgoing else "A child plug takes its parent from the socket connected to it."]
        node = self.graph.nodes.get(node_id)
        if node is not None:
            lines += port_use_lines(node, outgoing, name)
        for edge in self.graph.edges:
            kind = {rig_graph.DAG: "DAG parent", rig_graph.MATRIX: "matrix parent", rig_graph.DRIVER: "constraint driver"}[edge.kind]
            if outgoing and edge.source == node_id and edge.source_port == name and not edge.implicit:
                lines.append(f"{kind} of {edge.target}.{edge.target_port}" if edge.kind != rig_graph.DRIVER else f"{kind} of {edge.target}")
            elif not outgoing and edge.target == node_id and edge.target_port == name and not edge.implicit:
                lines.append(f"{kind} from {edge.source}.{edge.source_port}")
        return "\n".join(lines)

    def group_moved(self, item: items.GroupItem) -> None:
        if self._applying:
            return
        delta = item.pos() - item.last_pos
        item.last_pos = item.pos()
        self._applying = True
        try:
            for member in item.group.members:
                self._item(member).moveBy(delta.x(), delta.y())
        finally:
            self._applying = False
        self.update_edges()

    def set_mode(self, node_ids: list[str], mode: str) -> None:
        if not node_ids:
            return
        new = self.current_state()
        for node_id in node_ids:
            item = self.nodes[node_id]
            new.sizes.pop(node_id, None)   # a node changing mode goes back to the size its text needs
            delta = items.node_height(item.node, mode, len(item.pill_items), None, new.port_groups) - item.total_height()
            new.modes[node_id] = mode
            x, y = new.positions[node_id]
            if delta:   # the nodes below it in its column move with its bottom edge, so a taller node never covers them
                for other, (other_x, other_y) in list(new.positions.items()):
                    if other != node_id and abs(other_x - x) < 1 and other_y > y:
                        new.positions[other] = (other_x, other_y + delta)
        self._emit(f"Collapse mode: {mode}", new)

    def toggle_family(self, node_id: str, row: items.Row) -> None:
        """Opens or folds a node's numbered ports (index_<n>, bind_<n>)."""
        new = self.current_state()
        new.port_groups[f"{node_id}/{row.name}"] = not row.open
        item = self.nodes[node_id]
        delta = items.node_height(item.node, item.mode, len(item.pill_items), item.override, new.port_groups) - item.total_height()
        x, y = new.positions[node_id]
        if delta:   # the nodes below in its column move with its bottom edge
            for other, (other_x, other_y) in list(new.positions.items()):
                if other != node_id and abs(other_x - x) < 1 and other_y > y:
                    new.positions[other] = (other_x, other_y + delta)
        self._emit(f"{'Open' if not row.open else 'Fold'} {row.name} ports", new)

    def set_default_mode(self, mode: str) -> None:
        """Every node to one mode. The boxes change size, so the graph is laid out again."""
        new = self.current_state()
        new.default_mode, new.modes, new.sizes = mode, {}, {}
        new.positions = self.auto_positions(new)
        self._emit(f"Collapse mode: all {mode}", new)

    def auto_layout(self) -> None:
        new = self.current_state()
        new.positions = self.auto_positions(new)
        self._emit("Auto layout", new)

    def group_selected(self, name: str) -> bool:
        """Groups the selected nodes under `name`. False when fewer than two can be grouped or the name is taken."""
        members = [member for member in self.selected_member_ids() if member != rig_graph.LAYOUT_ID and self.state.group_of(member) is None]
        if len(members) < 2 or not name or name in self.groups:
            return False
        new = self.current_state()
        new.groups.append(layout.Group(name, members))
        self._emit(f"Group {name}", new)
        return True

    # ---- comments --------------------------------------------------------------------------

    def add_comment(self, at: QtCore.QPointF, framed: bool = False) -> str:
        """A new empty comment with its top left at `at`. Returns its id."""
        new = self.current_state()
        comment = layout.Comment(layout.new_comment_id({c.id for c in new.comments}), "", (at.x(), at.y()), framed=framed)
        new.comments.append(comment)
        self._emit("Add frame" if framed else "Add comment", new)
        return comment.id

    def edit_comment(self, comment_id: str, text: str | None = None, color: str | None = None, framed: bool | None = None) -> None:
        """Changes the text, tint or framing of a comment: one undo step. Nothing that is the same as it was makes a step."""
        new = self.current_state()
        comment = new.comment(comment_id)
        if comment is None:
            return
        before = dataclasses.replace(comment)
        comment.text = comment.text if text is None else text
        comment.color = comment.color if color is None else color
        comment.framed = comment.framed if framed is None else framed
        if comment != before:
            self._emit("Edit comment" if text is not None else "Change comment", new)

    def delete_comments(self, ids: list[str]) -> None:
        new = self.current_state()
        new.remove_comments(set(ids))
        if len(new.comments) != len(self.state.comments):
            self._emit("Delete comment", new)

    def ungroup(self, name: str) -> None:
        new = self.current_state()
        new.groups = [group for group in new.groups if group.name != name]
        self._emit(f"Ungroup {name}", new)

    def toggle_group(self, name: str) -> None:
        new = self.current_state()
        for group in new.groups:
            if group.name == name:
                group.collapsed = not group.collapsed
        self._emit(f"Collapse group {name}", new)

    def rename_group(self, old: str, new_name: str) -> bool:
        if not new_name or new_name in self.groups:
            return False
        new = self.current_state()
        for group in new.groups:
            if group.name == old:
                group.name = new_name
        self._emit(f"Rename group {old}", new)
        return True

    # ---- reading ---------------------------------------------------------------------------

    def selected_edges(self) -> list[rig_graph.Edge]:
        return [item.edge for item in self.selectedItems() if isinstance(item, items.EdgeItem)]

    def selected_pill_ids(self) -> list[str]:
        return [item.node.id for item in self.selectedItems() if isinstance(item, items.PillItem)]

    def selected_member_ids(self) -> list[str]:
        """What a group can hold: the selected nodes and comments, and the members of a selected group."""
        ids: list[str] = []
        for item in self.selectedItems():
            if isinstance(item, items.NodeItem):
                ids.append(item.node.id)
            elif isinstance(item, items.CommentItem):
                ids.append(item.comment.id)
            elif isinstance(item, items.GroupItem):
                ids.extend(item.group.members)
        return ids

    def selected_node_ids(self) -> list[str]:
        return [member for member in self.selected_member_ids() if not layout.is_comment_id(member)]

    def selected_comment_ids(self) -> list[str]:
        return [member for member in self.selected_member_ids() if layout.is_comment_id(member)]

    def selected_frameable(self) -> bool:
        """True when F has a selection to frame (a node, a group or a pill's module), false when it frames everything."""
        return any(isinstance(item, (items.NodeItem, items.GroupItem, items.PillItem, items.CommentItem)) for item in self.selectedItems())

    def selected_group_names(self) -> list[str]:
        return [item.group.name for item in self.selectedItems() if isinstance(item, items.GroupItem)]

    def selected_description(self) -> str:
        selected = self.selectedItems()
        if len(selected) == 1:
            item = selected[0]
            if isinstance(item, items.EdgeItem):
                edge = item.edge
                return f"{edge.source}.{edge.source_port} > {edge.target}.{edge.target_port}"
            if isinstance(item, items.CommentItem):
                return "comment" if not item.comment.framed else "frame"
            return item.node.id if isinstance(item, (items.NodeItem, items.PillItem)) else item.group.name
        return f"{len(selected)} selected" if selected else ""

    def frame_rect(self, selected_only: bool) -> QtCore.QRectF:
        """The scene rectangle `F` frames: the selected nodes and groups, else every visible one."""
        chosen = [item for item in self.selectedItems() if isinstance(item, (items.NodeItem, items.GroupItem, items.CommentItem))] if selected_only else []
        if selected_only and not chosen:
            chosen = [item for item in self.selectedItems() if isinstance(item, items.PillItem)]
            chosen = [pill.parentItem() for pill in chosen]
        if not chosen:
            chosen = [item for item in list(self.nodes.values()) + list(self.groups.values()) + list(self.comments.values()) if item.isVisible()
                      and not (isinstance(item, items.GroupItem) and not item.group.collapsed)]
        rect = QtCore.QRectF()
        for item in chosen:
            if isinstance(item, items.NodeItem):
                rect = rect.united(item.scene_rect())
            else:
                rect = rect.united(item.sceneBoundingRect())
        return rect

    # ---- edges and filter ------------------------------------------------------------------

    def set_edge_options(self, show_implicit: bool | None = None, show_constraint_edges: bool | None = None) -> None:
        if show_implicit is not None:
            self.show_implicit = show_implicit
        if show_constraint_edges is not None:
            self.show_constraint_edges = show_constraint_edges
        self.update_edges()

    def set_filter(self, text: str) -> list[str]:
        """Dims every node that does not match (by name or type) and returns the ids that do."""
        text = text.strip().lower()
        matches = []
        for node_id, item in self.nodes.items():
            hit = not text or text in node_id.lower() or text in item.node.type.lower()
            item.setOpacity(1.0 if hit else DIMMED)
            if hit and text:
                matches.append(node_id)
        return matches

    def _host_of(self, node_id: str) -> str:
        pill = self.pill_for.get(node_id)
        return pill.parentItem().node.id if pill is not None else node_id

    def _collapsed_group(self, node_id: str) -> items.GroupItem | None:
        group = self.state.group_of(node_id)
        return self.groups.get(group.name) if group is not None and group.collapsed else None

    def _end(self, node_id: str, outgoing: bool, port: str) -> QtCore.QPointF:
        grouped = self._collapsed_group(self._host_of(node_id))
        if grouped is not None:
            return grouped.port_pos(outgoing)
        pill = self.pill_for.get(node_id)
        if pill is not None:
            return pill.anchor()
        return self.nodes[node_id].port_pos(outgoing, port)

    def _edge_shown(self, edge: rig_graph.Edge) -> bool:
        if edge.implicit and not self.show_implicit:
            return False
        if edge.source not in self.nodes or (edge.target not in self.nodes and edge.target not in self.pill_for):
            return False
        target_host = self._host_of(edge.target)
        source_group, target_group = self._collapsed_group(edge.source), self._collapsed_group(target_host)
        if source_group is not None and source_group is target_group:
            return False
        if edge.kind == rig_graph.DRIVER and not self.show_constraint_edges:
            return self._edge_active(edge)
        return True

    def _edge_active(self, edge: rig_graph.Edge) -> bool:
        """Whether what a constraint or implicit wire belongs to is selected: the constraint's pill or its module, or for an implicit
        parent either end. Other wires are always active."""
        if edge.kind == rig_graph.DRIVER:
            return self.pill_for[edge.target].isSelected() or self.nodes[self._host_of(edge.target)].isSelected()
        if edge.implicit:
            return self.nodes[edge.source].isSelected() or self.nodes[self._host_of(edge.target)].isSelected()
        return True

    def update_edges(self) -> None:
        if self._applying:
            return
        for edge_item in self.edges:
            edge = edge_item.edge
            shown = self._edge_shown(edge)
            edge_item.setVisible(shown)
            if shown:
                edge_item.set_ends(self._end(edge.source, True, edge.source_port), self._end(edge.target, False, edge.target_port))
                edge_item.set_highlight(edge_item.isSelected())
                edge_item.set_faded(not self._edge_active(edge))
