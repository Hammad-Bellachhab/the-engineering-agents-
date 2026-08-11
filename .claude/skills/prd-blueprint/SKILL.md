---
name: prd-blueprint
description: Spec-first project planning with a dependency-mapped set of PRDs (Work Packages), skeleton first, spec before code — same method as prd-kit (github.com/ImadRifai/prd-kit), but self-contained (no Claude Code plugin required) and rendered as an interactive dark-navy "blueprint" roadmap (neon-blue nodes, amber critical path, dependency arrows) instead of prd-kit's default map.html theme. Use this skill whenever the user wants to plan a project as Work Packages / PRDs, break a project into a dependency graph, generate or regenerate a project roadmap/status map, ask "qué está listo para empezar / qué bloquea qué / cuál es el camino crítico", or mentions PRD Kit, WP-NN, skeleton PRD, or a blueprint-style roadmap. Also trigger when the user asks to add a new Work Package, fill in a skeleton PRD, or get a status report of an existing prd-blueprint project.
---

# PRD Blueprint

Planificación spec-first de proyectos como un grafo de dependencias de PRDs ("Work Packages"), con el método de `prd-kit` (skeleton primero, spec justo antes de construir) pero sin depender del marketplace de plugins de Claude Code, y renderizado como un roadmap "blueprint" (fondo azul marino oscuro, nodos con borde neón, camino crítico en ámbar) igual al estilo de referencia del usuario.

Fuente del método: https://github.com/ImadRifai/prd-kit (créditos: Imad Rifai, MIT). Esta skill reimplementa el flujo con generación local (Python, sin dependencias externas) y un tema visual distinto.

## Cuándo usar cada archivo

| Necesitas | Lee / ejecuta |
|---|---|
| Reglas de oro y ciclo de vida de un WP/PRD | `references/METHODOLOGY.md` |
| Plantilla de PRD esqueleto (fase de setup) | `templates/PRD-SKELETON.md` |
| Plantilla de PRD completo (fase de fill) | `templates/PRD-TEMPLATE.md` |
| Generar `map.html` + `ROADMAP.md` desde los PRDs | `scripts/generate_map.py` |
| Referencia de campos de frontmatter válidos | `references/FRONTMATTER.md` |

No cargues `references/METHODOLOGY.md` completo si solo vas a generar el mapa — basta con conocer los campos de frontmatter (`references/FRONTMATTER.md`).

## Flujo de trabajo

Esta skill no usa slash commands (no hay marketplace de plugins fuera de Claude Code). Los mismos cuatro pasos de `prd-kit` se ejecutan como conversación normal:

### 1. Setup — descomponer el proyecto (una vez)

Cuando el usuario pida planificar un proyecto nuevo:

1. Entrevístalo: alcance, fases/hitos, qué es "greenfield" vs código ya existente. Si hay repo existente, léelo primero (no preguntes lo que el código ya responde).
2. Descompón el proyecto en Work Packages (WP). Un WP = una unidad de trabajo entregable por sí sola. Nombra dependencias explícitas entre WPs (`depends_on`).
3. Escribe un PRD **esqueleto** por WP en `docs/prds/WP-NN-slug.md` usando `templates/PRD-SKELETON.md`. Frontmatter obligatorio: `id`, `title`, `status: skeleton`, `size`, `depends_on`, `owner`, `external`, `tasks_done: 0`, `tasks_total` (estimado).
4. Ejecuta `scripts/generate_map.py` (ver sección Generar mapa) para producir `docs/prds/map.html` y `docs/prds/ROADMAP.md`.
5. Enseña, no solo entregues: explica el porqué de las dependencias antes de que el usuario las apruebe.

No escribas los 10 WPs con el mismo nivel de detalle que un PRD completo — eso es el paso 2, y se hace de uno en uno, justo antes de construir cada WP (regla "spec before code", no "spec before everything").

### 2. Fill — detallar un WP antes de construirlo

Cuando el usuario pida detallar/especificar un WP (`fill WP-NN`):

1. Lee el PRD esqueleto correspondiente y **todos** los PRDs de los que depende (deben estar en `status: done` — regla "review built WPs first": si una dependencia no está terminada, avisa antes de continuar).
2. Investiga el repo real antes de preguntar — solo pregunta lo que el código no puede responder.
3. Guía la entrevista de spec exigiendo, para cada regla de negocio: notación + pseudocódigo + casos numéricos concretos. Si una regla no tiene un caso numérico, no está decidida todavía.
4. Todo criterio de aceptación debe cerrar con un test verificable.
5. Alcance excluido explícitamente debe nombrar a qué WP futuro pertenece (esto es lo que evita el scope creep).
6. Reescribe el archivo usando `templates/PRD-TEMPLATE.md`, cambia `status: specified`.

### 3. Construcción → cierre

Cuando el usuario reporte que terminó de construir un WP: actualiza su frontmatter (`status: building` → `status: done`, `tasks_done`/`tasks_total` reales) y regenera el mapa (paso 4). No marques `done` sin que el usuario lo confirme explícitamente.

### 4. Generar / regenerar el mapa

Ejecuta:

```bash
python3 scripts/generate_map.py --prds-dir docs/prds --out-dir docs/prds
```

Esto lee el frontmatter de cada `docs/prds/WP-*.md`, calcula capas de build (topológico), el camino crítico (cadena más pesada por `size`), y regenera **sin editar a mano**:

- `docs/prds/map.html` — mapa interactivo autocontenido, tema blueprint (ver `assets/theme_reference.png` en el proyecto del usuario si necesitas recordar la paleta exacta).
- `docs/prds/ROADMAP.md` — grafo Mermaid + tabla de estado, para quien no abre el HTML.

El mapa nunca se edita a mano — si algo está mal, corrige el frontmatter del PRD y regenera.

### 5. Status — reporte de solo lectura

Cuando el usuario pregunte "qué está listo / qué está bloqueado / cuál es el camino crítico": ejecuta `scripts/generate_map.py --status-only` (imprime tabla en terminal, no reescribe archivos) o lee `docs/prds/ROADMAP.md` si ya existe y está actualizado.

## Reglas de oro (resumen — detalle completo en references/METHODOLOGY.md)

1. Verificable: todo cierra con criterio de aceptación + test.
2. Funcional antes que técnico: lógica de negocio como notación + pseudocódigo + casos numéricos, dentro del PRD.
3. No preguntes lo que puedes leer: investiga el repo primero.
4. Revisa los WPs construidos primero: las specs se escriben contra código real, no contra suposiciones.
5. Detente y enseña: los conceptos de dominio se explican antes de que el usuario los firme.
6. El alcance excluido nombra su WP destino.

## Estilo visual "blueprint" (diferencia frente a prd-kit original)

El HTML generado usa la paleta oscura tipo plano técnico que el usuario proporcionó como referencia:

- Fondo casi negro azulado (`#0a0e17`), tipografía monoespaciada.
- Nodo **done**: borde azul sólido (`#3d6fd6`), punto de estado azul relleno.
- Nodo **building/specified** (in progress): borde azul brillante con glow (`#4d8fff`), punto de estado azul con halo.
- Nodo **skeleton** (planned): caja atenuada, borde gris (`#2a2f3d`), texto gris, sin glow.
- Nodo en **camino crítico**: overlay de borde ámbar/naranja con glow, independiente del color de estado.
- Dependencia **external**: borde discontinuo.
- Flechas SVG curvas entre capas; clic en un nodo resalta sus prerequisitos (aguas arriba) y lo que desbloquea (aguas abajo), igual que el comportamiento descrito en el subtítulo "Click any phase to see its prerequisites and what it unlocks downstream."

No cambies esta paleta salvo que el usuario lo pida explícitamente — es el punto de diferenciación frente al tema por defecto de prd-kit.
