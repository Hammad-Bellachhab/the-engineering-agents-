#!/usr/bin/env python3
"""Claude Code hook target: append one compact JSONL event per hook firing.

Invoked from .claude/settings.json as e.g.:
    python3 "$CLAUDE_PROJECT_DIR/scripts/log_event.py" PostToolUse

Reads the hook payload from stdin, distills it to a small record, and appends
it to logs/events.jsonl. The dashboard tails that file for its live event
stream, active-run tracking, and progress panels.

This script must never block or fail a hook: any error exits 0 silently.
"""
import json
import os
import sys
import time
from pathlib import Path


def detail_for(payload: dict) -> str:
    tool = payload.get("tool_name", "")
    ti = payload.get("tool_input") or {}
    if tool == "Bash":
        return (ti.get("description") or ti.get("command") or "")[:160]
    if tool in ("Read", "Write", "Edit", "NotebookEdit"):
        return ti.get("file_path", "")[:160]
    if tool in ("Agent", "Task"):
        sub = ti.get("subagent_type", "")
        desc = ti.get("description", "")
        return f"[{sub}] {desc}"[:160] if sub else desc[:160]
    if tool in ("Grep", "Glob"):
        return (ti.get("pattern") or "")[:160]
    if "prompt" in payload:  # UserPromptSubmit
        return str(payload["prompt"])[:160]
    return ""


def main():
    try:
        event = sys.argv[1] if len(sys.argv) > 1 else "Unknown"
        try:
            payload = json.load(sys.stdin)
        except Exception:
            payload = {}
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parent.parent)
        log_dir = root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": time.time(),
            "event": event,
            "session": (payload.get("session_id") or "")[:8],
            "tool": payload.get("tool_name", ""),
            "detail": detail_for(payload),
        }
        if event == "PostToolUse":
            resp = payload.get("tool_response")
            record["ok"] = not (isinstance(resp, dict) and resp.get("is_error"))
        with (log_dir / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass  # hooks must never break the session
    sys.exit(0)


if __name__ == "__main__":
    main()
