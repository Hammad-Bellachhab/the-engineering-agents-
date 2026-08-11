"""Workflow loading, validation, and DAG execution.

Design notes (the DDIA in the room):
  - The run journal is an append-only event log (JSONL). Node outputs are
    recorded in the log, so a crashed or failed run can be *resumed* — completed
    work is replayed from the log instead of re-executed (event sourcing).
  - Retries are per-node policies with exponential backoff + jitter, and only
    replay faults marked retryable. Anything that retries may execute side
    effects more than once; nodes touching the outside world should be
    idempotent, and runs themselves can carry an idempotency key: a key that
    already completed successfully short-circuits into a cached result instead
    of re-running (at-least-once execution, effectively-once outcomes).
  - Failure routing is explicit: a node either fails the run, continues with an
    error item, or diverts to a dedicated "error" port (dead-letter branch).
"""
import datetime
import json
import os
import random
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from engine.errors import NodeError, WorkflowError
from engine.expressions import wrap
from engine.nodes import NODE_REGISTRY, NodeContext

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUNS_DIR = ROOT / "logs" / "runs"


@dataclass
class NodeSpec:
    name: str
    type: str
    parameters: dict = field(default_factory=dict)
    retry: dict = field(default_factory=dict)      # {max_attempts, wait_seconds, backoff, retry_all}
    on_error: str = "fail"                          # fail | continue | error-output
    disabled: bool = False
    notes: str = ""


@dataclass
class Workflow:
    name: str
    id: str
    nodes: "list[NodeSpec]"
    connections: dict                               # {source: {out_port: [{"node": ..., "input": ...}]}}
    settings: dict = field(default_factory=dict)
    path: "Path | None" = None

    def spec(self, name):
        for node in self.nodes:
            if node.name == name:
                return node
        raise WorkflowError(f"no node named {name!r}")


def load_workflow(path):
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise WorkflowError(f"{path}: invalid JSON: {exc}") from exc
    nodes = [NodeSpec(
        name=n["name"], type=n.get("type", "flow.noop"),
        parameters=n.get("parameters", {}) or {},
        retry=n.get("retry", {}) or {}, on_error=n.get("on_error", "fail"),
        disabled=bool(n.get("disabled")), notes=n.get("notes", ""),
    ) for n in doc.get("nodes", [])]
    wf = Workflow(
        name=doc.get("name", path.stem), id=doc.get("id", path.stem),
        nodes=nodes, connections=doc.get("connections", {}) or {},
        settings=doc.get("settings", {}) or {}, path=path,
    )
    problems = validate_workflow(wf)
    if problems:
        raise WorkflowError(f"{path}: invalid workflow:\n  - " + "\n  - ".join(problems))
    return wf


def node_output_ports(spec):
    cls = NODE_REGISTRY[spec.type]
    ports = list(cls.ports_for(spec) if hasattr(cls, "ports_for") else cls.outputs)
    if spec.on_error == "error-output" and "error" not in ports:
        ports.append("error")
    return ports


def validate_workflow(wf):
    problems = []
    names = [n.name for n in wf.nodes]
    if not names:
        problems.append("workflow has no nodes")
    for name in {n for n in names if names.count(n) > 1}:
        problems.append(f"duplicate node name {name!r}")
    by_name = {n.name: n for n in wf.nodes}
    for spec in wf.nodes:
        if spec.type not in NODE_REGISTRY:
            problems.append(f"node {spec.name!r}: unknown type {spec.type!r} "
                            f"(known: {', '.join(sorted(NODE_REGISTRY))})")
        if spec.on_error not in ("fail", "continue", "error-output"):
            problems.append(f"node {spec.name!r}: on_error must be fail | continue | error-output")
    incoming = {n.name: 0 for n in wf.nodes}
    for source, ports in wf.connections.items():
        if source not in by_name:
            problems.append(f"connections: unknown source node {source!r}")
            continue
        if by_name[source].type in NODE_REGISTRY:
            valid_ports = node_output_ports(by_name[source])
            for port, targets in ports.items():
                if port not in valid_ports:
                    problems.append(f"connections: {source!r} has no output port {port!r} "
                                    f"(has: {', '.join(valid_ports)})")
                for target in targets:
                    tname = target.get("node")
                    if tname not in by_name:
                        problems.append(f"connections: {source!r}.{port} targets unknown node {tname!r}")
                    else:
                        incoming[tname] += 1
    for spec in wf.nodes:
        cls = NODE_REGISTRY.get(spec.type)
        if cls and cls.is_trigger and incoming.get(spec.name):
            problems.append(f"node {spec.name!r}: triggers cannot have incoming connections")
    if not problems and _topological_order(wf) is None:
        problems.append("workflow graph contains a cycle")
    if not problems and not any(incoming[n.name] == 0 for n in wf.nodes):
        problems.append("workflow has no start node (every node has incoming connections)")
    return problems


def _topological_order(wf):
    indegree = {n.name: 0 for n in wf.nodes}
    edges = {n.name: [] for n in wf.nodes}
    for source, ports in wf.connections.items():
        for targets in ports.values():
            for target in targets:
                edges[source].append(target["node"])
                indegree[target["node"]] += 1
    queue = [n.name for n in wf.nodes if indegree[n.name] == 0]
    order = []
    while queue:
        name = queue.pop(0)
        order.append(name)
        for succ in edges[name]:
            indegree[succ] -= 1
            if indegree[succ] == 0:
                queue.append(succ)
    return order if len(order) == len(wf.nodes) else None


@dataclass
class RunResult:
    run_id: str
    workflow: str
    status: str                                     # success | failed | cached
    node_results: dict = field(default_factory=dict)
    error: "str | None" = None
    journal_path: "str | None" = None

    def summary(self):
        lines = [f"run {self.run_id} [{self.workflow}] -> {self.status.upper()}"]
        for name, res in self.node_results.items():
            count = sum(len(v) for v in res.get("outputs", {}).values())
            extra = f" ({res['attempts']} attempts)" if res.get("attempts", 1) > 1 else ""
            err = f" — {res['error']}" if res.get("error") else ""
            lines.append(f"  {res['status']:>8}  {name}: {count} item(s){extra}{err}")
        if self.error:
            lines.append(f"  error: {self.error}")
        return "\n".join(lines)


class Executor:
    def __init__(self, workflow, runs_dir=None, root=None, quiet=False):
        self.wf = workflow
        self.runs_dir = Path(runs_dir) if runs_dir else DEFAULT_RUNS_DIR
        self.root = Path(root) if root else ROOT
        self.quiet = quiet

    # ------------------------------------------------------------------ public

    def run(self, payload=None, idempotency_key=None, resume_run_id=None):
        completed = {}
        if idempotency_key and not resume_run_id:
            cached = self._idempotency_lookup(idempotency_key)
            if cached:
                return RunResult(run_id=cached["run_id"], workflow=self.wf.name, status="cached",
                                 journal_path=cached.get("journal"))
        if resume_run_id:
            payload, completed = self._load_journal_state(resume_run_id)
        run_id = resume_run_id or uuid.uuid4().hex[:12]
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        journal = self.runs_dir / f"{run_id}.jsonl"
        self._event(journal, "run_started" if not resume_run_id else "run_resumed",
                    run_id=run_id, workflow=self.wf.name, payload=payload,
                    idempotency_key=idempotency_key)
        result = self._execute(run_id, journal, payload or {}, completed)
        self._event(journal, "run_finished", run_id=run_id, status=result.status, error=result.error)
        if idempotency_key and result.status == "success":
            self._idempotency_record(idempotency_key, run_id, journal)
        result.journal_path = str(journal)
        return result

    # ---------------------------------------------------------------- internal

    def _execute(self, run_id, journal, payload, completed):
        order = _topological_order(self.wf)
        results = {}                     # node -> {port: [items]}
        node_results = {}
        inputs = {n.name: {} for n in self.wf.nodes}
        incoming = {n.name: False for n in self.wf.nodes}
        for source, ports in self.wf.connections.items():
            for targets in ports.values():
                for target in targets:
                    incoming[target["node"]] = True

        wf_meta = {"name": self.wf.name, "id": self.wf.id, "payload": payload}
        base_ctx = {
            "$env": dict(os.environ),
            "$now": _now(), "$today": datetime.date.today().isoformat(),
            "$workflow": {"name": self.wf.name, "id": self.wf.id},
            "$run": {"id": run_id},
            "$node": lambda name: wrap((results.get(name, {}).get("main") or [{}])[0].get("json", {})),
            "$items": lambda name, port="main": wrap([i.get("json", {}) for i in results.get(name, {}).get(port, [])]),
        }

        for name in order:
            spec = self.wf.spec(name)
            cls = NODE_REGISTRY[spec.type]

            if name in completed:        # resume: replay from the journal
                results[name] = completed[name]
                node_results[name] = {"status": "cached", "outputs": completed[name], "attempts": 0}
                self._route(name, results[name], inputs)
                continue

            routed = sum(len(v) for v in inputs[name].values())
            if spec.disabled or (incoming[name] and routed == 0 and not cls.is_trigger):
                node_results[name] = {"status": "skipped", "outputs": {}, "attempts": 0}
                self._event(journal, "node_skipped", run_id=run_id, node=name,
                            reason="disabled" if spec.disabled else "no input items")
                continue

            ctx = NodeContext(spec, inputs[name], base_ctx, wf_meta, run_id, self.root, self._log)
            started = time.time()
            self._event(journal, "node_started", run_id=run_id, node=name, type=spec.type)
            try:
                outputs, attempts = self._run_with_retry(cls(), ctx, spec, journal, run_id)
            except NodeError as exc:
                duration = int((time.time() - started) * 1000)
                if spec.on_error == "continue":
                    outputs = {"main": [{"json": {"error": str(exc), "node": name}}]}
                    attempts = spec.retry.get("max_attempts", 1)
                    self._event(journal, "node_continued_after_error", run_id=run_id, node=name,
                                error=str(exc), duration_ms=duration)
                elif spec.on_error == "error-output":
                    outputs = {"error": [{"json": {"error": str(exc), "node": name}}]}
                    attempts = spec.retry.get("max_attempts", 1)
                    self._event(journal, "node_error_routed", run_id=run_id, node=name,
                                error=str(exc), duration_ms=duration)
                else:
                    self._event(journal, "node_failed", run_id=run_id, node=name,
                                error=str(exc), duration_ms=duration)
                    node_results[name] = {"status": "failed", "outputs": {}, "error": str(exc)}
                    return RunResult(run_id=run_id, workflow=self.wf.name, status="failed",
                                     node_results=node_results, error=f"{name}: {exc}")
            duration = int((time.time() - started) * 1000)
            results[name] = outputs
            node_results[name] = {"status": "success", "outputs": outputs, "attempts": attempts}
            self._event(journal, "node_succeeded", run_id=run_id, node=name, attempts=attempts,
                        duration_ms=duration, outputs=outputs)
            self._route(name, outputs, inputs)
            self._log(f"  ✓ {name} ({sum(len(v) for v in outputs.values())} items, {duration}ms)")

        return RunResult(run_id=run_id, workflow=self.wf.name, status="success",
                         node_results=node_results)

    def _run_with_retry(self, node, ctx, spec, journal, run_id):
        max_attempts = max(int(spec.retry.get("max_attempts", 1)), 1)
        wait = float(spec.retry.get("wait_seconds", 1.0))
        backoff = float(spec.retry.get("backoff", 2.0))
        retry_all = bool(spec.retry.get("retry_all", False))
        attempt = 0
        while True:
            attempt += 1
            try:
                outputs = node.run(ctx)
                if isinstance(outputs, list):
                    outputs = {"main": outputs}
                return outputs or {}, attempt
            except NodeError as exc:
                retryable = exc.retryable or retry_all
                if attempt >= max_attempts or not retryable:
                    raise
                delay = wait * (backoff ** (attempt - 1))
                delay *= random.uniform(0.75, 1.25)          # jitter: avoid thundering herds
                self._event(journal, "node_retrying", run_id=run_id, node=spec.name,
                            attempt=attempt, next_delay_s=round(delay, 2), error=str(exc))
                self._log(f"  ↻ {spec.name} attempt {attempt} failed ({exc}); retrying in {delay:.1f}s")
                time.sleep(delay)
            except Exception as exc:                          # bug in a node — never retried
                raise NodeError(f"unexpected {type(exc).__name__}: {exc}", retryable=False, cause=exc)

    def _route(self, source, outputs, inputs):
        for port, targets in self.wf.connections.get(source, {}).items():
            items = outputs.get(port, [])
            if not items:
                continue
            for target in targets:
                bucket = inputs[target["node"]].setdefault(target.get("input", "main"), [])
                bucket.extend(items)

    # ------------------------------------------------------------- persistence

    def _event(self, journal, event, **fields):
        record = {"ts": _now(), "event": event, **fields}
        with open(journal, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def _load_journal_state(self, run_id):
        journal = self.runs_dir / f"{run_id}.jsonl"
        if not journal.exists():
            raise WorkflowError(f"no journal for run {run_id!r} in {self.runs_dir}")
        payload, completed = {}, {}
        with open(journal, encoding="utf-8") as fh:
            for line in fh:
                record = json.loads(line)
                if record["event"] in ("run_started", "run_resumed"):
                    payload = record.get("payload") or payload
                elif record["event"] == "node_succeeded":
                    completed[record["node"]] = record.get("outputs", {})
        return payload, completed

    def _idempotency_index(self):
        return self.runs_dir / "index.json"

    def _idempotency_lookup(self, key):
        index = self._idempotency_index()
        if index.exists():
            return json.loads(index.read_text(encoding="utf-8")).get(key)
        return None

    def _idempotency_record(self, key, run_id, journal):
        index = self._idempotency_index()
        data = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}
        data[key] = {"run_id": run_id, "status": "success", "journal": str(journal),
                     "recorded_at": _now()}
        index.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def _log(self, message):
        if not self.quiet:
            print(message)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
