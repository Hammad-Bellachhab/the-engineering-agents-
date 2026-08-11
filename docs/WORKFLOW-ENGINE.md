# ⚙️ The Agency Workflow Engine

An n8n-inspired, DDIA-informed automation runtime in `engine/` — Python 3.9+ standard library only, like everything else in this repo. Workflows are JSON documents in `workflows/`, executed as DAGs with per-node retry policies, explicit error routing, and an append-only run journal that supports resume and idempotent runs.

```bash
python3 -m engine list-nodes                    # node catalog
python3 -m engine new my-flow                   # scaffold workflows/my-flow.json
python3 -m engine validate workflows/*.json     # static checks (types, ports, cycles)
python3 -m engine run workflows/my-flow.json    # execute
python3 -m engine resume <run-id> --workflow workflows/my-flow.json
make test                                       # engine test suite
```

## Workflow document

```json
{
  "name": "Human Name",
  "id": "kebab-id",
  "nodes": [
    {
      "name": "Fetch Status",
      "type": "http.request",
      "parameters": {"url": "https://api.example.com/health"},
      "retry": {"max_attempts": 3, "wait_seconds": 2, "backoff": 2.0},
      "on_error": "error-output",
      "notes": "free-text documentation"
    }
  ],
  "connections": {
    "Fetch Status": {
      "main":  [{"node": "Handle OK"}],
      "error": [{"node": "Dead Letter"}]
    }
  }
}
```

- **`nodes`** — each needs a unique `name` (referenced by connections and `$node(...)` expressions — renames are breaking changes, exactly as in n8n) and a `type` from the registry. Optional: `parameters`, `retry`, `on_error`, `disabled`, `notes`.
- **`connections`** — `{source: {output_port: [{"node": target}]}}`. Most nodes emit on `main`; `flow.if` emits on `true`/`false`; `flow.switch` on its case ports plus `default`; a node with `on_error: "error-output"` gains an `error` port.
- Items flowing between nodes are n8n-shaped: `{"json": {...}}`, and nodes operate per item.

## Expressions

Any string parameter may embed `{{ ... }}`. A parameter that is entirely one expression keeps the value's type; mixed text interpolates. Available variables:

| Variable | Meaning |
|---|---|
| `$json` | current item's payload (attribute access works: `$json.user.name`) |
| `$node("Name")` | first item another node emitted on `main` |
| `$items("Name")` | every payload a node emitted (optionally `$items("Name", "port")`) |
| `$env.VAR` | environment variables |
| `$now` / `$today` | UTC ISO timestamp / date |
| `$workflow.name`, `$workflow.id`, `$run.id` | run metadata |
| `$itemIndex` | index of the current item in per-item parameters |

Expressions are parsed with `ast` and checked against a whitelist (no imports, dunders, lambdas, or comprehensions; calls limited to `len/str/int/float/bool/round/abs/min/max/sum/sorted/enumerate/range/zip` and the `$node`/`$items` helpers). This guards against foot-guns, not hostile input — workflow files are trusted repo artifacts, the same trust model as n8n's Code node.

## Node catalog

| Type | Ports | Purpose |
|---|---|---|
| `trigger.manual` | main | Start node; emits `payload` parameter merged with `--payload` |
| `trigger.webhook` | main | Simulated webhook delivery (`--payload` = request body); `dedupe_key` expression surfaces the sender's event ID |
| `trigger.schedule` | main | Cron stand-in; wire real scheduling via cron/CI to `python3 -m engine run` |
| `transform.set` | main | Assign fields per item (`values`, `keep_only`) |
| `transform.code` | main | Python snippet over all items; sees `items`, must assign `result` |
| `flow.if` | true, false | Route each item by a boolean `condition` |
| `flow.switch` | cases + default | Route by matching `expression` against `cases` |
| `flow.merge` | main | Concatenate incoming branches (n8n Merge, append mode) |
| `flow.wait` | main | Sleep (`seconds`, capped at 300) |
| `flow.noop` | main | Pass-through junction / named checkpoint |
| `http.request` | main | urllib call; 5xx/429/network faults retryable, 4xx fail fast |
| `execute.command` | main | Shell command; emits `{stdout, stderr, exit_code}` |
| `file.write` / `file.read` | main | File I/O relative to repo root (`parse_json` on read) |
| `agency.dispatch` | main | Hand a task to a roster agent: `brief` mode writes `logs/dispatch/*.md`; `cli` mode runs `claude -p` |

Custom nodes: subclass `NodeType`, decorate with `@node_type("my.type", outputs=(...))`, and import the module before running (see `tests/test_engine.py` for a minimal example). Raise `NodeError(msg, retryable=True)` for transient faults only.

## Reliability model (the DDIA part)

- **Retries** — per-node `retry: {max_attempts, wait_seconds, backoff, retry_all}` with exponential backoff and ±25% jitter. Only errors marked retryable are replayed (HTTP 5xx/429, timeouts, network faults); configuration errors fail fast. Anything retried may execute side effects more than once — make side-effecting nodes idempotent.
- **Error routing** — `on_error` per node: `fail` (default, aborts the run), `continue` (emits `{"error": ...}` on `main`), or `error-output` (diverts to an `error` port — your dead-letter branch; wire it to `file.write` or `agency.dispatch`).
- **Run journal** — every run appends events (`run_started`, `node_started`, `node_retrying`, `node_succeeded` with full outputs, `node_failed`, `node_skipped`, `run_finished`) to `logs/runs/<run-id>.jsonl`. The journal is the source of truth; run summaries are derived from it (event sourcing).
- **Resume** — `engine resume <run-id>` replays completed node outputs from the journal and executes only what remains, so completed side effects are not repeated after a mid-run failure.
- **Idempotent runs** — `--idempotency-key <key>`: a key that already completed successfully short-circuits to a `CACHED` result (`logs/runs/index.json` is the dedupe table). Use the sender's event ID for webhook-style payloads to make at-least-once delivery converge to effectively-once processing.
- **Skips** — a node whose inputs received zero items (untaken branch) is skipped, and skips cascade; `flow.merge` runs when any branch delivered items.

## Example workflows

| File | Demonstrates |
|---|---|
| `workflows/hello-agency.json` | Branch/merge, expressions, file output |
| `workflows/roster-health-check.json` | Shell steps with retry, error-output dead letter escalating to `agency.dispatch` |
| `workflows/inbound-task-router.json` | Webhook payloads, switch routing to agent dispatch, idempotency keys |

## Design decisions

- **No daemon.** Triggers are simulated; recurring execution belongs to cron/launchd/CI invoking the CLI. A scheduler is state the OS already manages better.
- **Journal includes outputs.** Storing node outputs in the journal makes resume trivial and runs auditable; the trade-off (journal size) is acceptable at repo-automation scale.
- **Retryable is explicit.** Nodes classify their own failures; the executor never guesses (mirrors n8n's `NodeApiError` vs `NodeOperationError` split).
- **Stdlib only.** Same constraint as the rest of the repo: clone and run, no installs.
