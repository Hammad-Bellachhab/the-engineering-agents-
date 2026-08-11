# Metodología (adaptada de prd-kit — github.com/ImadRifai/prd-kit)

## El problema

Los proyectos asistidos por IA fallan de dos formas simétricas: construir sin spec (los detalles se "deciden" dentro del código y nadie los firmó) y especificar todo por adelantado (un documento de 40 páginas que es ficción a la segunda semana).

## La solución: skeleton primero, spec justo antes de construir

Se decide la **forma** de todo el proyecto una sola vez, barato — cada Work Package como un PRD esqueleto con dependencias explícitas — y el **detalle** un WP a la vez, justo antes de construirlo, cuando sus dependencias son código real y no promesas.

## Ciclo de vida de un WP

```
skeleton --fill--> specified --build--> building --criterios cumplidos--> done
```

## Ciclo diario

1. Status: ¿qué está listo para empezar? ¿qué está en el camino crítico?
2. Fill del siguiente WP (solo si sigue en skeleton).
3. Construir. status pasa de building a done.
4. Regenerar el mapa, commitear junto con el trabajo.

## Las seis reglas de oro

1. **Verificable** — todo cierra con un criterio de aceptación y un test.
2. **Funcional antes que técnico** — lógica de negocio como notación + pseudocódigo + casos numéricos, dentro del PRD. Si no está ahí, no se ha decidido.
3. **No preguntes lo que puedes leer** — se investiga el repo primero; solo se pregunta lo que el código y los docs no pueden responder.
4. **Revisa primero los WPs construidos** — las specs se escriben contra código real, no contra suposiciones.
5. **Detente y enseña** — los conceptos de dominio se explican antes de que el usuario los firme.
6. **El alcance excluido nombra su WP destino** — la regla que realmente frena el scope creep.

## FAQ

**¿Sustituye a mi tracker de proyecto?** No — se empareja con él. Los PRDs guardan la spec y la estructura de dependencias; el tracker guarda prioridades, asignaciones y estado día a día.

**¿Necesito toda la ceremonia para un proyecto de fin de semana?** No. Con menos de 4 WPs, escribe un solo PRD con `templates/PRD-TEMPLATE.md` y sáltate el resto.

**¿El mapa se edita a mano?** Nunca. Se regenera siempre desde el frontmatter con `scripts/generate_map.py`.
