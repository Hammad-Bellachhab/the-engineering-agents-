---
name: workflow
description: Create, validate, run, resume, and debug automations on the repo's built-in workflow engine (engine/, n8n-inspired). Use when the user wants to automate a repo task, build/edit a workflow JSON, run or schedule a workflow, inspect a run journal, or invokes /workflow.
---

# Operate the Agency workflow engine

The engine lives in `engine/` (stdlib-only). Workflows are JSON files in `workflows/`. Full reference: `docs/WORKFLOW-ENGINE.md`. Run journals land in `logs/runs/<run_id>.jsonl`; agent dispatch briefs in `logs/dispatch/`.

## Commands

```bash
python3 -m engine list-nodes                  # what node types exist
python3 -m engine new <kebab-name>            # scaffold workflows/<name>.json
python3 -m engine validate workflows/*.json   # graph + port + type checks
python3 -m engine run workflows/<name>.json \
    [--payload '{"k":"v"}' | --payload @file.json] \
    [--idempotency-key KEY] [--quiet]
python3 -m engine resume <run-id> --workflow workflows/<name>.json
```

## Building a workflow for the user

1. Sketch the graph first: trigger → transforms → branches → side effects. One trigger node (`trigger.manual`, `trigger.webhook`, or `trigger.schedule`).
2. Write the JSON: `nodes` (name, type, parameters, optional `retry` / `on_error` / `notes`) and `connections` (`{"Source": {"port": [{"node": "Target"}]}}`; ports are `main` unless the node branches — `flow.if` has `true`/`false`, `flow.switch` has its `cases` values plus `default`, and any node with `on_error: "error-output"` gains an `error` port).
3. Expressions use n8n syntax inside `{{ }}`: `$json`, `$node("Name")`, `$items("Name")`, `$env.VAR`, `$now`, `$today`, `$run.id`, `$workflow.name`, `$itemIndex`.
4. Apply the reliability defaults: retries (`{"max_attempts": 3, "wait_seconds": 2}`) only on nodes with transient failure modes (`http.request`, `execute.command` timeouts, `agency.dispatch` cli mode); an `error` branch (dead letter) on anything critical; an `--idempotency-key` for event-driven runs.
5. Always `validate` before `run`, run it, and show the user the run summary. If a run fails, read its journal (`logs/runs/<id>.jsonl`) to find the failing node and event, fix, then `resume` rather than rerun when earlier nodes had side effects.
6. To hand work to a roster agent from a workflow, use the `agency.dispatch` node (mode `brief` writes a brief under `logs/dispatch/`; mode `cli` calls `claude -p` — only if the user asked for autonomous dispatch).

For recurring execution, wire the OS scheduler or CI to `python3 -m engine run ...` — the engine deliberately has no daemon.
