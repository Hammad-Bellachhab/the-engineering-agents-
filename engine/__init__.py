"""The Agency workflow engine — an n8n-inspired, DDIA-informed automation runtime.

Stdlib-only (Python 3.9+), like everything else in this repo. Workflows are JSON
documents (see workflows/ and docs/WORKFLOW-ENGINE.md): named nodes wired by
port-labeled connections, executed as a DAG with per-node retry policies and an
append-only, event-sourced run journal that supports resume and idempotent runs.

Public surface:
    from engine import load_workflow, Executor
    from engine.nodes import NODE_REGISTRY, node_type, NodeType
"""
from engine.executor import Executor, Workflow, load_workflow  # noqa: F401
from engine.errors import ExpressionError, NodeError, WorkflowError  # noqa: F401

__version__ = "1.0.0"
