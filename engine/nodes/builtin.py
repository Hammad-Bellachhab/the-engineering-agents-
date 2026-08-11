"""Built-in node catalog.

Naming follows n8n's mental model: triggers start a run, transform nodes shape
items, flow nodes branch/merge/pace, and integration nodes touch the outside
world (HTTP, shell, files, Agency agents). Every outside-world node classifies
its failures as retryable (transient) or not, so the executor's retry policy
only replays faults that can heal.
"""
import datetime
import json
import math
import pathlib
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from engine.errors import NodeError
from engine.nodes.base import NodeType, item, jsons, node_type

MAX_WAIT_SECONDS = 300


# --------------------------------------------------------------------------- triggers

@node_type("trigger.manual", inputs=(), trigger=True)
class ManualTrigger(NodeType):
    """Starts a run. Emits the run payload merged over the `payload` parameter."""

    def run(self, ctx):
        base = ctx.param("payload", {}) or {}
        base.update(ctx.workflow.get("payload") or {})
        return [item(base)]


@node_type("trigger.webhook", inputs=(), trigger=True)
class WebhookTrigger(NodeType):
    """Simulated webhook delivery: the run payload is the request body.

    `path` documents the production endpoint this stands in for. Remember the
    DDIA rule encoded here: webhooks arrive at-least-once, so `dedupe_key`
    (an expression over the payload) is exposed downstream for idempotency.
    """

    def run(self, ctx):
        payload = ctx.workflow.get("payload") or {}
        meta = {"webhook_path": ctx.param("path", "/hook"), "received_at": _now()}
        dedupe = ctx.param("dedupe_key", None, item=item(payload))
        if dedupe is not None:
            meta["dedupe_key"] = str(dedupe)
        return [item({**payload, "_webhook": meta})]


@node_type("trigger.schedule", inputs=(), trigger=True)
class ScheduleTrigger(NodeType):
    """Stand-in for a cron trigger; `cron` is documentation for the scheduler."""

    def run(self, ctx):
        return [item({"fired_at": _now(), "cron": ctx.param("cron", "* * * * *")})]


# --------------------------------------------------------------------------- transforms

@node_type("transform.set")
class SetNode(NodeType):
    """Per item: assign fields (`values`: {field: value-or-expression}).

    `keep_only: true` drops everything except the assigned fields.
    """

    def run(self, ctx):
        out = []
        for idx, it in enumerate(ctx.all_items() or [item({})]):
            values = ctx.param("values", {}, item=it, index=idx) or {}
            payload = {} if ctx.param("keep_only", False) else dict(it.get("json", {}))
            payload.update(values)
            out.append(item(payload))
        return out


@node_type("transform.code")
class CodeNode(NodeType):
    """Run a Python snippet over all items (n8n Code-node equivalent).

    The snippet sees `items` (list of payload dicts) plus json/re/math/datetime,
    and must assign `result` = list of payload dicts. Trusted-repo tool, not a
    sandbox — same trust model as n8n's Code node.
    """

    def run(self, ctx):
        code = ctx.spec.parameters.get("code", "")
        scope = {"items": jsons(ctx.all_items()), "result": None,
                 "json": json, "re": re, "math": math, "datetime": datetime}
        try:
            exec(code, scope)  # noqa: S102 — documented trusted-code node
        except Exception as exc:
            raise NodeError(f"code node raised {type(exc).__name__}: {exc}", retryable=False, cause=exc)
        result = scope.get("result")
        if result is None:
            raise NodeError("code node must assign `result` (a list of payload dicts)", retryable=False)
        if not isinstance(result, list) or not all(isinstance(p, dict) for p in result):
            raise NodeError("`result` must be a list of dicts", retryable=False)
        return [item(p) for p in result]


# --------------------------------------------------------------------------- flow

@node_type("flow.if", outputs=("true", "false"))
class IfNode(NodeType):
    """Route each item by a boolean `condition` expression."""

    def run(self, ctx):
        routed = {"true": [], "false": []}
        for idx, it in enumerate(ctx.all_items()):
            verdict = bool(ctx.param("condition", False, item=it, index=idx))
            routed["true" if verdict else "false"].append(it)
        return routed


@node_type("flow.switch", outputs=("default",))
class SwitchNode(NodeType):
    """Route each item by matching `expression` against `cases`.

    parameters: expression, cases: {"value": "port-name", ...}
    Ports are created on demand from `cases`; unmatched items go to `default`.
    """

    def run(self, ctx):
        cases = ctx.spec.parameters.get("cases", {}) or {}
        routed = {port: [] for port in list(cases.values()) + ["default"]}
        for idx, it in enumerate(ctx.all_items()):
            value = ctx.param("expression", None, item=it, index=idx)
            routed[cases.get(str(value), "default")].append(it)
        return routed

    @classmethod
    def ports_for(cls, spec):
        cases = spec.parameters.get("cases", {}) or {}
        seen = []
        for port in list(cases.values()) + ["default"]:
            if port not in seen:
                seen.append(port)
        return tuple(seen)


@node_type("flow.merge", inputs=("main",))
class MergeNode(NodeType):
    """Concatenate every incoming branch (n8n Merge, append mode)."""

    def run(self, ctx):
        return ctx.all_items()


@node_type("flow.wait")
class WaitNode(NodeType):
    """Pause the run (`seconds`, capped at 300). Items pass through untouched."""

    def run(self, ctx):
        seconds = min(float(ctx.param("seconds", 1)), MAX_WAIT_SECONDS)
        time.sleep(max(seconds, 0))
        return ctx.all_items()


@node_type("flow.noop")
class NoOpNode(NodeType):
    """Pass items through — useful as a junction or a named checkpoint."""

    def run(self, ctx):
        return ctx.all_items()


# --------------------------------------------------------------------------- integrations

@node_type("http.request")
class HttpRequestNode(NodeType):
    """HTTP call via urllib. 5xx/429/network faults are retryable; 4xx is not.

    parameters: url, method=GET, headers={}, query={}, body (dict → JSON),
    timeout=30, fail_on_error=true (false: emit the error response as an item).
    """

    def run(self, ctx):
        out = []
        for idx, it in enumerate(ctx.all_items() or [item({})]):
            p = ctx.params(item=it, index=idx)
            url = p.get("url")
            if not url:
                raise NodeError("http.request needs a `url` parameter", retryable=False)
            if p.get("query"):
                sep = "&" if "?" in url else "?"
                url = url + sep + urllib.parse.urlencode(p["query"])
            body = p.get("body")
            data = json.dumps(body).encode() if body is not None else None
            headers = {"User-Agent": "agency-engine/1.0", **(p.get("headers") or {})}
            if data is not None and not any(h.lower() == "content-type" for h in headers):
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers,
                                         method=(p.get("method") or "GET").upper())
            try:
                with urllib.request.urlopen(req, timeout=float(p.get("timeout", 30))) as resp:
                    out.append(item(_http_payload(resp.status, dict(resp.headers), resp.read())))
            except urllib.error.HTTPError as exc:
                payload = _http_payload(exc.code, dict(exc.headers or {}), exc.read())
                if exc.code >= 500 or exc.code == 429:
                    raise NodeError(f"HTTP {exc.code} from {url}", retryable=True, cause=exc)
                if p.get("fail_on_error", True):
                    raise NodeError(f"HTTP {exc.code} from {url}", retryable=False, cause=exc)
                out.append(item(payload))
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise NodeError(f"network error calling {url}: {exc}", retryable=True, cause=exc)
        return out


@node_type("execute.command")
class ExecuteCommandNode(NodeType):
    """Run a shell command; emits {stdout, stderr, exit_code, command}.

    parameters: command (string, may use expressions), cwd (default repo root),
    timeout=120, fail_on_nonzero=true.
    """

    def run(self, ctx):
        out = []
        for idx, it in enumerate(ctx.all_items() or [item({})]):
            command = ctx.param("command", None, item=it, index=idx)
            if not command:
                raise NodeError("execute.command needs a `command` parameter", retryable=False)
            cwd = ctx.param("cwd", None, item=it, index=idx) or str(ctx.root)
            try:
                proc = subprocess.run(command, shell=True, cwd=cwd, capture_output=True,
                                      text=True, timeout=float(ctx.param("timeout", 120)))
            except subprocess.TimeoutExpired as exc:
                raise NodeError(f"command timed out: {command}", retryable=True, cause=exc)
            payload = {"command": command, "exit_code": proc.returncode,
                       "stdout": proc.stdout.strip(), "stderr": proc.stderr.strip()}
            if proc.returncode != 0 and ctx.param("fail_on_nonzero", True):
                raise NodeError(f"command exited {proc.returncode}: {command}\n{proc.stderr.strip()[-500:]}",
                                retryable=False)
            out.append(item(payload))
        return out


@node_type("file.write")
class FileWriteNode(NodeType):
    """Write `content` to `path` (append=false, mkdirs=true). Emits {path, bytes}."""

    def run(self, ctx):
        out = []
        for idx, it in enumerate(ctx.all_items() or [item({})]):
            p = ctx.params(item=it, index=idx)
            if not p.get("path"):
                raise NodeError("file.write needs a `path` parameter", retryable=False)
            path = pathlib.Path(p["path"]) if str(p["path"]).startswith("/") else ctx.root / p["path"]
            content = p.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, indent=2, ensure_ascii=False)
            if p.get("mkdirs", True):
                path.parent.mkdir(parents=True, exist_ok=True)
            mode = "a" if p.get("append") else "w"
            with open(path, mode, encoding="utf-8") as fh:
                fh.write(content)
            out.append(item({"path": str(path), "bytes": len(content.encode())}))
        return out


@node_type("file.read")
class FileReadNode(NodeType):
    """Read `path`; `parse_json=true` decodes it. Emits {path, content}."""

    def run(self, ctx):
        out = []
        for idx, it in enumerate(ctx.all_items() or [item({})]):
            p = ctx.params(item=it, index=idx)
            if not p.get("path"):
                raise NodeError("file.read needs a `path` parameter", retryable=False)
            path = pathlib.Path(p["path"]) if str(p["path"]).startswith("/") else ctx.root / p["path"]
            try:
                text = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                raise NodeError(f"file not found: {path}", retryable=False)
            content = json.loads(text) if p.get("parse_json") else text
            out.append(item({"path": str(path), "content": content}))
        return out


@node_type("agency.dispatch")
class AgencyDispatchNode(NodeType):
    """Dispatch a task to an Agency roster agent.

    parameters:
      agent  — roster slug (validated against roster/manifest.json)
      task   — the brief (expressions welcome)
      mode   — "brief" (default): write a dispatch brief to logs/dispatch/ for a
               human or Claude Code session to pick up;
               "cli": run the task through `claude -p` non-interactively.
      timeout — cli mode only, seconds (default 600)
    """

    def run(self, ctx):
        manifest_path = ctx.root / "roster" / "manifest.json"
        agents = {}
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            agents = {a["slug"]: a for a in manifest.get("agents", [])}
        out = []
        for idx, it in enumerate(ctx.all_items() or [item({})]):
            slug = ctx.param("agent", None, item=it, index=idx)
            task = ctx.param("task", "", item=it, index=idx)
            if not slug:
                raise NodeError("agency.dispatch needs an `agent` parameter", retryable=False)
            if agents and slug not in agents:
                raise NodeError(f"unknown agent slug '{slug}' — check docs/AGENTS.md", retryable=False)
            info = agents.get(slug, {})
            mode = ctx.param("mode", "brief", item=it, index=idx)
            if mode == "cli":
                out.append(item(self._dispatch_cli(ctx, it, idx, slug, task)))
            else:
                out.append(item(self._write_brief(ctx, slug, info, task)))
        return out

    def _write_brief(self, ctx, slug, info, task):
        briefs = ctx.root / "logs" / "dispatch"
        briefs.mkdir(parents=True, exist_ok=True)
        path = briefs / f"{time.strftime('%Y%m%d-%H%M%S')}-{ctx.run_id[:8]}-{slug}.md"
        lines = [f"# Dispatch brief — {info.get('emoji', '🤖')} {info.get('name', slug)} (`{slug}`)",
                 "", f"- workflow: {ctx.workflow.get('name')}", f"- run: {ctx.run_id}",
                 f"- created: {_now()}", ""]
        if info.get("specialty"):
            lines += [f"**Specialty:** {info['specialty']}", ""]
        lines += ["## Task", "", str(task), ""]
        path.write_text("\n".join(lines), encoding="utf-8")
        return {"agent": slug, "mode": "brief", "brief_path": str(path)}

    def _dispatch_cli(self, ctx, it, idx, slug, task):
        if not shutil.which("claude"):
            raise NodeError("`claude` CLI not found on PATH — use mode: brief instead", retryable=False)
        prompt = f"Use the {slug} subagent for this task and report its result:\n\n{task}"
        try:
            proc = subprocess.run(["claude", "-p", prompt], capture_output=True, text=True,
                                  cwd=str(ctx.root), timeout=float(ctx.param("timeout", 600, item=it, index=idx)))
        except subprocess.TimeoutExpired as exc:
            raise NodeError(f"claude CLI timed out dispatching '{slug}'", retryable=True, cause=exc)
        if proc.returncode != 0:
            raise NodeError(f"claude CLI exited {proc.returncode}: {proc.stderr.strip()[-500:]}", retryable=True)
        return {"agent": slug, "mode": "cli", "response": proc.stdout.strip()}


def _http_payload(status, headers, raw):
    text = raw.decode("utf-8", errors="replace") if raw else ""
    payload = {"status": status, "headers": {k.lower(): v for k, v in headers.items()}, "body": text}
    ctype = payload["headers"].get("content-type", "")
    if "json" in ctype and text:
        try:
            payload["json"] = json.loads(text)
        except json.JSONDecodeError:
            pass
    return payload


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
