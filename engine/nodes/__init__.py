"""Node registry. Importing this package registers every built-in node type."""
from engine.nodes.base import NODE_REGISTRY, NodeContext, NodeType, node_type  # noqa: F401
from engine.nodes import builtin  # noqa: F401  (registers built-ins on import)
