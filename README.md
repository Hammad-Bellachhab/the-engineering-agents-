# 🎨 The engineering agents
Made by hammad ;)


**272 specialist AI agents across 17 divisions, packaged as a Claude Code agent/skill/plugin system** — with a data-driven generator, deep-specialist knowledge overlays, dispatch and automation skills, an n8n-inspired workflow engine, hook-based telemetry, and a standalone management dashboard for logs, progress, file state, and API cost monitoring. Installable directly, or as a Claude Code plugin.

> The full agent catalog (every agent, its `name` slug, specialty, and when to use it) is auto-generated in **[docs/AGENTS.md](docs/AGENTS.md)**. The workflow engine reference lives in **[docs/WORKFLOW-ENGINE.md](docs/WORKFLOW-ENGINE.md)**.

---

## Table of contents

1. [Architecture overview](#architecture-overview)
2. [Repository structure](#repository-structure)
3. [Requirements & installation](#requirements--installation)
4. [Quick start](#quick-start)
5. [The roster: divisions at a glance](#the-roster-divisions-at-a-glance)
6. [Invoking agents](#invoking-agents)
7. [Deep specialists: knowledge overlays](#deep-specialists-knowledge-overlays)
8. [Skills](#skills)
9. [The workflow engine](#the-workflow-engine)
10. [Install as a Claude Code plugin](#install-as-a-claude-code-plugin)
11. [Scripts reference](#scripts-reference)
12. [Management dashboard](#management-dashboard)
13. [Telemetry & hooks](#telemetry--hooks)
14. [Extending the system](#extending-the-system)
15. [Troubleshooting](#troubleshooting)
16. [Design decisions](#design-decisions)

---

## Architecture overview

The system is **data-driven**: the single source of truth is `roster/*.json` (one file per division; one `[emoji, name, specialty, when-to-use]` row per agent), plus optional `roster/overlays/<slug>.md` knowledge files for deep specialists. Everything else is generated or derived from it.

```
roster/*.json ─┬─(scripts/generate_agents.py)──►  .claude/agents/<division>/<slug>.md   (272 agent definitions)
roster/        │                            ├──►  docs/AGENTS.md                        (human catalog)
  overlays/*.md┘                            ├──►  roster/manifest.json                  (machine index)
      │                                     └──►  .claude-plugin/plugin.json            (plugin agent list)
      ▼
.claude/skills/roster           /roster   — picks & dispatches the right team from the manifest
.claude/skills/add-agent        /add-agent — appends to roster JSON and regenerates
.claude/skills/workflow         /workflow — build & run automations on the built-in engine
.claude/skills/n8n-automation   /n8n      — n8n + data-intensive (DDIA) design expertise

engine/ + workflows/*.json  ──(python3 -m engine run)──►  logs/runs/*.jsonl   (event-sourced run journals)
                                                     └──►  logs/dispatch/*.md (agent dispatch briefs)

.claude/settings.json  ──(hooks)──►  scripts/log_event.py  ──►  logs/events.jsonl
                                                                     │
~/.claude/projects/<slug>/*.jsonl  (Claude Code transcripts)         │
                       │                                             ▼
                       └────────────►  dashboard/server.py  ◄────────┘
                                              │
                                              ▼
                                 http://127.0.0.1:4321  (management UI)
```

Three properties fall out of this design:

- **Zero drift** — agent definitions, the catalog doc, and the dashboard all read from the same roster data; `scripts/validate_roster.py` fails if anything is out of sync.
- **Zero dependencies** — every script and the dashboard run on the Python 3 standard library alone. No `pip install`, no Node.
- **Cheap evolution** — adding/retiring an agent is a one-line JSON change plus a regenerate.

## Repository structure

```
agents/
├── README.md                  ← you are here
├── Makefile                   ← make generate | validate | test | workflows | dashboard | clean…
├── .gitignore                 ← ignores logs/ and Python cruft
├── roster/                    ← SOURCE OF TRUTH
│   ├── engineering.json       ← 59 agents   ┐
│   ├── design.json            ← 10 agents   │  one JSON per division;
│   ├── paid-media.json        ← 7 agents    │  each row is
│   ├── sales.json             ← 10 agents   │  [emoji, name, specialty, when-to-use]
│   ├── marketing.json         ← 36 agents   │
│   ├── product.json           ← 5           │
│   ├── project-management.json← 8           │
│   ├── testing.json           ← 9           │
│   ├── security.json          ← 12          │
│   ├── support.json           ← 6           │
│   ├── spatial-computing.json ← 6           │
│   ├── specialized.json       ← 56          │
│   ├── finance.json           ← 5           │
│   ├── game-development.json  ← 21          │
│   ├── academic.json          ← 6           │
│   ├── gis.json               ← 13          │
│   ├── healthcare.json        ← 3           ┘
│   ├── overlays/              ← SOURCE: deep-specialist knowledge appended at generation
│   │   └── n8n-automation-architect.md
│   └── manifest.json          ← GENERATED machine index (slug → file, division metadata)
├── engine/                    ← n8n-inspired workflow engine (stdlib-only)
│   ├── __main__.py            ← CLI: run | resume | validate | list-nodes | new
│   ├── executor.py            ← DAG execution, retries, journals, resume, idempotency
│   ├── expressions.py         ← {{ $json... }} evaluation (AST-whitelisted)
│   └── nodes/                 ← node registry + built-in node catalog
├── workflows/                 ← workflow documents (JSON; versioned automations)
├── tests/                     ← engine test suite (stdlib unittest)
├── scripts/
│   ├── generate_agents.py     ← roster → agent .md files + catalog + manifest + plugin list
│   ├── validate_roster.py     ← integrity checks (data, files, frontmatter, overlays, plugin, sync)
│   └── log_event.py           ← hook target; appends telemetry to logs/events.jsonl
├── .claude-plugin/
│   ├── plugin.json            ← Claude Code plugin manifest (agent list GENERATED)
│   └── marketplace.json       ← lets others /plugin marketplace add this repo
├── .claude/
│   ├── settings.json          ← project hooks wiring (telemetry)
│   ├── agents/<division>/*.md ← GENERATED — 272 Claude Code subagent definitions
│   └── skills/
│       ├── roster/SKILL.md    ← /roster dispatch skill
│       ├── add-agent/SKILL.md ← /add-agent roster-extension skill
│       ├── workflow/SKILL.md  ← /workflow — operate the built-in engine
│       ├── n8n-automation/    ← /n8n — n8n + DDIA expertise (4 reference docs)
│       └── prd-blueprint/     ← /prd-blueprint spec-first planner (see Skills section)
├── dashboard/
│   ├── server.py              ← stdlib HTTP server + JSON API
│   └── static/index.html      ← self-contained UI (no CDN, no build step)
├── docs/
│   ├── AGENTS.md              ← GENERATED full catalog (all 272 agents)
│   └── WORKFLOW-ENGINE.md     ← engine reference (nodes, expressions, reliability model)
└── logs/                      ← RUNTIME, git-ignored
    ├── events.jsonl           ← hook telemetry
    ├── runs/*.jsonl           ← workflow run journals (event-sourced)
    └── dispatch/*.md          ← agent dispatch briefs written by workflows
```

Files marked GENERATED are never edited by hand — edit `roster/*.json` and run `make generate`.

## Requirements & installation

- **Python 3.9+** (tested on 3.13) — nothing else. No pip packages, no Node.
- **Claude Code** CLI or desktop app (for actually running the agents).
- macOS/Linux (Windows works for scripts/dashboard; hook commands assume a POSIX shell).

Install:

```bash
git clone <your-remote> agents        # or just use this directory as-is
cd agents
python3 scripts/generate_agents.py    # materialize all 272 agent definitions
python3 scripts/validate_roster.py    # should end with: validation OK: 272 agents across 17 divisions
```

(Or skip the clone entirely and [install it as a plugin](#install-as-a-claude-code-plugin).) That's the entire setup. Open the directory with `claude` and the agents, skills, and hooks are live (Claude Code loads `.claude/agents/`, `.claude/skills/`, and `.claude/settings.json` from the project root at session start — the hooks may require you to accept the project settings on first launch).

## Quick start

```bash
# 1. Generate + validate + test (idempotent, safe to re-run any time)
make generate && make validate && make test

# 2. Start the management dashboard (separate terminal, keep it running)
make dashboard          # → http://127.0.0.1:4321

# 3. Try the workflow engine
python3 -m engine run workflows/roster-health-check.json

# 4. Start Claude Code in this directory and put the roster to work
claude
> /roster build a landing page with a waitlist form and deploy preview
> Use the code-reviewer agent to review my last commit
> Use the n8n-automation-architect agent to design an order-intake webhook pipeline
> /workflow automate a nightly report of open dispatch briefs
```

## The roster: divisions at a glance

| Division | Agents | Focus |
|---|---:|---|
| 💻 Engineering | 59 | Frontend/backend/mobile, DevOps, data, payments, i18n, embedded, Rust, LLM post-training, n8n automation… |
| 🎨 Design | 10 | UI/UX, brand, research, delight, AI imagery, finish-gate review |
| 💰 Paid Media | 7 | PPC, audits, tracking, creative, programmatic, paid social |
| 💼 Sales | 10 | Outbound, discovery, deal strategy, proposals, pipeline, coaching |
| 📢 Marketing | 36 | Growth, SEO/AEO, every major Western + Chinese platform, podcasts, PR |
| 📊 Product | 5 | Prioritization, research, feedback synthesis, behavioral design, PM |
| 🎬 Project Management | 8 | Orchestration, coordination, experiments, scoping, Jira, meeting notes, spec-first planning |
| 🧪 Testing | 9 | Evidence-based QA, benchmarks, API testing, accessibility, E2E automation |
| 🔒 Security | 12 | Architecture, AppSec, pentest, cloud, DFIR, threat intel, compliance |
| 🛟 Support | 6 | Support ops, analytics, finance tracking, infra, legal, exec summaries |
| 🥽 Spatial Computing | 6 | XR/visionOS/Metal, WebXR, cockpit interfaces, terminal integration |
| 🎯 Specialized | 56 | Legal/real-estate/HR/CS verticals, C-suite advisors, MCP building, and more |
| 💵 Finance | 5 | Bookkeeping, FP&A, modeling, investment research, tax |
| 🎮 Game Development | 21 | Cross-engine design + Unity, Unreal, Godot, Blender, Roblox specialists |
| 📚 Academic | 6 | Anthropology, geography, history, narratology, psychology, statistics |
| 🌍 GIS | 13 | Strategy → ETL → GeoAI → 3D scenes → cartography, full geospatial pipeline |
| 🏥 Healthcare | 3 | Clinical evidence, sovereign health systems, healthcare narrative strategy |
| **Total** | **272** | |

Every agent's exact `name` slug, specialty, and when-to-use guidance: **[docs/AGENTS.md](docs/AGENTS.md)**.

## Invoking agents

Agent definitions live in `.claude/agents/<division>/<slug>.md`. Each has YAML frontmatter (`name`, `description`, optionally `tools`) followed by its system prompt. Claude Code discovers them automatically at session start. Three ways to run them:

**1. Automatic delegation.** Describe your task; Claude Code matches it against each agent's `description` and delegates when appropriate:

```
> My checkout webhook double-charges on retries
  (→ likely delegates to payments-billing-engineer)
```

**2. Explicit invocation.** Name the agent (slug or natural name):

```
> Use the database-optimizer agent to find why the orders query is slow
> Have the ui-finish-gate-reviewer check the new settings page
```

**3. Team dispatch via the /roster skill.** Best for multi-agent work — see next section.

**Parameterization.** An agent's "parameters" are the prompt you dispatch it with. Include: the concrete task, relevant paths, constraints, and the expected deliverable. Every generated agent ends its work with a standardized report (what it did, decisions, evidence, risks, next steps), so downstream agents and humans can consume results uniformly.

**Read-only agents.** Six review/audit agents are generated with a restricted toolset (`Read, Grep, Glob, WebFetch, WebSearch`) so they can never modify your code: `code-reviewer`, `codebase-onboarding-engineer`, `reality-checker`, `ui-finish-gate-reviewer`, `codebase-archaeologist`, `ai-generated-code-security-auditor`. All other agents inherit the full toolset. The list lives in `READ_ONLY_SLUGS` in `scripts/generate_agents.py`.

### Example team compositions

- **Startup MVP:** `frontend-developer` + `backend-architect` + `rapid-prototyper` + `growth-hacker` + `reality-checker`
- **Paid media takeover:** `paid-media-auditor` → `tracking-measurement-specialist` → `ppc-campaign-strategist` + `search-query-analyst` + `ad-creative-strategist`
- **Smart campus digital twin:** `technical-consultant` → `bim-gis-specialist` + `drone-reality-mapping` + `web-gis-developer` + `3d-scene-developer` + `geoai-ml-engineer` → `gis-qa-engineer`

Ask `/roster <goal>` and it will assemble these for you.

## Deep specialists: knowledge overlays

Most agents share the uniform generated prompt — that's a feature (one-commit upgrades, auditable diffs). But some specialists need real embedded domain knowledge. **Overlays** provide it without breaking the generation model: drop a markdown file at `roster/overlays/<slug>.md` and the generator appends it to that agent's definition as a `## Domain knowledge` section. Overlays are *source* (edit freely, then `make generate`); the generated files stay hands-off. The validator checks that every overlay maps to a rostered agent and that generated content is in sync.

The flagship overlay agent is the **🔀 `n8n-automation-architect`** (Engineering division): a dual-expertise specialist in **n8n automations** — node architecture, custom node creation, expression evaluation, webhook handling, and execution-pipeline design synthesized from the [n8n monorepo](https://github.com/n8n-io/n8n) — and **data-intensive system design** per Kleppmann's *Designing Data-Intensive Applications*: reliability under fault, replication/partitioning, transactions and isolation, distributed consensus, stream processing, backpressure, and delivery semantics. Its overlay (`roster/overlays/n8n-automation-architect.md`) encodes both bodies of knowledge plus working rules (state load parameters numerically, give every side effect an idempotency story, prefer boring single-leader designs). It pairs with the [`/n8n` skill](#skills), whose reference library carries the deeper how-to material.

```
> Use the n8n-automation-architect agent to design a Stripe-webhook → CRM sync that survives duplicate deliveries
> Use the n8n-automation-architect agent to review workflows/inbound-task-router.json against the DDIA checklist
```

## Skills

### `/roster <task>` — dispatch

Reads `roster/manifest.json`, picks the smallest team (usually 1–3 agents) that covers the task, explains each pick, and — when you asked for execution — dispatches them in parallel via the Agent tool and synthesizes the results.

```
> /roster my Django admin takes 8s to load the orders page
> /roster assemble a team to launch our iOS app in China
```

### `/add-agent <description>` — extend the roster

Adds a new agent end-to-end: picks the right division file, appends the roster row, regenerates definitions, and validates. Also handles renames and retirement (removal + `--clean` regenerate).

```
> /add-agent a Terraform specialist for multi-cloud IaC modules and state management
```

New definitions are picked up at the next Claude Code session start.

### `/workflow <goal>` — build & run automations on the built-in engine

Turns a description into a validated workflow JSON in `workflows/`, runs it, and debugs failed runs from their journals. Knows the node catalog, expression syntax, and the reliability defaults (retry policies, error branches, idempotency keys). See [The workflow engine](#the-workflow-engine).

```
> /workflow every run of the roster validator that fails should open a dispatch brief for the incident commander
```

### `/n8n <task>` — n8n & data-intensive design expertise

Progressive-disclosure skill for building *real* n8n automations and reviewing them for scale. `SKILL.md` carries the ground rules (deliver importable JSON, design the failure path first, respect the item model); four reference docs carry the depth: `n8n-architecture.md` (internals, queue-mode topology), `custom-nodes.md` (complete TypeScript node + credential patterns), `ddia-checklist.md` (an 8-section design-review checklist distilled from DDIA), and `workflow-patterns.md` (reliable webhook intake, retry ladder + dead letter, sagas, poll-diff-act, fan-out/fan-in, backpressure, human-in-the-loop, derived-state rebuild).

```
> /n8n build a custom n8n node for our internal ticketing API
> /n8n review this workflow — it double-sends invoices when the CRM is slow
```

### `/prd-blueprint` — spec-first project planning (the planner)

The Agency's planning system, paired with the 🧭 `project-planner` agent. Based on the [prd-kit](https://github.com/ImadRifai/prd-kit) method (skeleton first, spec just before build), self-contained (no plugin marketplace needed), and rendered as an interactive dark-navy **blueprint roadmap** (neon-blue nodes, amber critical path, dependency arrows, click-to-highlight prerequisites/unlocks).

The four-phase flow (full detail in `.claude/skills/prd-blueprint/SKILL.md`):

1. **Setup** — decompose the project into Work Packages (`docs/prds/WP-NN-slug.md`), each a *skeleton* PRD with explicit `depends_on` frontmatter.
2. **Fill** — spec one WP at a time, just before building it, against real code (notation + pseudocode + numeric cases; every acceptance criterion closes with a test).
3. **Build → close** — update `status` (`skeleton → specified → building → done`) and task counts in frontmatter.
4. **Map** — regenerate the roadmap; never edit it by hand:

```bash
make roadmap                       # docs/prds → docs/prds/map.html + ROADMAP.md
make roadmap PRDS_DIR=other/prds   # any PRD directory
make roadmap-status                # read-only: ready / blocked / critical path
```

The generator validates the graph (aborts on dependency cycles and duplicate WP ids, reports broken deps), computes topological build layers and the weighted critical path (`XS=1, S=2, M=3, L=5, XL=8`), and emits a self-contained `map.html` plus a Mermaid `ROADMAP.md`. Trigger the skill with `/prd-blueprint`, by asking to "plan this project as work packages", or "what's ready to start / what's blocking what".

## The workflow engine

`engine/` is a stdlib-only automation runtime modeled on n8n's concepts (nodes, items, ports, expressions) and hardened with DDIA principles (bounded retries with jitter, explicit error routing, event-sourced journals, resumable runs, idempotency keys). Workflows are JSON documents in `workflows/` — versioned in git, reviewed like code.

```bash
python3 -m engine list-nodes                          # 15 built-in node types
python3 -m engine new my-flow                         # scaffold
python3 -m engine validate workflows/*.json           # graph/port/type checks (also: make workflows)
python3 -m engine run workflows/inbound-task-router.json \
    --payload '{"event_id": "evt-1", "kind": "bug", "summary": "login broken"}' \
    --idempotency-key evt-1                           # re-running with the same key → CACHED
python3 -m engine resume <run-id> --workflow workflows/my-flow.json
make test                                             # 24-test engine suite
```

Highlights:

- **Node catalog** — triggers (manual/webhook/schedule), transforms (set, Python code), flow control (if/switch/merge/wait), and integrations: HTTP (5xx/timeouts retryable, 4xx fail fast), shell commands, file I/O, and `agency.dispatch`, which hands work to any of the 272 roster agents (writing a dispatch brief, or invoking `claude -p` for full autonomy).
- **n8n-style expressions** — `{{ $json.user.email }}`, `{{ $node("Fetch").status }}`, `$env`, `$now`, `$run.id` — evaluated over an AST-whitelisted Python subset.
- **Reliability model** — per-node `retry` policies replay only retryable faults; `on_error: "error-output"` gives any node a dead-letter branch; every run appends to `logs/runs/<id>.jsonl`, from which failed runs `resume` without repeating completed side effects.
- **No daemon** — recurring execution belongs to cron/CI invoking the CLI; the engine keeps zero background state.

Ship automations with the [`/workflow` skill](#skills); full reference in **[docs/WORKFLOW-ENGINE.md](docs/WORKFLOW-ENGINE.md)**; examples in `workflows/`.

## Install as a Claude Code plugin

The repo doubles as a Claude Code plugin (`.claude-plugin/plugin.json` + `marketplace.json`), so the whole system — all 272 agents and every skill — can be installed into any project without cloning:

```
/plugin marketplace add <github-owner>/agents      # once this repo is on GitHub
/plugin install the-agency@the-agency-marketplace
```

The plugin's agent list is **generated** — `scripts/generate_agents.py` rewrites the `agents` array in `plugin.json` on every run, and `make validate` fails if it drifts from the roster. Verify the manifest anytime with `claude plugin validate .`.

## Scripts reference

### `scripts/generate_agents.py`

Transforms `roster/*.json` (+ `roster/overlays/*.md`) into agent definitions, the catalog, the manifest, and the plugin agent list.

| Flag | Effect |
|---|---|
| *(none)* | Generate everything into `.claude/agents/<division>/` |
| `--flat` | Write all agents directly into `.claude/agents/` (no subdirectories) — use if your Claude Code version doesn't scan nested agent dirs |
| `--clean` | Delete `.claude/agents/` first (use after removing/renaming agents) |

Aborts with a clear error on duplicate slugs. Idempotent — output depends only on roster data.

Customization points inside the script: `DIVISIONS` (names/taglines), `DIVISION_STYLE` (per-division working-style paragraph injected into every prompt), `READ_ONLY_SLUGS`, and `PROMPT_TEMPLATE` (the shared prompt skeleton).

### `scripts/validate_roster.py`

Integrity gate (exit 1 on any failure): roster JSON validity → slug uniqueness → generated files exist per manifest → frontmatter parses and matches → plugin manifest agent list in sync → overlays map to rostered agents and are baked into the generated files → catalog count in sync. Run it in CI or before committing roster changes.

### `scripts/log_event.py`

Hook target only — you never run it manually. Reads a Claude Code hook payload on stdin, distills it (event, session, tool, 160-char detail, error flag), appends one JSON line to `logs/events.jsonl`. Designed to be un-crashable: any internal error exits 0 so hooks can never break your session.

## Management dashboard

```bash
make dashboard                                # http://127.0.0.1:4321
python3 dashboard/server.py --port 8080       # custom port
python3 dashboard/server.py --root /path/to/agents --host 0.0.0.0   # custom root / LAN exposure
```

Stdlib-only threaded HTTP server + a single self-contained HTML page (no CDN, no build step). Panels:

| Panel | Shows | Source | Refresh |
|---|---|---|---|
| **Header stats** | Total agents, divisions, agents on disk, last generation time | `roster/manifest.json` | 15s |
| **Divisions** | Per-division agent counts with bars | manifest | 15s |
| **Active Runs & Progress** | Per-session activity: tool counts, errors, subagent progress bars (done/started), live-activity dot (green = events in last 2 min), last action | `logs/events.jsonl` | 2.5s |
| **Resource Monitor** | Per-model API calls, input/output tokens, **estimated cost**; totals incl. cache read/write; approximate latency p50/p90 | Claude Code transcripts in `~/.claude/projects/<project-slug>/*.jsonl` | 15s |
| **Live Event Stream** | Scrolling tail of hook events, color-coded (pre=yellow, post=green, error=red) | `logs/events.jsonl` (incremental, offset-based) | 2.5s |
| **Agent Roster** | Searchable list of all 272 agents with on-disk status | `/api/agents` | on load |
| **State & File Map** | Bytes/files per top-level directory + expandable full tree | live filesystem walk | 15s |

### JSON API

| Endpoint | Returns |
|---|---|
| `GET /api/overview` | Roster stats, division metadata, generation status |
| `GET /api/agents` | All agents with `slug`, `division`, `specialty`, `on_disk` |
| `GET /api/events?offset=N` | New events since byte-offset N, plus `next_offset` (poll-friendly tailing) |
| `GET /api/runs` | Per-session aggregates: tools run, errors, subagents started/done, last activity, active flag |
| `GET /api/files` | Per-top-level-dir sizes + file tree (skips `.git`, `node_modules`, `__pycache__`) |
| `GET /api/usage` | Token totals, per-model breakdown, estimated USD cost, latency percentiles |

### Cost & latency: how it's computed (and its limits)

- The server locates this project's Claude Code transcripts by slugging the project path the same way Claude Code does (every non-alphanumeric character → `-`), then parses `message.usage` from the last 30 session files.
- **Costs are estimates**: token counts × the per-Mtok price table `PRICES` at the top of `dashboard/server.py` (input / output / cache-write / cache-read per model family). Edit that table to match current or negotiated pricing — a `note` field in the API response reminds you of this.
- **Latency is approximate**: derived from timestamp deltas between consecutive transcript entries (deltas over 10 min are discarded as idle time). It tracks response cadence, not server-side time-to-first-token.

## Telemetry & hooks

`.claude/settings.json` registers `scripts/log_event.py` on five hook events: `UserPromptSubmit`, `PreToolUse` (all tools), `PostToolUse` (all tools), `SubagentStop`, and `Stop`. Each firing appends one compact line to `logs/events.jsonl`, which powers the dashboard's event stream and run tracking.

Notes:

- Claude Code loads project hooks at session start and may ask you to approve the project's settings the first time — accept to enable telemetry. Sessions started before the hooks existed won't log until restarted.
- Events capture only distilled metadata (tool name, file path or 160-char command description) — not file contents or full outputs.
- The log is append-only and git-ignored. `make clean-logs` truncates it; the dashboard handles a missing/rotated log gracefully.
- Telemetry is optional: delete the `hooks` block from `.claude/settings.json` and the agents/skills/dashboard-roster panels keep working (event/run panels will just be empty; the resource monitor still works because it reads transcripts, not hooks).

## Extending the system

**Add an agent** (manually — or just use `/add-agent`):

1. Append `["<emoji>", "<Name>", "<specialty>", "<when to use>"]` to the right `roster/<division>.json`.
2. `make generate && make validate`.
3. Restart your Claude Code session to pick up the new definition.

**Retire/rename an agent:** edit the roster row, then `python3 scripts/generate_agents.py --clean && make validate` (clean removes the stale file).

**Add a division:** create `roster/<key>.json`, add the key to `DIVISIONS` and `DIVISION_STYLE` in `scripts/generate_agents.py`, regenerate. The catalog, manifest, and dashboard pick it up automatically.

**Tune an agent's depth:** write a knowledge overlay. Create `roster/overlays/<slug>.md` with the agent's domain knowledge and regenerate — it's appended to the generated definition as a `## Domain knowledge` section and validated for sync. This survives every regenerate (see [Deep specialists](#deep-specialists-knowledge-overlays); `n8n-automation-architect` is the reference example).

**Add a workflow:** `python3 -m engine new <name>`, edit `workflows/<name>.json`, then `make workflows` to validate — or just ask `/workflow`. Custom node types: subclass `NodeType` with the `@node_type` decorator (see `docs/WORKFLOW-ENGINE.md`).

**Restrict an agent's tools:** add its slug to `READ_ONLY_SLUGS` (or extend the mechanism to per-agent tool maps) in `scripts/generate_agents.py`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Agents don't appear in Claude Code | Run `make generate`; confirm files under `.claude/agents/`; restart the session (definitions load at start). If your CLI version doesn't scan nested dirs, regenerate with `--flat`. |
| `/roster` or `/add-agent` not found | Skills load at session start — restart `claude` in this directory. |
| Dashboard: "roster not generated" | `make generate`. |
| Dashboard: no events | Hooks fire only in sessions started *after* `.claude/settings.json` existed and was approved. Check `logs/events.jsonl` grows while you work; test manually: `echo '{"tool_name":"Bash","tool_input":{"command":"ls"},"session_id":"t"}' \| python3 scripts/log_event.py PostToolUse`. |
| Dashboard: no usage data | The transcripts dir shown in the panel must exist — it's created by running Claude Code sessions in this project. If you moved the repo, the slug changed with it. |
| Costs look wrong | Edit `PRICES` in `dashboard/server.py` — they're estimates by design. |
| `validation FAILED: duplicate slug` | Two roster names collapse to the same slug — rename one. |
| Port already in use | `python3 dashboard/server.py --port 8080`. |

## Design decisions

- **Roster as data, prompts as template, depth as overlays.** 272 hand-written prompt files would drift and be unreviewable. A shared, opinionated template (evidence discipline, stay-in-lane routing, standardized final report) plus per-division working styles gives uniform quality, one-commit upgrades to *all* agents, and trivially auditable diffs — while `roster/overlays/` lets individual specialists carry deep domain knowledge without forking the generation model.
- **The engine is an n8n homage with DDIA bones.** Items, ports, and expressions borrow n8n's proven mental model; the executor's opinions (retry only retryable faults, error ports as dead letters, event-sourced journals, idempotency keys, resume-not-rerun) come straight from *Designing Data-Intensive Applications*. And no daemon: schedulers are state the OS already manages better.
- **Stdlib-only tooling.** The dashboard and scripts must run anywhere Claude Code runs, forever, with zero install friction — so no framework, no build step, no lockfiles.
- **Hooks for events, transcripts for money.** Hook telemetry is best for *activity* (it's real-time and cheap) but knows nothing about tokens; transcripts are authoritative for *usage* but lag slightly. The dashboard uses each for what it's good at.
- **Honest metrics.** Anything the dashboard cannot measure precisely (cost, latency) is labeled an estimate in both the UI and the API payload.
