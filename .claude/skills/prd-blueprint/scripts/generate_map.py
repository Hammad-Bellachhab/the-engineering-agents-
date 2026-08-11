#!/usr/bin/env python3
"""
generate_map.py — Genera map.html (tema blueprint) y ROADMAP.md desde PRDs.

Sin dependencias externas (no requiere PyYAML). Lee docs/prds/WP-*.md,
parsea el frontmatter, calcula capas de build (orden topológico) y el
camino crítico (cadena de mayor peso por `size`), y escribe:

  - <out-dir>/map.html      mapa interactivo, tema blueprint
  - <out-dir>/ROADMAP.md    grafo Mermaid + tabla de estado

Uso:
    python3 generate_map.py --prds-dir docs/prds --out-dir docs/prds
    python3 generate_map.py --prds-dir docs/prds --status-only
"""

import argparse
import re
import sys
from pathlib import Path

SIZE_WEIGHT = {"XS": 1, "S": 2, "M": 3, "L": 5, "XL": 8}
STATUS_BUCKET = {
    "done": "complete",
    "building": "in_progress",
    "specified": "in_progress",
    "skeleton": "planned",
}

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def parse_frontmatter(text: str) -> dict:
    m = FRONTMATTER_RE.match(text)
    if not m:
        return {}
    raw = m.group(1)
    data = {}
    lines = raw.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.strip().startswith("#"):
            i += 1
            continue
        if ":" not in line:
            i += 1
            continue
        key, _, val = line.partition(":")
        key = key.strip()
        val = val.strip()
        # inline list: [a, b, c]
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            data[key] = [v.strip().strip("'\"") for v in inner.split(",") if v.strip()] if inner else []
            i += 1
            continue
        # block list on following lines: "- item"
        if val == "" and i + 1 < len(lines) and lines[i + 1].strip().startswith("- "):
            items = []
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("- "):
                items.append(lines[j].strip()[2:].strip().strip("'\""))
                j += 1
            data[key] = items
            i = j
            continue
        # strip quotes / null / bool / int
        val = val.strip("'\"")
        if val.lower() == "null" or val == "":
            data[key] = None
        elif val.lower() in ("true", "false"):
            data[key] = val.lower() == "true"
        elif re.fullmatch(r"-?\d+", val):
            data[key] = int(val)
        else:
            data[key] = val
        i += 1
    return data


def load_prds(prds_dir: Path) -> dict:
    prds = {}
    files = sorted(prds_dir.glob("WP-*.md"))
    if not files:
        print(f"ERROR: no se encontraron archivos WP-*.md en {prds_dir}", file=sys.stderr)
        sys.exit(1)
    for f in files:
        text = f.read_text(encoding="utf-8")
        fm = parse_frontmatter(text)
        if "id" not in fm:
            print(f"ERROR: {f} no tiene 'id' en el frontmatter", file=sys.stderr)
            sys.exit(1)
        fm.setdefault("depends_on", [])
        fm.setdefault("status", "skeleton")
        fm.setdefault("size", "M")
        fm.setdefault("external", False)
        fm.setdefault("tasks_done", 0)
        fm.setdefault("tasks_total", 0)
        fm["_file"] = f.name
        if fm["id"] in prds:
            print(f"ERROR: id duplicado '{fm['id']}' en {f} y {prds[fm['id']]['_file']}", file=sys.stderr)
            sys.exit(1)
        prds[fm["id"]] = fm
    return prds


def validate_and_compute(prds: dict):
    broken_deps = []
    for wp_id, wp in prds.items():
        for dep in wp["depends_on"]:
            if dep not in prds:
                broken_deps.append((wp_id, dep))

    # ciclo (DFS)
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {k: WHITE for k in prds}
    stack_path = []

    def dfs(u):
        color[u] = GRAY
        stack_path.append(u)
        for dep in prds[u]["depends_on"]:
            if dep not in prds:
                continue
            if color[dep] == GRAY:
                cycle = stack_path[stack_path.index(dep):] + [dep]
                print(f"ERROR: ciclo de dependencias detectado: {' -> '.join(cycle)}", file=sys.stderr)
                sys.exit(1)
            elif color[dep] == WHITE:
                dfs(dep)
        stack_path.pop()
        color[u] = BLACK

    for wp_id in prds:
        if color[wp_id] == WHITE:
            dfs(wp_id)

    # capas: layer(u) = 0 si no depende de nada, si no 1+max(layer(dep))
    layer = {}

    def get_layer(u):
        if u in layer:
            return layer[u]
        deps = [d for d in prds[u]["depends_on"] if d in prds]
        layer[u] = 0 if not deps else 1 + max(get_layer(d) for d in deps)
        return layer[u]

    for wp_id in prds:
        get_layer(wp_id)

    # camino crítico: longest weighted path (DP sobre DAG)
    weight = {k: SIZE_WEIGHT.get(prds[k]["size"], 3) for k in prds}
    best_cost = {}
    best_pred = {}

    def dp(u):
        if u in best_cost:
            return best_cost[u]
        deps = [d for d in prds[u]["depends_on"] if d in prds]
        if not deps:
            best_cost[u] = weight[u]
            best_pred[u] = None
            return best_cost[u]
        best_dep = max(deps, key=lambda d: dp(d))
        best_cost[u] = weight[u] + best_cost[best_dep]
        best_pred[u] = best_dep
        return best_cost[u]

    for wp_id in prds:
        dp(wp_id)

    end_node = max(prds, key=lambda k: best_cost[k])
    critical_path = set()
    cur = end_node
    while cur is not None:
        critical_path.add(cur)
        cur = best_pred[cur]

    # ready = todas las dependencias en 'done', y este WP no está en 'done'
    ready = []
    blocked = []
    for wp_id, wp in prds.items():
        if wp["status"] == "done":
            continue
        deps_done = all(prds[d]["status"] == "done" for d in wp["depends_on"] if d in prds)
        if deps_done and wp["status"] != "building":
            ready.append(wp_id)
        elif not deps_done:
            blocked.append(wp_id)

    return {
        "layer": layer,
        "critical_path": critical_path,
        "broken_deps": broken_deps,
        "ready": ready,
        "blocked": blocked,
    }


# ---------------------------------------------------------------------------
# HTML — tema blueprint
# ---------------------------------------------------------------------------

HTML_TEMPLATE = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>ROADMAP</title>
<style>
:root {
  --bg: #080b14;
  --bg-panel: #0d1220;
  --grid-line: #131a2b;
  --border-dim: #262c3d;
  --text-dim: #545c72;
  --blue: #4d7fff;
  --blue-bright: #6fa0ff;
  --blue-glow: rgba(77,127,255,0.55);
  --amber: #ff9d42;
  --amber-glow: rgba(255,157,66,0.6);
  --text: #c9d4f0;
  --mono: 'JetBrains Mono', 'SFMono-Regular', Consolas, monospace;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background:
    linear-gradient(var(--grid-line) 1px, transparent 1px) 0 0 / 40px 40px,
    linear-gradient(90deg, var(--grid-line) 1px, transparent 1px) 0 0 / 40px 40px,
    var(--bg);
  color: var(--text);
  font-family: var(--mono);
  min-height: 100vh;
  padding: 48px 24px 96px;
}
h1.title {
  text-align: center;
  font-size: 30px;
  letter-spacing: 6px;
  color: var(--blue-bright);
  text-shadow: 0 0 18px var(--blue-glow);
  margin: 0 0 10px;
}
p.subtitle {
  text-align: center;
  color: #7d88a6;
  font-family: Georgia, 'Times New Roman', serif;
  font-style: italic;
  font-size: 14px;
  max-width: 480px;
  margin: 0 auto 22px;
  line-height: 1.5;
}
.legend {
  display: flex;
  justify-content: center;
  align-items: center;
  font-size: 11px;
  color: #8b93ab;
  margin-bottom: 44px;
  flex-wrap: wrap;
}
.legend > * { margin: 0 11px; }
.legend .dot { display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:6px; vertical-align:middle; }
.dot.complete { background: var(--blue); box-shadow: 0 0 6px var(--blue-glow); }
.dot.in_progress { background: var(--blue-bright); box-shadow: 0 0 8px var(--blue-glow); }
.dot.planned { background: #3a4258; }
button#clear-btn {
  background: var(--bg-panel);
  border: 1px solid var(--border-dim);
  color: #8b93ab;
  font-family: var(--mono);
  font-size: 11px;
  padding: 5px 12px;
  border-radius: 4px;
  cursor: pointer;
}
button#clear-btn:hover { border-color: var(--blue); color: var(--blue-bright); }

#canvas-wrap { position: relative; max-width: 1300px; margin: 0 auto; }
svg#edges { position: absolute; top: 0; left: 0; width: 100%; height: 100%; pointer-events: none; overflow: visible; }
.layer { display: flex; justify-content: center; gap: 24px; margin-bottom: 66px; flex-wrap: wrap; position: relative; z-index: 1; }

.node {
  width: 210px;
  background: var(--bg-panel);
  border: 1px solid var(--border-dim);
  border-radius: 6px;
  padding: 10px 12px 9px;
  cursor: pointer;
  transition: transform .15s ease, box-shadow .15s ease;
  position: relative;
}
.node:hover { transform: translateY(-2px); }
.node .id { font-size: 10px; color: #6a7290; font-weight: 700; }
.node .name { font-size: 12px; font-weight: 700; margin-top: 2px; letter-spacing: .3px; }
.node .subtitle { font-size: 9px; color: #6a7290; margin-top: 1px; font-style: italic; }
.node .frac { position: absolute; bottom: 8px; right: 11px; font-size: 10px; }

.node.complete { border-color: #345088; }
.node.complete .id { color: var(--blue-bright); }
.node.complete .frac { color: var(--blue-bright); }

.node.in_progress { border-color: var(--blue); box-shadow: 0 0 16px var(--blue-glow); }
.node.in_progress .id { color: var(--amber); }
.node.in_progress .frac { color: var(--blue-bright); }

.node.planned { opacity: .45; }
.node.planned .id, .node.planned .name, .node.planned .frac, .node.planned .subtitle { color: var(--text-dim); }

.node.critical::before {
  content: "";
  position: absolute; left: -1px; top: -1px; bottom: -1px; width: 3px;
  background: var(--amber); border-radius: 6px 0 0 6px;
  box-shadow: 0 0 8px var(--amber-glow);
}
.node.external { border-style: dashed; }

.node.dim-out { opacity: .18 !important; }
.node.highlight-pred { box-shadow: 0 0 14px rgba(255,157,66,.5); border-color: var(--amber); }
.node.highlight-succ { box-shadow: 0 0 14px var(--blue-glow); border-color: var(--blue-bright); }

#detail-panel {
  max-width: 640px;
  margin: 40px auto 0;
  background: var(--bg-panel);
  border: 1px solid var(--border-dim);
  border-radius: 6px;
  padding: 16px 20px;
  font-size: 12px;
  display: none;
}
#detail-panel h3 { margin: 0 0 8px; color: var(--blue-bright); font-size: 13px; }
#detail-panel .row { margin: 4px 0; color: #9aa4c0; }
#detail-panel .row b { color: var(--text); }
</style>
</head>
<body>
<h1 class="title">ROADMAP</h1>
<p class="subtitle">Click any phase to see its prerequisites and what it unlocks downstream.</p>
<div class="legend">
  <span><span class="dot complete"></span>Complete</span>
  <span><span class="dot in_progress"></span>In Progress</span>
  <span><span class="dot planned"></span>Planned</span>
  <button id="clear-btn">&times; Clear selection</button>
</div>

<div id="canvas-wrap">
  <svg id="edges">
    <defs>
      <marker id="arrow-blue" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
        <path d="M0,0 L6,3 L0,6 Z" fill="#4d7fff"></path>
      </marker>
      <marker id="arrow-amber" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
        <path d="M0,0 L6,3 L0,6 Z" fill="#ff9d42"></path>
      </marker>
      <marker id="arrow-dim" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
        <path d="M0,0 L6,3 L0,6 Z" fill="#3a4258"></path>
      </marker>
    </defs>
  </svg>
  {LAYERS_HTML}
</div>

<div id="detail-panel"></div>

<script>
const GRAPH = {GRAPH_JSON};

var nodes = document.querySelectorAll('.node');
var panel = document.getElementById('detail-panel');
var svg = document.getElementById('edges');

function q(sel) { return document.querySelector(sel); }

function drawEdges() {
  var old = svg.querySelectorAll('path.edge');
  for (var i = 0; i < old.length; i++) { old[i].parentNode.removeChild(old[i]); }
  var wrapRect = document.getElementById('canvas-wrap').getBoundingClientRect();
  var ids = Object.keys(GRAPH);
  for (var a = 0; a < ids.length; a++) {
    var id = ids[a];
    var info = GRAPH[id];
    var targetEl = q('.node[data-id="' + id + '"]');
    if (!targetEl) continue;
    var t = targetEl.getBoundingClientRect();
    var tx = t.left + t.width / 2 - wrapRect.left;
    var ty = t.top - wrapRect.top;
    for (var b = 0; b < info.deps.length; b++) {
      var depId = info.deps[b];
      var depInfo = GRAPH[depId];
      var sourceEl = q('.node[data-id="' + depId + '"]');
      if (!sourceEl || !depInfo) continue;
      var s = sourceEl.getBoundingClientRect();
      var sx = s.left + s.width / 2 - wrapRect.left;
      var sy = s.bottom - wrapRect.top;
      var midY = sy + (ty - sy) / 2;
      var bothCritical = info.critical && depInfo.critical;
      var isExternal = info.external;
      var stroke = bothCritical ? '#ff9d42' : '#3d5a9e';
      var marker = bothCritical ? 'url(#arrow-amber)' : 'url(#arrow-blue)';
      var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('class', 'edge');
      path.setAttribute('d', 'M ' + sx + ' ' + sy + ' C ' + sx + ' ' + midY + ', ' + tx + ' ' + midY + ', ' + tx + ' ' + (ty - 4));
      path.setAttribute('stroke', stroke);
      path.setAttribute('stroke-width', bothCritical ? '2' : '1.4');
      path.setAttribute('fill', 'none');
      path.setAttribute('marker-end', marker);
      path.setAttribute('opacity', '0.85');
      if (isExternal) path.setAttribute('stroke-dasharray', '4 4');
      svg.appendChild(path);
    }
  }
}

window.addEventListener('load', drawEdges);
window.addEventListener('resize', drawEdges);

function clearSelection() {
  for (var i = 0; i < nodes.length; i++) {
    nodes[i].classList.remove('dim-out', 'highlight-pred', 'highlight-succ');
  }
  panel.style.display = 'none';
}

document.getElementById('clear-btn').addEventListener('click', clearSelection);

for (var k = 0; k < nodes.length; k++) {
  nodes[k].addEventListener('click', function () {
    var id = this.dataset.id;
    var info = GRAPH[id];
    clearSelection();
    for (var i = 0; i < nodes.length; i++) {
      if (nodes[i].dataset.id !== id) nodes[i].classList.add('dim-out');
    }
    for (var i2 = 0; i2 < info.deps.length; i2++) {
      var el = q('.node[data-id="' + info.deps[i2] + '"]');
      if (el) { el.classList.remove('dim-out'); el.classList.add('highlight-pred'); }
    }
    for (var i3 = 0; i3 < info.unlocks.length; i3++) {
      var el2 = q('.node[data-id="' + info.unlocks[i3] + '"]');
      if (el2) { el2.classList.remove('dim-out'); el2.classList.add('highlight-succ'); }
    }
    panel.innerHTML =
      '<h3>' + id + ' — ' + info.title + '</h3>' +
      '<div class="row"><b>Estado:</b> ' + info.status + ' (' + info.tasks_done + '/' + info.tasks_total + ')</div>' +
      '<div class="row"><b>Prerequisitos:</b> ' + (info.deps.length ? info.deps.join(', ') : 'ninguno (raíz)') + '</div>' +
      '<div class="row"><b>Desbloquea:</b> ' + (info.unlocks.length ? info.unlocks.join(', ') : 'nada (hoja)') + '</div>' +
      '<div class="row"><b>Camino crítico:</b> ' + (info.critical ? 'sí' : 'no') + '</div>';
    panel.style.display = 'block';
  });
}
</script>
</body>
</html>
"""


def build_html(prds: dict, computed: dict) -> str:
    layer = computed["layer"]
    critical_path = computed["critical_path"]
    max_layer = max(layer.values()) if layer else 0

    unlocks = {k: [] for k in prds}
    for wp_id, wp in prds.items():
        for dep in wp["depends_on"]:
            if dep in unlocks:
                unlocks[dep].append(wp_id)

    graph_json = {}
    layers_html = []
    for L in range(max_layer + 1):
        ids_in_layer = sorted([k for k in prds if layer[k] == L])
        if not ids_in_layer:
            continue
        row = ['<div class="layer">']
        for wp_id in ids_in_layer:
            wp = prds[wp_id]
            bucket = STATUS_BUCKET.get(wp["status"], "planned")
            classes = ["node", bucket]
            if wp_id in critical_path:
                classes.append("critical")
            if wp.get("external"):
                classes.append("external")
            subtitle_html = f'<div class="subtitle">{wp["subtitle"]}</div>' if wp.get("subtitle") else ""
            row.append(
                f'<div class="{" ".join(classes)}" data-id="{wp_id}">'
                f'<div class="id">{wp_id.replace("WP-", "")}&nbsp;&nbsp;{wp["title"].upper()}</div>'
                f'<div class="name">{wp["title"]}</div>'
                f'{subtitle_html}'
                f'<div class="frac">{wp["tasks_done"]}/{wp["tasks_total"]}</div>'
                f'</div>'
            )
            graph_json[wp_id] = {
                "title": wp["title"],
                "status": wp["status"],
                "tasks_done": wp["tasks_done"],
                "tasks_total": wp["tasks_total"],
                "deps": wp["depends_on"],
                "unlocks": unlocks[wp_id],
                "critical": wp_id in critical_path,
                "external": bool(wp.get("external")),
            }
        row.append("</div>")
        layers_html.append("\n".join(row))

    import json
    html = HTML_TEMPLATE.replace("{LAYERS_HTML}", "\n".join(layers_html))
    html = html.replace("{GRAPH_JSON}", json.dumps(graph_json, ensure_ascii=False, indent=2))
    return html


def build_roadmap_md(prds: dict, computed: dict) -> str:
    lines = ["# ROADMAP", "", "> Generado por `generate_map.py`. No editar a mano — regenerar desde el frontmatter de los PRDs.", "", "```mermaid", "graph TD"]
    for wp_id, wp in prds.items():
        label = wp["title"].replace('"', "'")
        lines.append(f'  {wp_id}["{wp_id} — {label}"]')
    for wp_id, wp in prds.items():
        for dep in wp["depends_on"]:
            if dep in prds:
                lines.append(f"  {dep} --> {wp_id}")
    lines.append("```")
    lines.append("")
    lines.append("| ID | Título | Estado | Progreso | Tamaño | Depende de | Camino crítico |")
    lines.append("|---|---|---|---|---|---|---|")
    for wp_id in sorted(prds):
        wp = prds[wp_id]
        deps = ", ".join(wp["depends_on"]) if wp["depends_on"] else "—"
        crit = "sí" if wp_id in computed["critical_path"] else ""
        lines.append(
            f"| {wp_id} | {wp['title']} | {wp['status']} | {wp['tasks_done']}/{wp['tasks_total']} | {wp['size']} | {deps} | {crit} |"
        )
    if computed["broken_deps"]:
        lines.append("")
        lines.append("## Dependencias rotas")
        for wp_id, dep in computed["broken_deps"]:
            lines.append(f"- {wp_id} depende de `{dep}`, que no existe.")
    return "\n".join(lines) + "\n"


def print_status(prds: dict, computed: dict):
    print("READY (dependencias cumplidas, listo para fill/build):")
    for wp_id in computed["ready"]:
        print(f"  {wp_id}  {prds[wp_id]['title']}")
    print("\nBLOCKED (dependencias sin terminar):")
    for wp_id in computed["blocked"]:
        deps = [d for d in prds[wp_id]["depends_on"] if d in prds and prds[d]["status"] != "done"]
        print(f"  {wp_id}  {prds[wp_id]['title']}  <- espera a {', '.join(deps)}")
    print("\nCAMINO CRÍTICO:")
    print("  " + " -> ".join(sorted(computed["critical_path"], key=lambda k: computed["layer"][k])))
    if computed["broken_deps"]:
        print("\nDEPENDENCIAS ROTAS:")
        for wp_id, dep in computed["broken_deps"]:
            print(f"  {wp_id} -> {dep} (no existe)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prds-dir", default="docs/prds")
    ap.add_argument("--out-dir", default=None, help="default: mismo que --prds-dir")
    ap.add_argument("--status-only", action="store_true")
    args = ap.parse_args()

    prds_dir = Path(args.prds_dir)
    out_dir = Path(args.out_dir) if args.out_dir else prds_dir

    prds = load_prds(prds_dir)
    computed = validate_and_compute(prds)

    if args.status_only:
        print_status(prds, computed)
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    html = build_html(prds, computed)
    (out_dir / "map.html").write_text(html, encoding="utf-8")
    md = build_roadmap_md(prds, computed)
    (out_dir / "ROADMAP.md").write_text(md, encoding="utf-8")

    print(f"OK: {out_dir/'map.html'}")
    print(f"OK: {out_dir/'ROADMAP.md'}")
    print()
    print_status(prds, computed)


if __name__ == "__main__":
    main()
