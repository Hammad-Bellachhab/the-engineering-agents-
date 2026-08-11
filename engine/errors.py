"""Engine exception hierarchy.

The retryable flag on NodeError is the DDIA-informed core of the design: only
transient faults (network timeouts, 5xx responses, contended resources) should
be retried, and every retry must be safe to repeat — configuration mistakes and
4xx-style caller errors fail fast instead of burning retry budget.
"""


class WorkflowError(Exception):
    """The workflow document itself is invalid (bad graph, unknown node type)."""


class ExpressionError(WorkflowError):
    """An {{ expression }} failed to parse, was rejected as unsafe, or raised."""


class NodeError(Exception):
    """A node failed at execution time."""

    def __init__(self, message, retryable=False, cause=None):
        super().__init__(message)
        self.retryable = retryable
        self.cause = cause
