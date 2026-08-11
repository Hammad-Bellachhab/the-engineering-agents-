# Proven automation patterns

Reusable shapes for n8n (and this repo's `engine/` — same concepts, node names differ). Each pattern names the problem, the wiring, and the failure story.

## 1. Reliable webhook intake (the default front door)

**Problem:** senders time out and redeliver; you must never lose or double-process an event.

```
Webhook (respond: onReceived) → Dedupe (event_id seen?) ─dup→ end
                                        │new
                                        ▼
                              persist/enqueue → [heavy work downstream]
```

- Ack immediately; do nothing slow before the response.
- Dedupe on the sender's event ID right after the trigger (n8n: Remove Duplicates across executions, or a datastore lookup; engine: `--idempotency-key`).
- Everything after the dedupe must still be idempotent (redelivery can race the dedupe write).

## 2. Retry ladder + dead letter

**Problem:** transient faults deserve retries; permanent faults deserve a paper trail, not infinite retry.

- Node level: retry-on-fail (3 tries, exponential wait) for 5xx/timeout-class errors only.
- Branch level: `on error: continue (error output)` → error branch appends the failed item + context to a dead-letter store and alerts (n8n: Error Workflow; engine: `on_error: "error-output"` → `file.write`/`agency.dispatch`).
- Replay: dead letters carry everything needed to re-inject after the fix (payload, node, error, timestamp).

## 3. Saga (multi-step side effects without distributed transactions)

**Problem:** create-customer → charge-card → provision-account must not half-complete silently.

- Each step is a local, idempotent action; each has a written compensating action (refund, deprovision).
- On step N failure, run compensations N-1…1 in reverse on the error path, then dead-letter.
- Record saga state after every step so a crashed run resumes/compensates instead of restarting step 1 (engine: journal + `resume`).

## 4. Poll → diff → act (when there's no webhook)

- Schedule trigger → fetch since `cursor` → advance cursor **only after** downstream success.
- Cursor persistence: n8n `getWorkflowStaticData`; engine: `file.read`/`file.write` of a cursor file.
- Overlap polls slightly and rely on idempotency instead of trusting a perfect cursor (clock skew, late-arriving records).

## 5. Fan-out / fan-in

- Split into items → per-item branch work → merge to aggregate.
- Bound the fan-out (batching: n8n Split In Batches / Loop Over Items) — 10k parallel HTTP calls is a self-inflicted DoS and a rate-limit ban.
- Fan-in must tolerate partial failure: merge what succeeded, dead-letter what didn't, and label the aggregate as partial.

## 6. Queue-buffered pipeline (backpressure by construction)

**Problem:** bursty producer, slow consumer.

- Producer workflow only validates + enqueues (cheap, high throughput). Consumer workflow(s) drain at their own pace (n8n queue mode workers; or engine runs driven by cron).
- Queue is bounded with an overflow policy (shed lowest-value work, or alert-and-slow the producer). Monitor **queue depth and age**, not just consumer errors.

## 7. Human / agent in the loop

- Automation prepares everything, then hands off an actionable brief instead of acting on low-confidence or high-blast-radius decisions (engine: `agency.dispatch` mode `brief`; n8n: Slack/email approval with wait-for-webhook resume).
- The handoff artifact carries full context: inputs, what the automation already did, the decision needed, and the exact command to continue.

## 8. Derived-state rebuild (event-sourced reporting)

- Treat run journals / execution logs as the source of truth; reports and dashboards are derived and rebuildable by replay.
- Never mutate the log; corrections are new compensating events.
- This is what makes "the report looks wrong" a non-incident: re-derive, diff, and you know whether data or derivation drifted.

## Choosing between n8n and the built-in engine

| Need | Use |
|---|---|
| 400+ SaaS integrations, visual editing, hosted webhooks, team UI | n8n |
| Automating this repo's own operations, zero infrastructure, versioned-in-git workflows | `engine/` (`/workflow` skill) |
| Massive scale, complex event-time analytics | neither — dedicated stream processor (Kafka + Flink-class), designed with the DDIA checklist |
