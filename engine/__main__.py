"""CLI for the Agency workflow engine.

  python3 -m engine run workflows/roster-health-check.json
  python3 -m engine run wf.json --payload '{"email": "a@b.c"}' --idempotency-key evt-123
  python3 -m engine resume <run-id> --workflow wf.json
  python3 -m engine validate workflows/*.json
  python3 -m engine list-nodes
  python3 -m engine new my-workflow
"""
import argparse
import json
import sys
from pathlib import Path

from engine.errors import WorkflowError
from engine.executor import Executor, load_workflow
from engine.nodes import NODE_REGISTRY

SCAFFOLD = {
    "name": "New Workflow",
    "id": "new-workflow",
    "nodes": [
        {"name": "Start", "type": "trigger.manual", "parameters": {"payload": {"hello": "agency"}}},
        {"name": "Shape", "type": "transform.set",
         "parameters": {"values": {"greeting": "{{ 'hello ' + $json.hello }}", "at": "{{ $now }}"}}},
    ],
    "connections": {"Start": {"main": [{"node": "Shape"}]}},
}


def _payload_arg(raw):
    if raw is None:
        return None
    if raw.startswith("@"):
        return json.loads(Path(raw[1:]).read_text(encoding="utf-8"))
    return json.loads(raw)


def cmd_run(args):
    wf = load_workflow(args.workflow)
    executor = Executor(wf, runs_dir=args.runs_dir, quiet=args.quiet)
    result = executor.run(payload=_payload_arg(args.payload), idempotency_key=args.idempotency_key)
    print(result.summary())
    if result.journal_path:
        print(f"  journal: {result.journal_path}")
    return 0 if result.status in ("success", "cached") else 1


def cmd_resume(args):
    wf = load_workflow(args.workflow)
    executor = Executor(wf, runs_dir=args.runs_dir, quiet=args.quiet)
    result = executor.run(resume_run_id=args.run_id)
    print(result.summary())
    return 0 if result.status == "success" else 1


def cmd_validate(args):
    failed = 0
    for path in args.workflows:
        try:
            wf = load_workflow(path)
            print(f"OK    {path}  ({len(wf.nodes)} nodes)")
        except WorkflowError as exc:
            failed += 1
            print(f"FAIL  {exc}")
    return 1 if failed else 0


def cmd_list_nodes(_args):
    width = max(len(name) for name in NODE_REGISTRY)
    for name in sorted(NODE_REGISTRY):
        cls = NODE_REGISTRY[name]
        doc = (cls.__doc__ or "").strip().splitlines()[0]
        kind = "trigger" if cls.is_trigger else f"ports: {', '.join(cls.outputs)}"
        print(f"{name:<{width}}  [{kind}]  {doc}")
    return 0


def cmd_new(args):
    path = Path("workflows") / f"{args.name}.json"
    if path.exists():
        print(f"refusing to overwrite existing {path}", file=sys.stderr)
        return 1
    doc = dict(SCAFFOLD)
    doc["name"] = args.name.replace("-", " ").title()
    doc["id"] = args.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"scaffolded {path} — validate with: python3 -m engine validate {path}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="engine", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="execute a workflow")
    p_run.add_argument("workflow")
    p_run.add_argument("--payload", help="JSON object, or @path/to/file.json")
    p_run.add_argument("--idempotency-key", help="skip execution if this key already succeeded")
    p_run.add_argument("--runs-dir", default=None, help="journal directory (default logs/runs)")
    p_run.add_argument("--quiet", action="store_true")
    p_run.set_defaults(fn=cmd_run)

    p_res = sub.add_parser("resume", help="resume a failed/interrupted run from its journal")
    p_res.add_argument("run_id")
    p_res.add_argument("--workflow", required=True)
    p_res.add_argument("--runs-dir", default=None)
    p_res.add_argument("--quiet", action="store_true")
    p_res.set_defaults(fn=cmd_resume)

    p_val = sub.add_parser("validate", help="validate workflow file(s)")
    p_val.add_argument("workflows", nargs="+")
    p_val.set_defaults(fn=cmd_validate)

    p_list = sub.add_parser("list-nodes", help="list registered node types")
    p_list.set_defaults(fn=cmd_list_nodes)

    p_new = sub.add_parser("new", help="scaffold a new workflow in workflows/")
    p_new.add_argument("name", help="kebab-case workflow id")
    p_new.set_defaults(fn=cmd_new)

    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except WorkflowError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
