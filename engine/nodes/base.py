"""Node model: items, the type registry, and the execution-time context.

Mirrors n8n's data model: node-to-node data is a list of *items*, each a dict
with a "json" payload (``{"json": {...}}``). Nodes read items from named input
ports and emit items on named output ports; branching nodes (if/switch) simply
emit on more than one port.
"""
from engine.errors import WorkflowError
from engine.expressions import resolve

NODE_REGISTRY = {}


def item(payload):
    """Wrap a plain payload dict into an engine item."""
    return {"json": payload}


def jsons(items):
    """Unwrap items back to a list of payloads."""
    return [i.get("json", {}) for i in items]


def node_type(name, inputs=("main",), outputs=("main",), trigger=False):
    """Class decorator registering a NodeType implementation under `name`."""
    def register(cls):
        if name in NODE_REGISTRY:
            raise WorkflowError(f"duplicate node type registration: {name}")
        cls.type_name = name
        cls.inputs = tuple(inputs)
        cls.outputs = tuple(outputs)
        cls.is_trigger = trigger
        NODE_REGISTRY[name] = cls
        return cls
    return register


class NodeType:
    """Base class for node implementations. Subclasses override run()."""

    type_name = None
    inputs = ("main",)
    outputs = ("main",)
    is_trigger = False

    def run(self, ctx):
        """Execute; return {port_name: [items]} (or a bare list, meaning 'main')."""
        raise NotImplementedError


class NodeContext:
    """Everything a node sees at execution time."""

    def __init__(self, spec, inputs, expr_context, workflow, run_id, root, log):
        self.spec = spec                      # NodeSpec (name, type, parameters, ...)
        self.name = spec.name
        self._inputs = inputs                 # {port: [items]}
        self._expr_context = expr_context     # base context (no $json binding)
        self.workflow = workflow
        self.run_id = run_id
        self.root = root                      # repo root Path (cwd for relative paths)
        self.log = log                        # callable(str)

    def items(self, port="main"):
        """Items waiting on an input port ([] if nothing was routed here)."""
        return list(self._inputs.get(port, []))

    def all_items(self):
        """Every input item across all ports, in port order."""
        out = []
        for port in sorted(self._inputs):
            out.extend(self._inputs[port])
        return out

    def context_for(self, current=None, index=None):
        ctx = dict(self._expr_context)
        base = self.all_items()
        if current is None and base:
            current = base[0]
        ctx["$json"] = (current or {}).get("json", {})
        ctx["$itemIndex"] = 0 if index is None else index
        return {k.replace("$", "_", 1) if k.startswith("$") else k: v for k, v in ctx.items()}

    def param(self, name, default=None, item=None, index=None):
        """Resolve one parameter (expressions evaluated against `item`, if given)."""
        raw = self.spec.parameters.get(name, default)
        return resolve(raw, self.context_for(item, index))

    def params(self, item=None, index=None):
        """Resolve every parameter at once."""
        return resolve(dict(self.spec.parameters), self.context_for(item, index))
