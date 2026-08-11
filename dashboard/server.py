#!/usr/bin/env python3
"""The Agency management dashboard — zero-dependency (Python stdlib only).

Serves a web UI plus a JSON API over the repo's roster, the hook-generated
event log (logs/events.jsonl), the on-disk file map, and Claude Code session
transcripts (~/.claude/projects/<slug>/*.jsonl) for token/cost/latency metrics.

Usage:
  python3 dashboard/server.py [--port 4321] [--root PATH] [--host 127.0.0.1]

Endpoints:
  GET /                 dashboard UI
  GET /api/overview     roster + division stats, generation status
  GET /api/agents       full agent list with on-disk status
  GET /api/events       ?offset=N — event stream tail (returns next offset)
  GET /api/runs         active/completed session + subagent activity
  GET /api/files        repo file map (per top-level dir + full tree)
  GET /api/usage        token usage, estimated cost, latency from transcripts
"""
import argparse
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent

# USD per million tokens: (input, output, cache_write, cache_read).
# These are *estimates* — adjust to your negotiated/current pricing.
PRICES = {
    "opus":   (15.0, 75.0, 18.75, 1.50),
    "fable":  (15.0, 75.0, 18.75, 1.50),
    "sonnet": (3.0, 15.0, 3.75, 0.30),
    "haiku":  (1.0, 5.0, 1.25, 0.10),
}
DEFAULT_PRICE = (3.0, 15.0, 3.75, 0.30)

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".DS_Store"}


def price_for(model: str):
    m = (model or "").lower()
    for family, p in PRICES.items():
        if family in m:
            return p
    return DEFAULT_PRICE


def project_slug(root: Path) -> str:
    """Claude Code stores transcripts under ~/.claude/projects/<slug>/ where the
    slug is the absolute project path with every non-alphanumeric char -> '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(root))


class Api:
    def __init__(self, root: Path):
        self.root = root

    # -- roster ------------------------------------------------------------
    def manifest(self):
        p = self.root / "roster" / "manifest.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    def overview(self):
        m = self.manifest()
        if not m:
            return {"generated": False,
                    "hint": "run: python3 scripts/generate_agents.py"}
        on_disk = sum(1 for a in m["agents"] if (self.root / a["file"]).exists())
        return {
            "generated": True,
            "generated_at": m["generated_at"],
            "total_agents": len(m["agents"]),
            "agents_on_disk": on_disk,
            "divisions": m["divisions"],
            "root": str(self.root),
        }

    def agents(self):
        m = self.manifest()
        if not m:
            return {"agents": []}
        return {"agents": [
            {"slug": a["slug"], "name": a["name"], "emoji": a["emoji"],
             "division": a["division"], "specialty": a["specialty"],
             "file": a["file"], "on_disk": (self.root / a["file"]).exists()}
            for a in m["agents"]]}

    # -- events ------------------------------------------------------------
    def events(self, offset=0, limit=250):
        path = self.root / "logs" / "events.jsonl"
        out, next_offset = [], offset
        if path.exists():
            with path.open("rb") as f:
                f.seek(offset)
                for raw in f.readlines()[-5000:]:
                    next_offset += len(raw)
                    try:
                        out.append(json.loads(raw))
                    except json.JSONDecodeError:
                        pass
        return {"events": out[-limit:], "next_offset": next_offset,
                "log_exists": path.exists()}

    def runs(self):
        """Session/subagent activity derived from the hook event log."""
        data = self.events(0, limit=100000)["events"]
        sessions = {}
        for ev in data:
            sid = ev.get("session") or "?"
            s = sessions.setdefault(sid, {
                "session": sid, "events": 0, "tools": 0, "subagents_started": 0,
                "subagents_done": 0, "errors": 0, "first_ts": ev["ts"],
                "last_ts": ev["ts"], "last_activity": ""})
            s["events"] += 1
            s["last_ts"] = ev["ts"]
            if ev["event"] == "PostToolUse":
                s["tools"] += 1
                if ev.get("ok") is False:
                    s["errors"] += 1
            if ev["event"] == "PreToolUse" and ev.get("tool") in ("Agent", "Task"):
                s["subagents_started"] += 1
            if ev["event"] == "SubagentStop":
                s["subagents_done"] += 1
            label = ev.get("tool") or ev["event"]
            if ev.get("detail"):
                label += f": {ev['detail'][:80]}"
            s["last_activity"] = label
        now = time.time()
        out = sorted(sessions.values(), key=lambda s: -s["last_ts"])
        for s in out:
            s["active"] = (now - s["last_ts"]) < 120  # activity in last 2 min
        return {"runs": out[:40]}

    # -- files -------------------------------------------------------------
    def files(self):
        tops, tree = {}, []
        for p in sorted(self.root.rglob("*")):
            rel = p.relative_to(self.root)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            if p.is_file():
                top = rel.parts[0] if len(rel.parts) > 1 else "(root)"
                t = tops.setdefault(top, {"files": 0, "bytes": 0})
                t["files"] += 1
                t["bytes"] += p.stat().st_size
                if len(tree) < 800:
                    tree.append({"path": str(rel), "bytes": p.stat().st_size})
        return {"top_level": tops, "tree": tree}

    # -- usage / cost / latency -------------------------------------------
    def usage(self):
        proj_dir = Path.home() / ".claude" / "projects" / project_slug(self.root)
        totals = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
        by_model, latencies, sessions = {}, [], 0
        if proj_dir.exists():
            for f in sorted(proj_dir.glob("*.jsonl"),
                            key=lambda p: p.stat().st_mtime)[-30:]:
                sessions += 1
                prev_ts = None
                try:
                    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    continue
                for line in lines:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ts = rec.get("timestamp")
                    msg = rec.get("message") or {}
                    usage = msg.get("usage")
                    if rec.get("type") == "assistant" and usage:
                        model = msg.get("model", "unknown")
                        b = by_model.setdefault(model, dict(totals, calls=0, cost=0.0))
                        inp = usage.get("input_tokens", 0)
                        out = usage.get("output_tokens", 0)
                        cw = usage.get("cache_creation_input_tokens", 0)
                        cr = usage.get("cache_read_input_tokens", 0)
                        for k, v in (("input", inp), ("output", out),
                                     ("cache_write", cw), ("cache_read", cr)):
                            totals[k] += v
                            b[k] += v
                        pi, po, pw, pr = price_for(model)
                        b["cost"] += (inp * pi + out * po + cw * pw + cr * pr) / 1e6
                        b["calls"] += 1
                        if ts and prev_ts:
                            try:
                                from datetime import datetime
                                dt = (datetime.fromisoformat(ts.replace("Z", "+00:00"))
                                      - datetime.fromisoformat(prev_ts.replace("Z", "+00:00"))).total_seconds()
                                if 0 < dt < 600:
                                    latencies.append(dt)
                            except ValueError:
                                pass
                    if ts:
                        prev_ts = ts
        latencies.sort()
        def pct(p):
            return round(latencies[int(len(latencies) * p)], 2) if latencies else None
        total_cost = sum(m["cost"] for m in by_model.values())
        return {
            "transcripts_dir": str(proj_dir), "found": proj_dir.exists(),
            "sessions_scanned": sessions, "totals": totals,
            "by_model": by_model,
            "estimated_cost_usd": round(total_cost, 4),
            "latency_s": {"samples": len(latencies), "p50": pct(0.5),
                          "p90": pct(0.9), "max": latencies[-1] if latencies else None},
            "note": "Costs are estimates from dashboard/server.py PRICES; latency is approximated from transcript timestamp deltas.",
        }


class Handler(BaseHTTPRequestHandler):
    api: Api = None  # injected

    def log_message(self, *args):  # quiet
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                html = (HERE / "static" / "index.html").read_bytes()
                return self._send(200, html, "text/html; charset=utf-8")
            if u.path == "/api/overview":
                return self._send(200, self.api.overview())
            if u.path == "/api/agents":
                return self._send(200, self.api.agents())
            if u.path == "/api/events":
                offset = int(q.get("offset", ["0"])[0])
                return self._send(200, self.api.events(offset))
            if u.path == "/api/runs":
                return self._send(200, self.api.runs())
            if u.path == "/api/files":
                return self._send(200, self.api.files())
            if u.path == "/api/usage":
                return self._send(200, self.api.usage())
            return self._send(404, {"error": "not found"})
        except Exception as e:  # keep the dashboard alive on any API error
            return self._send(500, {"error": str(e)})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=4321)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    args = ap.parse_args()
    Handler.api = Api(Path(args.root).resolve())
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"The Agency dashboard: http://{args.host}:{args.port}  (root: {Handler.api.root})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
