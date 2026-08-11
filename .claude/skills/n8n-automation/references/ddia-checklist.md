# DDIA design-review checklist

Distilled from *Designing Data-Intensive Applications* (Kleppmann) into review questions for automations and data systems. Run a design past every section; write down the answers — "we didn't decide" is a finding.

## 1. Load & performance (know your numbers)

- [ ] Stated load parameters: events/sec (mean *and* peak), payload size, fan-out per event, retention.
- [ ] Latency targets given as percentiles (p50/p95/p99), never averages — tail latency amplifies through fan-out: one slow dependency in 100 parallel calls dominates the user-visible p99.
- [ ] Which resource saturates first as load doubles (CPU, DB connections, queue depth, third-party rate limit)? What's the plan at 10×?

## 2. Reliability (assume faults, engineer tolerance)

- [ ] Every network call has a timeout, bounded retries with exponential backoff **and jitter**, and a circuit-breaking/fallback story.
- [ ] Retries are only aimed at transient faults; permanent faults (4xx, validation) fail fast to a dead-letter path.
- [ ] **Idempotency**: every side-effecting operation can run twice safely (natural key, dedupe table, conditional write, or idempotency-key header). If not — that operation × at-least-once delivery = data corruption.
- [ ] Correlated failure considered: what does a bad deploy, expired credential, or dependency outage do to *all* instances at once?
- [ ] Partial failure mid-pipeline: can the run resume, or does it re-execute completed side effects?

## 3. Delivery semantics

- [ ] Named honestly: at-most-once, at-least-once, or effectively-once (at-least-once + idempotent consumer). Exactly-once *delivery* across process boundaries does not exist.
- [ ] Acknowledgment ordering: work is durably recorded **before** ack (transactional outbox if a DB write and a message publish must both happen).
- [ ] Duplicate detection near the entry point (webhook event ID, message key), not deep in the pipeline.

## 4. Data model & storage

- [ ] Source of truth identified. Derived data (caches, search indexes, aggregates) is rebuildable from it.
- [ ] Append-only log vs mutable state chosen deliberately; event sourcing considered where audit/replay matters.
- [ ] Storage engine matches access pattern: OLTP row store for point reads/writes, columnar for analytics scans, LSM for write-heavy ingest, B-tree for read-heavy lookups.
- [ ] Schema evolution plan (backward/forward compatible encodings — Avro/Protobuf-style thinking even for JSON: additive fields, no meaning changes).

## 5. Replication & partitioning

- [ ] Replication topology named (single-leader default). Read-replica lag acknowledged: do reads need read-your-writes or monotonic guarantees? How?
- [ ] Conflict story for multi-leader/offline writers: LWW loses data silently — is that acceptable, or do you need merge logic/CRDTs?
- [ ] Partition key spreads load evenly; hot-key mitigation named. Secondary-index queries account for scatter/gather.
- [ ] Rebalancing doesn't require moving all data (consistent hashing / fixed partitions).

## 6. Transactions & invariants

- [ ] Isolation level named and matched to invariants. Snapshot isolation still permits **write skew** — check any "read set, then write based on it" invariant (unique usernames, on-call minimums, balance floors).
- [ ] Cross-service consistency: sagas with compensating actions preferred over 2PC; the compensation for every step is written down.
- [ ] Anything needing linearizability (uniqueness, leadership, fencing) delegated to a consensus system (Postgres, etcd/ZooKeeper) — not to wall-clock leases. Fencing tokens on any distributed lock.

## 7. Stream processing

- [ ] Event time vs processing time distinguished; window type (tumbling/hopping/session) and late-event policy (watermark, allowed lateness, correction handling) chosen.
- [ ] **Backpressure**: queues are bounded; overload sheds, degrades, or slows producers explicitly. An unbounded queue is an outage with extra steps.
- [ ] Reprocessing: can you replay the log through fixed code to rebuild derived state? What's the lag budget while catching up?
- [ ] Consumer failure = redelivery: see §3 idempotency.

## 8. Maintainability

- [ ] Operability: metrics for queue depth, error rate, retry rate, p99, and end-to-end lag exist *before* launch; runbook for the top three failure modes.
- [ ] Simplicity: every moving part (broker, cache, second datastore) justified by a stated requirement. Boring single-leader + idempotent consumers is the default; exotic machinery needs a named forcing requirement.
- [ ] Evolvability: the next engineer can add a consumer/step without touching producers.
