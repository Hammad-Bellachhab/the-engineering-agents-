---
name: add-agent
description: Add a new agent to The Agency roster and regenerate definitions. Use when the user wants to create, rename, or retire an agent, or invokes /add-agent.
---

# Add (or modify) a roster agent

The arguments describe the new agent (name, specialty, when to use, and optionally division and emoji). Infer sensible values for anything missing — do not stop to ask.

1. Choose the division: pick the best-fitting `roster/<division>.json`; default to `specialized.json` when unclear.
2. Append a row to that file: `["<emoji>", "<Name>", "<specialty>", "<when to use>"]`. Keep the style of existing rows (concise, comma-separated specialty; outcome-oriented "when to use").
3. Slug collision check: the slug is the lowercased name with non-alphanumerics collapsed to `-`. If it collides with an existing agent, adjust the name.
4. Regenerate and validate:
   ```bash
   python3 scripts/generate_agents.py && python3 scripts/validate_roster.py
   ```
5. Confirm to the user: the new agent's slug, its file under `.claude/agents/`, and remind them that new agent definitions are picked up on the next session start.

Deep specialist? If the request includes substantial domain knowledge the generic template can't carry, also write `roster/overlays/<slug>.md` with that knowledge before regenerating — the generator appends it to the agent as a "Domain knowledge" section (see `roster/overlays/n8n-automation-architect.md` for the reference example).

For retiring an agent: remove its row (and its overlay file, if any), regenerate with `--clean`, then validate.
