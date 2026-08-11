"""Engine test suite — stdlib unittest, no external dependencies.

Run from the repo root:  make test   (or: python3 -m unittest discover -s tests -t .)
"""
import tempfile
import unittest
from pathlib import Path

from engine.errors import ExpressionError, NodeError, WorkflowError
from engine.executor import Executor, NodeSpec, Workflow, load_workflow, validate_workflow
from engine.expressions import evaluate_expression, resolve
from engine.nodes import NODE_REGISTRY, NodeType, node_type
from engine.nodes.base import item


# A deliberately flaky node so retry behavior can be observed deterministically.
if "test.flaky" not in NODE_REGISTRY:
    @node_type("test.flaky")
    class FlakyNode(NodeType):
        """Fails (retryably) until `marker` file records `fail_times` attempts."""

        def run(self, ctx):
            marker = Path(ctx.param("marker"))
            attempts = int(marker.read_text()) if marker.exists() else 0
            marker.write_text(str(attempts + 1))
            if attempts < int(ctx.param("fail_times", 1)):
                raise NodeError(f"transient failure #{attempts + 1}", retryable=True)
            return [item({"attempts": attempts + 1})]

    @node_type("test.broken")
    class BrokenNode(NodeType):
        """Always fails, non-retryably."""

        def run(self, ctx):
            raise NodeError("configuration is wrong", retryable=False)


def wf(nodes, connections):
    workflow = Workflow(name="test", id="test", nodes=nodes, connections=connections)
    problems = validate_workflow(workflow)
    if problems:
        raise AssertionError(f"test workflow invalid: {problems}")
    return workflow


def trigger(payload=None):
    return NodeSpec(name="Start", type="trigger.manual", parameters={"payload": payload or {}})


class ExpressionTests(unittest.TestCase):
    def test_full_expression_preserves_type(self):
        self.assertEqual(resolve("{{ 1 + 1 }}", {}), 2)
        self.assertEqual(resolve("{{ [1, 2, 3] }}", {}), [1, 2, 3])

    def test_interpolation_stringifies(self):
        self.assertEqual(resolve("total: {{ 2 * 3 }}!", {}), "total: 6!")

    def test_json_attribute_access(self):
        ctx = {"_json": {"user": {"name": "Ada"}}}
        self.assertEqual(evaluate_expression("$json.user.name", ctx), "Ada")

    def test_node_lookup_function(self):
        ctx = {"_node": lambda name: {"status": 200} if name == "Fetch" else {}}
        self.assertEqual(evaluate_expression('$node("Fetch")["status"]', ctx), 200)

    def test_rejects_imports_and_dunders(self):
        for bad in ("__import__('os')", "().__class__", "open('/etc/passwd')",
                    "[x for x in (1,)]", "lambda: 1"):
            with self.assertRaises(ExpressionError, msg=bad):
                evaluate_expression(bad, {})

    def test_error_carries_expression(self):
        with self.assertRaises(ExpressionError):
            evaluate_expression("$json.missing.deep", {"_json": {}})

    def test_containers_resolve_recursively(self):
        out = resolve({"a": ["{{ 1 + 1 }}"], "b": "x"}, {})
        self.assertEqual(out, {"a": [2], "b": "x"})


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name) / "runs"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, workflow, **kwargs):
        return Executor(workflow, runs_dir=self.runs, quiet=True).run(**kwargs)

    def test_linear_flow_and_payload(self):
        workflow = wf(
            [trigger(), NodeSpec(name="Shape", type="transform.set",
                                 parameters={"values": {"loud": "{{ $json.word + '!' }}"}})],
            {"Start": {"main": [{"node": "Shape"}]}},
        )
        result = self._run(workflow, payload={"word": "go"})
        self.assertEqual(result.status, "success")
        out = result.node_results["Shape"]["outputs"]["main"][0]["json"]
        self.assertEqual(out["loud"], "go!")
        self.assertEqual(out["word"], "go")

    def test_if_branching_skips_untaken_branch(self):
        workflow = wf(
            [trigger({"n": 5}),
             NodeSpec(name="Gate", type="flow.if", parameters={"condition": "{{ $json.n > 3 }}"}),
             NodeSpec(name="Big", type="flow.noop"), NodeSpec(name="Small", type="flow.noop")],
            {"Start": {"main": [{"node": "Gate"}]},
             "Gate": {"true": [{"node": "Big"}], "false": [{"node": "Small"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.node_results["Big"]["status"], "success")
        self.assertEqual(result.node_results["Small"]["status"], "skipped")

    def test_switch_routes_by_case(self):
        workflow = wf(
            [trigger({"kind": "security"}),
             NodeSpec(name="Route", type="flow.switch",
                      parameters={"expression": "{{ $json.kind }}",
                                  "cases": {"security": "sec"}}),
             NodeSpec(name="Sec", type="flow.noop"), NodeSpec(name="Other", type="flow.noop")],
            {"Start": {"main": [{"node": "Route"}]},
             "Route": {"sec": [{"node": "Sec"}], "default": [{"node": "Other"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.node_results["Sec"]["status"], "success")
        self.assertEqual(result.node_results["Other"]["status"], "skipped")

    def test_retry_until_success(self):
        marker = Path(self.tmp.name) / "attempts"
        workflow = wf(
            [trigger(), NodeSpec(name="Flaky", type="test.flaky",
                                 parameters={"marker": str(marker), "fail_times": 2},
                                 retry={"max_attempts": 3, "wait_seconds": 0.01})],
            {"Start": {"main": [{"node": "Flaky"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.node_results["Flaky"]["attempts"], 3)

    def test_non_retryable_fails_fast(self):
        marker = Path(self.tmp.name) / "broken-attempts"
        workflow = wf(
            [trigger(), NodeSpec(name="Broken", type="test.broken",
                                 parameters={"marker": str(marker)},
                                 retry={"max_attempts": 5, "wait_seconds": 0.01})],
            {"Start": {"main": [{"node": "Broken"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.status, "failed")
        self.assertIn("configuration is wrong", result.error)

    def test_on_error_continue_emits_error_item(self):
        workflow = wf(
            [trigger(), NodeSpec(name="Broken", type="test.broken", on_error="continue"),
             NodeSpec(name="After", type="flow.noop")],
            {"Start": {"main": [{"node": "Broken"}]}, "Broken": {"main": [{"node": "After"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.status, "success")
        after = result.node_results["After"]["outputs"]["main"][0]["json"]
        self.assertIn("error", after)

    def test_error_output_routes_to_dead_letter_branch(self):
        workflow = wf(
            [trigger(), NodeSpec(name="Broken", type="test.broken", on_error="error-output"),
             NodeSpec(name="Happy", type="flow.noop"), NodeSpec(name="DeadLetter", type="flow.noop")],
            {"Start": {"main": [{"node": "Broken"}]},
             "Broken": {"main": [{"node": "Happy"}], "error": [{"node": "DeadLetter"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.node_results["Happy"]["status"], "skipped")
        self.assertEqual(result.node_results["DeadLetter"]["status"], "success")

    def test_resume_replays_completed_nodes(self):
        marker = Path(self.tmp.name) / "resume-attempts"
        workflow = wf(
            [trigger({"seed": 7}),
             NodeSpec(name="Flaky", type="test.flaky",
                      parameters={"marker": str(marker), "fail_times": 1})],
            {"Start": {"main": [{"node": "Flaky"}]}},
        )
        first = self._run(workflow, payload={"seed": 7})
        self.assertEqual(first.status, "failed")
        resumed = self._run(workflow, resume_run_id=first.run_id)
        self.assertEqual(resumed.status, "success")
        self.assertEqual(resumed.node_results["Start"]["status"], "cached")
        self.assertEqual(resumed.node_results["Flaky"]["status"], "success")

    def test_idempotency_key_short_circuits(self):
        workflow = wf([trigger({"x": 1})], {})
        first = self._run(workflow, idempotency_key="evt-42")
        second = self._run(workflow, idempotency_key="evt-42")
        self.assertEqual(first.status, "success")
        self.assertEqual(second.status, "cached")
        self.assertEqual(second.run_id, first.run_id)

    def test_code_node_contract(self):
        workflow = wf(
            [trigger({"n": 2}),
             NodeSpec(name="Code", type="transform.code",
                      parameters={"code": "result = [{'double': p['n'] * 2} for p in items]"})],
            {"Start": {"main": [{"node": "Code"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.node_results["Code"]["outputs"]["main"][0]["json"]["double"], 4)

    def test_file_write_read_roundtrip(self):
        target = Path(self.tmp.name) / "out" / "report.txt"
        workflow = wf(
            [trigger({"msg": "hi"}),
             NodeSpec(name="W", type="file.write",
                      parameters={"path": str(target), "content": "{{ $json.msg }} there"}),
             NodeSpec(name="R", type="file.read", parameters={"path": str(target)})],
            {"Start": {"main": [{"node": "W"}]}, "W": {"main": [{"node": "R"}]}},
        )
        result = self._run(workflow)
        self.assertEqual(result.node_results["R"]["outputs"]["main"][0]["json"]["content"], "hi there")


class ValidationTests(unittest.TestCase):
    def test_unknown_type_rejected(self):
        problems = validate_workflow(Workflow("t", "t", [NodeSpec(name="X", type="nope")], {}))
        self.assertTrue(any("unknown type" in p for p in problems))

    def test_unknown_target_rejected(self):
        problems = validate_workflow(Workflow("t", "t", [trigger()],
                                              {"Start": {"main": [{"node": "Ghost"}]}}))
        self.assertTrue(any("Ghost" in p for p in problems))

    def test_invalid_port_rejected(self):
        problems = validate_workflow(Workflow("t", "t",
                                              [trigger(), NodeSpec(name="N", type="flow.noop")],
                                              {"Start": {"sideways": [{"node": "N"}]}}))
        self.assertTrue(any("sideways" in p for p in problems))

    def test_cycle_rejected(self):
        nodes = [NodeSpec(name="A", type="flow.noop"), NodeSpec(name="B", type="flow.noop")]
        problems = validate_workflow(Workflow("t", "t", nodes,
                                              {"A": {"main": [{"node": "B"}]},
                                               "B": {"main": [{"node": "A"}]}}))
        self.assertTrue(any("cycle" in p or "start node" in p for p in problems))

    def test_repo_workflows_are_valid(self):
        root = Path(__file__).resolve().parent.parent
        paths = sorted((root / "workflows").glob("*.json"))
        self.assertTrue(paths, "no example workflows found")
        for path in paths:
            load_workflow(path)  # raises WorkflowError on any problem

    def test_load_rejects_bad_json(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            fh.write("{not json")
        with self.assertRaises(WorkflowError):
            load_workflow(fh.name)


if __name__ == "__main__":
    unittest.main()
