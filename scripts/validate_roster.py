#!/usr/bin/env python3
"""Validate roster data and generated agent definitions.

Checks:
  1. Every roster/*.json parses and every row is a 4-tuple of non-empty strings.
  2. Agent slugs are globally unique.
  3. Every roster entry has a generated .md file under .claude/agents/ (per manifest).
  4. Every generated file has parseable frontmatter with matching name + description.
  5. manifest.json and docs/AGENTS.md are in sync with the roster (agent counts).
  6. Every roster/overlays/<slug>.md maps to a rostered agent, and its content is
     present in that agent's generated definition (Domain knowledge section).

Exit code 0 = all good, 1 = failures (each printed with file context).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from generate_agents import DIVISIONS, OVERLAYS_DIR, slugify  # noqa: E402

errors = []


def err(msg):
    errors.append(msg)
    print(f"  FAIL {msg}")


def main():
    total = 0
    slugs = {}
    print("== roster data ==")
    for key in DIVISIONS:
        path = ROOT / "roster" / f"{key}.json"
        if not path.exists():
            err(f"{path}: missing roster file")
            continue
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            err(f"{path}: invalid JSON: {e}")
            continue
        for i, row in enumerate(rows):
            if not (isinstance(row, list) and len(row) == 4 and all(isinstance(x, str) and x.strip() for x in row)):
                err(f"{path}[{i}]: row must be [emoji, name, specialty, use] non-empty strings")
                continue
            slug = slugify(row[1])
            if slug in slugs:
                err(f"{path}[{i}]: duplicate slug '{slug}' (also in {slugs[slug]})")
            slugs[slug] = key
            total += 1
    print(f"  {total} entries, {len(slugs)} unique slugs")

    print("== generated agents ==")
    manifest_path = ROOT / "roster" / "manifest.json"
    if not manifest_path.exists():
        err("roster/manifest.json missing — run scripts/generate_agents.py first")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if len(manifest["agents"]) != total:
            err(f"manifest has {len(manifest['agents'])} agents but roster has {total} — regenerate")
        fm_re = re.compile(r"\A---\nname: (?P<name>[a-z0-9-]+)\ndescription: (?P<desc>\".*\")\n(tools: .*\n)?---\n", re.S)
        checked = 0
        for a in manifest["agents"]:
            path = ROOT / a["file"]
            if not path.exists():
                err(f"{a['file']}: listed in manifest but missing on disk — regenerate")
                continue
            m = fm_re.match(path.read_text(encoding="utf-8"))
            if not m:
                err(f"{a['file']}: frontmatter does not parse")
                continue
            if m.group("name") != a["slug"]:
                err(f"{a['file']}: frontmatter name '{m.group('name')}' != slug '{a['slug']}'")
            try:
                json.loads(m.group("desc"))
            except json.JSONDecodeError:
                err(f"{a['file']}: description is not a valid quoted string")
            checked += 1
        print(f"  {checked} agent files verified")

    print("== plugin manifest ==")
    plugin_path = ROOT / ".claude-plugin" / "plugin.json"
    if not plugin_path.exists():
        err(".claude-plugin/plugin.json missing")
    else:
        plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
        listed = plugin.get("agents", [])
        if len(listed) != total:
            err(f"plugin.json lists {len(listed)} agents but roster has {total} — regenerate")
        else:
            missing = [f for f in listed if not (ROOT / f).exists()]
            for f in missing[:5]:
                err(f"plugin.json references missing agent file {f}")
            if not missing:
                print(f"  plugin manifest in sync ({len(listed)} agents)")

    print("== overlays ==")
    overlays = sorted(OVERLAYS_DIR.glob("*.md")) if OVERLAYS_DIR.exists() else []
    files_by_slug = {}
    if manifest_path.exists():
        files_by_slug = {a["slug"]: a["file"] for a in manifest.get("agents", [])}
    for path in overlays:
        slug = path.stem
        if slug not in slugs:
            err(f"{path.relative_to(ROOT)}: overlay has no matching roster entry")
            continue
        agent_file = files_by_slug.get(slug)
        if not agent_file:
            err(f"{path.relative_to(ROOT)}: agent '{slug}' missing from manifest — regenerate")
            continue
        agent_text = (ROOT / agent_file).read_text(encoding="utf-8") if (ROOT / agent_file).exists() else ""
        if "## Domain knowledge" not in agent_text or path.read_text(encoding="utf-8").strip() not in agent_text:
            err(f"{agent_file}: overlay content out of sync — regenerate")
    print(f"  {len(overlays)} overlay(s) verified")

    print("== docs ==")
    catalog = ROOT / "docs" / "AGENTS.md"
    if not catalog.exists():
        err("docs/AGENTS.md missing — run scripts/generate_agents.py")
    elif f"**{total} agents**" not in catalog.read_text(encoding="utf-8"):
        err(f"docs/AGENTS.md agent count is stale (expected {total}) — regenerate")
    else:
        print("  catalog in sync")

    if errors:
        print(f"\nvalidation FAILED: {len(errors)} error(s)")
        sys.exit(1)
    print(f"\nvalidation OK: {total} agents across {len(DIVISIONS)} divisions")


if __name__ == "__main__":
    main()
