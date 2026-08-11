# The Agency — convenience targets (zero external dependencies; Python 3.9+)

.PHONY: generate validate dashboard clean-logs clean roadmap roadmap-status

PRDS_DIR ?= docs/prds

generate: ## regenerate all agent definitions, catalog, and manifest from roster/*.json
	python3 scripts/generate_agents.py

validate: ## validate roster data + generated agents
	python3 scripts/validate_roster.py

dashboard: ## run the management dashboard on http://127.0.0.1:4321
	python3 dashboard/server.py

clean-logs: ## truncate the telemetry event log
	rm -f logs/events.jsonl

clean: ## remove all generated agent definitions (roster data is kept)
	python3 scripts/generate_agents.py --clean

roadmap: ## regenerate PRD blueprint map.html + ROADMAP.md (override dir: make roadmap PRDS_DIR=path/to/prds)
	python3 .claude/skills/prd-blueprint/scripts/generate_map.py --prds-dir $(PRDS_DIR) --out-dir $(PRDS_DIR)

roadmap-status: ## print ready/blocked/critical-path status for the PRD set (read-only)
	python3 .claude/skills/prd-blueprint/scripts/generate_map.py --prds-dir $(PRDS_DIR) --status-only
