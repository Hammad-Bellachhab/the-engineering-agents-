# Frontmatter de un PRD (Work Package)

Cada archivo `docs/prds/WP-NN-slug.md` empieza con este bloque YAML. Es la única fuente de verdad: el mapa y el status se derivan de aquí, nunca se editan a mano.

```yaml
---
id: WP-03                 # obligatorio. Formato WP-NN, dos dígitos, único.
title: Deep Learning Core  # obligatorio. Nombre corto del WP.
status: skeleton           # obligatorio. Uno de: skeleton | specified | building | done
size: M                    # obligatorio. Uno de: XS | S | M | L | XL (peso para el camino crítico)
depends_on: [WP-02]        # obligatorio. Lista de ids de los que depende. [] si es raíz.
owner: hammad               # opcional. Quién lo ejecuta.
external: false             # opcional. true si depende de un bloqueador externo (dibuja borde discontinuo).
tasks_done: 0                # opcional. Progreso, ej. 13 de 13 tareas.
tasks_total: 13
issue: null                  # opcional. Referencia a un tracker externo (Linear, Jira, GitHub Issues).
subtitle: null                # opcional. Línea secundaria bajo el título, ej. "Deep dive".
---
```

## Reglas de validación que aplica `generate_map.py`

- `id` debe ser único en todo `docs/prds/`. Si hay duplicados, el script aborta y lista los archivos en conflicto.
- Todo id listado en `depends_on` debe existir como otro PRD. Si no existe, se marca como **dependencia rota** en el status report (no rompe la generación del HTML, pero se reporta).
- El grafo debe ser acíclico. Si hay un ciclo, el script aborta y muestra la cadena del ciclo.
- `size` determina el peso en el cálculo de camino crítico: `XS=1, S=2, M=3, L=5, XL=8`.
- Bucket visual derivado de `status`:
  - `done` → completo (azul sólido)
  - `building` o `specified` → en progreso (azul con glow)
  - `skeleton` → planeado (gris atenuado)
- `external: true` → borde discontinuo, se reporta aparte en "bloqueado desde fuera" en el status report.
