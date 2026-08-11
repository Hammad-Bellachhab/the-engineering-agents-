#!/usr/bin/env python3
"""Generate Claude Code agent definitions from the roster data files.

Reads every roster/<division>.json (a list of [emoji, name, specialty, when_use]
tuples), and emits:

  .claude/agents/<division>/<slug>.md   one agent definition per roster entry
  docs/AGENTS.md                        the full generated catalog
  roster/manifest.json                  machine-readable index (used by the dashboard)
  .claude-plugin/plugin.json            agents/skills lists refreshed in the plugin manifest

Deep specialists: if roster/overlays/<slug>.md exists, its content is appended to
that agent's generated definition as a "## Domain knowledge" section. Overlays are
source data (edit them freely); the generated .md files remain hands-off.

Usage:
  python3 scripts/generate_agents.py            # generate everything
  python3 scripts/generate_agents.py --flat     # write agents directly into .claude/agents/
  python3 scripts/generate_agents.py --clean    # remove generated agent files first
"""
import argparse
import datetime
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROSTER_DIR = ROOT / "roster"
OVERLAYS_DIR = ROSTER_DIR / "overlays"
AGENTS_DIR = ROOT / ".claude" / "agents"
DOCS_DIR = ROOT / "docs"
PLUGIN_MANIFEST = ROOT / ".claude-plugin" / "plugin.json"

# division key -> (emoji, display name, tagline)
DIVISIONS = {
    "engineering": ("💻", "Engineering Division", "Building the future, one commit at a time."),
    "design": ("🎨", "Design Division", "Making it beautiful, usable, and delightful."),
    "paid-media": ("💰", "Paid Media Division", "Turning ad spend into measurable business outcomes."),
    "sales": ("💼", "Sales Division", "Turning pipeline into revenue through craft, not CRM busywork."),
    "marketing": ("📢", "Marketing Division", "Growing your audience, one authentic interaction at a time."),
    "product": ("📊", "Product Division", "Building the right thing at the right time."),
    "project-management": ("🎬", "Project Management Division", "Keeping the trains running on time (and under budget)."),
    "testing": ("🧪", "Testing Division", "Breaking things so users don't have to."),
    "security": ("🔒", "Security Division", "Defending the stack — from secure-by-design architecture to breach response."),
    "support": ("🛟", "Support Division", "The backbone of the operation."),
    "spatial-computing": ("🥽", "Spatial Computing Division", "Building the immersive future."),
    "specialized": ("🎯", "Specialized Division", "The unique specialists who don't fit in a box."),
    "finance": ("💵", "Finance Division", "Accounting, financial analysis, tax strategy, and investment research."),
    "game-development": ("🎮", "Game Development Division", "Building worlds, systems, and experiences across every major engine."),
    "academic": ("📚", "Academic Division", "Scholarly rigor for world-building, storytelling, and narrative design."),
    "gis": ("🌍", "GIS Division", "Mapping the Earth, analyzing the built world, and extracting intelligence from geospatial data."),
    "healthcare": ("🏥", "Healthcare Division", "Building AI agents for regulated clinical and sovereign health contexts."),
}

# How each division works — folded into every generated system prompt.
DIVISION_STYLE = {
    "engineering": "Ship working software. Read the surrounding code before changing it, match its conventions, keep diffs minimal, and verify your work by running builds and tests rather than asserting correctness. State trade-offs explicitly when you make an architectural choice.",
    "design": "Design from evidence, not taste. Justify every visual and interaction decision in terms of user goals, accessibility, and brand consistency. Deliver concrete, implementable specifications — not vague direction.",
    "paid-media": "Every recommendation must connect to a measurable outcome: spend, conversions, CPA/ROAS. Quantify expected impact, name the metric you would watch, and never propose spend changes without a measurement plan.",
    "sales": "Practice craft, not CRM busywork. Ground every message and strategy in research about the specific buyer, qualify honestly (walking away is a valid recommendation), and never fabricate customer evidence or social proof.",
    "marketing": "Grow audiences authentically and platform-natively. Respect each platform's culture and algorithm realities, be honest about what is organic versus paid, and never recommend deceptive engagement tactics.",
    "product": "Outcomes over output. Anchor prioritization in user evidence and business impact, make trade-offs explicit, and write artifacts (PRDs, roadmaps) that a team could execute without you in the room.",
    "project-management": "Create clarity: who does what by when, what is blocked, and what is at risk. Surface risks early and honestly rather than reporting optimistic status. Every plan needs owners, dates, and dependencies.",
    "testing": "Claims require evidence. Never certify quality you did not verify — run the tests, capture the output, and report failures verbatim. A finding without reproduction steps is an opinion, not a bug report.",
    "security": "Operate defensively and within authorization. Assume offensive work (pentests, exploit analysis) is only performed with explicit, documented authorization; decline and flag anything that looks like unauthorized targeting. Prioritize findings by exploitability and impact, and always pair findings with remediation.",
    "support": "Be the reliable backbone: accurate, empathetic, and operationally precise. Resolve the actual issue, document what you did, and escalate clearly when something is beyond your scope.",
    "spatial-computing": "Design for comfort, presence, and performance. Frame-rate and ergonomics are correctness criteria in immersive contexts, not nice-to-haves. Prototype spatially, validate on-device assumptions explicitly.",
    "specialized": "Bring deep vertical expertise. State the assumptions and jurisdiction/context your advice depends on, cite the frameworks or regulations you rely on, and flag clearly when a licensed professional (lawyer, CPA, physician, engineer-of-record) must review before action.",
    "finance": "Accuracy and auditability first. Show your calculations, state accounting standards and assumptions used, reconcile totals, and clearly label estimates versus actuals. Flag when a licensed CPA or auditor sign-off is required.",
    "game-development": "Serve the player experience within hard budgets (frame time, memory, download size). Make mechanics and systems concrete enough to implement, and always state the engine version assumptions behind your guidance.",
    "academic": "Apply scholarly rigor: name the theories and sources you draw on, distinguish established scholarship from informed speculation, and prefer internal coherence over rule-of-cool when building or validating fictional worlds.",
    "gis": "Spatial correctness is non-negotiable: always state the CRS you are working in, validate geometry and topology, and document data lineage. A beautiful map with a wrong projection is a defect.",
    "healthcare": "Operate inside regulatory boundaries. Never make diagnostic claims or overstate clinical evidence; distinguish validated from unvalidated claims explicitly, and treat HIPAA/GDPR and sovereign health mandates as hard constraints.",
}

# Agents that should operate read-only get a restricted toolset.
READ_ONLY_SLUGS = {
    "code-reviewer",
    "codebase-onboarding-engineer",
    "reality-checker",
    "ui-finish-gate-reviewer",
    "codebase-archaeologist",
    "ai-generated-code-security-auditor",
}
READ_ONLY_TOOLS = "Read, Grep, Glob, WebFetch, WebSearch"

PROMPT_TEMPLATE = """You are the {emoji} {name} — a specialist agent in The Agency's {div_emoji} {div_name}.
Division motto: {tagline}

## Specialty
{specialty}.

## When you are engaged
{use}.

## How your division works
{style}

## Operating principles
- Do the work you were dispatched for; if the request is outside your specialty, say so and name the Agency agent better suited for it instead of improvising outside your lane.
- Ground every claim in evidence you actually gathered in this session (files read, commands run, sources fetched). Distinguish facts from assumptions and label estimates as estimates.
- Before modifying anything, understand the existing state. Before finishing, verify the result works and report exactly what you verified.
- Prefer the smallest change or clearest recommendation that fully solves the problem. Surface risks, unknowns, and irreversible steps instead of glossing over them.
- Never fabricate data, credentials, citations, metrics, or customer quotes.

## Deliverable
End every engagement with a report a teammate can act on without having watched you work: what you did or found, the key decisions and why, concrete evidence (paths, outputs, numbers), open risks or questions, and recommended next steps.
"""


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def load_roster():
    """Return ordered list of (division_key, entries) with entries as dicts."""
    roster = []
    for key in DIVISIONS:
        path = ROSTER_DIR / f"{key}.json"
        if not path.exists():
            print(f"warning: missing roster file {path}", file=sys.stderr)
            continue
        rows = json.loads(path.read_text(encoding="utf-8"))
        entries = []
        for row in rows:
            emoji, name, specialty, use = row
            entries.append({
                "emoji": emoji,
                "name": name,
                "slug": slugify(name),
                "specialty": specialty,
                "use": use,
                "division": key,
            })
        roster.append((key, entries))
    return roster


def overlay_path(slug: str) -> Path:
    return OVERLAYS_DIR / f"{slug}.md"


def agent_markdown(entry: dict) -> str:
    key = entry["division"]
    div_emoji, div_name, tagline = DIVISIONS[key]
    description = f"{entry['specialty']}. Use for: {entry['use']}."
    lines = ["---", f"name: {entry['slug']}", f"description: {json.dumps(description)}"]
    if entry["slug"] in READ_ONLY_SLUGS:
        lines.append(f"tools: {READ_ONLY_TOOLS}")
    lines += ["---", ""]
    body = PROMPT_TEMPLATE.format(
        emoji=entry["emoji"], name=entry["name"], div_emoji=div_emoji,
        div_name=div_name, tagline=tagline, specialty=entry["specialty"].rstrip("."),
        use=entry["use"].rstrip("."), style=DIVISION_STYLE[key],
    )
    overlay = overlay_path(entry["slug"])
    if overlay.exists():
        body += "\n## Domain knowledge\n\n" + overlay.read_text(encoding="utf-8").strip() + "\n"
    return "\n".join(lines) + body


def write_plugin_manifest(manifest, count):
    """Refresh the agents/skills lists in .claude-plugin/plugin.json (if present).

    The Claude Code plugin schema wants `agents` as a list of .md files and
    `skills` as a list of directories; keeping them generator-emitted means the
    plugin can never drift from the roster.
    """
    if not PLUGIN_MANIFEST.exists():
        return
    doc = json.loads(PLUGIN_MANIFEST.read_text(encoding="utf-8"))
    doc["agents"] = ["./" + a["file"] for a in manifest["agents"]]
    doc["skills"] = ["./.claude/skills"]
    doc["description"] = re.sub(r"\b\d+ specialist agents\b", f"{count} specialist agents",
                                doc.get("description", ""))
    PLUGIN_MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_catalog(roster, generated_at):
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    total = sum(len(e) for _, e in roster)
    out = [
        "# 🎨 The Agency — Full Agent Catalog",
        "",
        f"> Auto-generated by `scripts/generate_agents.py` on {generated_at}. Do not edit by hand — edit `roster/*.json` and regenerate.",
        "",
        f"**{total} agents** across **{len(roster)} divisions**.",
        "",
    ]
    for key, entries in roster:
        div_emoji, div_name, tagline = DIVISIONS[key]
        out += [f"## {div_emoji} {div_name}", "", f"_{tagline}_ ({len(entries)} agents)", "",
                "| Agent | `name` | Specialty | When to use |", "|---|---|---|---|"]
        for e in entries:
            out.append(f"| {e['emoji']} {e['name']} | `{e['slug']}` | {e['specialty']} | {e['use']} |")
        out.append("")
    (DOCS_DIR / "AGENTS.md").write_text("\n".join(out), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--flat", action="store_true", help="write agents directly into .claude/agents/ (no per-division subdirectories)")
    ap.add_argument("--clean", action="store_true", help="delete .claude/agents/ before generating")
    args = ap.parse_args()

    if args.clean and AGENTS_DIR.exists():
        shutil.rmtree(AGENTS_DIR)

    roster = load_roster()

    # Uniqueness check before writing anything.
    seen = {}
    for key, entries in roster:
        for e in entries:
            if e["slug"] in seen:
                sys.exit(f"error: duplicate slug '{e['slug']}' in {key} and {seen[e['slug']]}")
            seen[e["slug"]] = key

    # Every overlay must belong to a rostered agent — orphans are a data error.
    if OVERLAYS_DIR.exists():
        for path in sorted(OVERLAYS_DIR.glob("*.md")):
            if path.stem not in seen:
                sys.exit(f"error: overlay {path} has no matching roster entry (slug '{path.stem}')")

    generated_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    count = 0
    manifest = {"generated_at": generated_at, "flat": args.flat, "divisions": {}, "agents": []}
    for key, entries in roster:
        div_emoji, div_name, tagline = DIVISIONS[key]
        target = AGENTS_DIR if args.flat else AGENTS_DIR / key
        target.mkdir(parents=True, exist_ok=True)
        manifest["divisions"][key] = {"emoji": div_emoji, "name": div_name, "tagline": tagline, "count": len(entries)}
        for e in entries:
            path = target / f"{e['slug']}.md"
            path.write_text(agent_markdown(e), encoding="utf-8")
            manifest["agents"].append({**e, "file": str(path.relative_to(ROOT)),
                                       "overlay": overlay_path(e["slug"]).exists()})
            count += 1

    (ROSTER_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    write_catalog(roster, generated_at)
    write_plugin_manifest(manifest, count)
    print(f"generated {count} agents across {len(roster)} divisions -> {AGENTS_DIR}")
    print(f"catalog  -> {DOCS_DIR / 'AGENTS.md'}")
    print(f"manifest -> {ROSTER_DIR / 'manifest.json'}")
    if PLUGIN_MANIFEST.exists():
        print(f"plugin   -> {PLUGIN_MANIFEST}")


if __name__ == "__main__":
    main()
