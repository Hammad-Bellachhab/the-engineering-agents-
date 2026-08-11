---
name: n8n-automation
description: Design n8n automations, build custom n8n nodes, and architect data-intensive workflow systems using DDIA principles. Use when the user mentions n8n, workflow automation platforms, custom node development, webhook pipeline design, or wants an automation reviewed for reliability/scale, or invokes /n8n.
---

# n8n automation & data-intensive workflow design

This skill pairs with the `n8n-automation-architect` roster agent (dispatch it for large builds). Load the reference that matches the task — don't read all four for a small question:

| Task | Read |
|---|---|
| How n8n works internally, deployment/scaling topology, queue mode | `references/n8n-architecture.md` |
| Writing a custom n8n node or credential (TypeScript) | `references/custom-nodes.md` |
| Designing or reviewing an automation for reliability & scale | `references/ddia-checklist.md` |
| Choosing a proven shape for a pipeline (webhook intake, saga, fan-out…) | `references/workflow-patterns.md` |

## Workflow-building ground rules

1. **Deliver importable JSON.** An n8n workflow answer is a JSON document the user can paste into the editor (nodes + connections), not prose. Name nodes descriptively — node names are referenced by `$node["Name"]` expressions, so renames are breaking changes.
2. **Design the failure path first.** Every external call gets: retry-on-fail with backoff for transient faults, an error branch or Error Workflow for permanent ones, and an idempotency story (dedupe key) because webhooks and queues deliver at-least-once.
3. **Respect the item model.** Data between nodes is an array of items (`{json, binary, pairedItem}`); nodes act per item. Keep large payloads in `binary`, preserve `pairedItem` in Code nodes, and state expected item counts at each hop.
4. **Acknowledge fast, work async.** Webhook responses return immediately (`onReceived`); heavy work happens downstream, in queue mode if volume is real.
5. **State the load parameters** (events/sec, payload size, fan-out, p99 target) before recommending architecture. Single instance vs queue mode (Redis + workers + Postgres + S3 binary store) is a numbers decision, not a taste decision.

## When the automation should live in this repo instead

If the user wants to automate *this repo's* operations (roster checks, dispatch routing, report generation), build it on the built-in engine via the `/workflow` skill — same concepts, zero infrastructure. Reserve real n8n for automations needing its integration catalog, UI, or hosted triggers.
