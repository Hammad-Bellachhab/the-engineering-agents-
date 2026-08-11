# n8n platform architecture

Synthesized from the n8n monorepo (github.com/n8n-io/n8n). Use this to reason about *why* an automation behaves the way it does and how to deploy it at scale.

## Monorepo map (where behavior lives)

| Package | Responsibility |
|---|---|
| `packages/workflow` | Shared kernel: `INodeType`, `INodeExecutionData`, `IExecuteFunctions`, the expression engine, the workflow graph model. Used by both server and editor — anything here defines the platform's data contract. |
| `packages/core` | Execution engine (`WorkflowExecute`), node/credential loading, binary-data management, webhook helpers. |
| `packages/cli` | The `n8n` server process: REST API, webhook endpoints, auth, scaling modes (main/webhook/worker commands), queue integration, DB persistence. |
| `packages/nodes-base` | All built-in nodes and credentials (~400+). The reference library for node-authoring patterns. |
| `packages/editor-ui` | Vue 3 canvas editor. Reads the same node descriptions that drive execution — a node's `properties` array *is* its UI. |
| `packages/@n8n/nodes-langchain` | AI/LangChain nodes (agents, chains, vector stores). |

Community nodes are standalone npm packages: `package.json` declares `"n8n": {"nodes": [...], "credentials": [...]}"` pointing at compiled `dist/` files; n8n loads them at startup.

## The data contract

- Node-to-node data is always `INodeExecutionData[]`: items of `{ json: object, binary?: {key: IBinaryData}, pairedItem?: {item: number} }`.
- **Items drive iteration**: a node with 3 input items usually produces ≥3 output items, parameters resolving per item (`getNodeParameter(name, itemIndex)`).
- **pairedItem is lineage**: it maps each output item back to the input item that produced it. Expressions like `$json` on non-adjacent nodes resolve *through* this lineage. Code nodes that rebuild items must carry it forward or downstream expressions break.
- **Binary data is referenced, not embedded**: filesystem or S3 storage in production (`N8N_DEFAULT_BINARY_DATA_MODE=filesystem|s3`), items hold references. Base64-ing files into `json` is the canonical n8n OOM cause.

## Execution pipeline

1. A trigger fires (webhook hit, cron, manual run, poll detecting change).
2. `WorkflowExecute` seeds the run stack with the start node; a node executes when its required inputs have data; outputs are appended to `runData` keyed by node name.
3. `runData` is persisted with the execution (Postgres in production, SQLite by default) — it powers the editor's inspection UI and partial re-execution from a previous node (plus "pinned" data during development).
4. Sub-workflows (Execute Workflow node) get their own execution records; errors propagate to the parent unless handled.

## Scaling: queue mode

Single-instance n8n does everything in one process — triggers, webhooks, UI, execution. Queue mode splits it:

```
                       ┌────────────► Postgres (workflows, credentials, executions)
  main instance ───────┤
  (UI/API/triggers)    └────────────► Redis (Bull/BullMQ queue)
                                        ▲            ▲
  webhook processors ── enqueue ────────┘            │ dequeue
  (stateless HTTP)                                   │
                                              workers (N, stateless)
                                                     │
                       shared binary store (S3/filesystem) ◄──┘
```

- Webhook processors accept HTTP, enqueue an execution job, respond. Workers consume jobs; a crashed worker's job is re-delivered (**at-least-once → executions must be idempotent**).
- Scale = add workers; concurrency per worker via `--concurrency`. Postgres and Redis become the shared state; encryption key must be identical across all processes.
- Timers/polling triggers run only on the main instance; webhooks scale horizontally.

## Error semantics

- `NodeApiError` (remote service failed; carries HTTP context, candidate for retry) vs `NodeOperationError` (node misconfigured; retrying is pointless).
- Per node: **Retry on Fail** (max tries, wait between) for transient faults; **On Error: continue / continue-with-error-output** turns failures into routable data instead of run-aborts.
- Per workflow: an **Error Workflow** receives `{execution: {id, url, error, lastNodeExecuted}, workflow: {...}}` on failure — the alerting/dead-letter hook.
- Executions have modes (manual/trigger/webhook/retry) and can themselves be retried from the executions list — another reason side effects need idempotency keys.

## Webhooks

- Test URLs (`/webhook-test/...`) are live only while listening in the editor; production URLs (`/webhook/...`) require the workflow to be *active*.
- `responseMode`: `onReceived` (ack immediately — default choice for reliability) vs `lastNode` (caller waits for the whole run — couples sender timeout to your p99).
- Senders retry on timeout ⇒ duplicates are guaranteed eventually. Dedupe on an event ID near the trigger.

## Expressions

Evaluated per item in a sandbox. Core vocabulary: `$json`, `$binary`, `$node["Name"].json` / `$("Name")`, `$items("Name")`, `$input.all()/.first()/.item`, `$env`, `$vars`, `$now`/`$today` (Luxon DateTime), `$workflow`, `$execution`, `$runIndex`, `$itemIndex`, `$jmespath(obj, path)`. Node renames silently break `$node[...]` references — treat names as API.
