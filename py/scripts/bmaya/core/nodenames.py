"""Names of Maya nodes as strings: the leaf of a DAG path, a namespace, a name without either. Plain Python, no Maya, so core
and the Maya layer parse a node name one way."""

from __future__ import annotations


def short_name(node: str) -> str:
    """A node's name without its DAG path: '|grp|hero:arm_CON' is 'hero:arm_CON'."""
    return node.rsplit("|", 1)[-1]


def split_node(node: str) -> tuple[str, str]:
    """(namespace, name) of a node path: 'hero:shoulderFix_00_L_CON' is ('hero', 'shoulderFix_00_L_CON'). The root namespace
    is '', and a leading colon is dropped."""
    namespace, _, name = short_name(node).rpartition(":")
    return namespace.lstrip(":"), name


def namespace_of(node: str) -> str:
    """The namespace of a node, '' for the root namespace."""
    return split_node(node)[0]


def leaf_name(node: str) -> str:
    """A node name without its path and namespace."""
    return split_node(node)[1]
