# agent-rounds

Paquetes APM personales, independientes del harness agéntico:

| paquete | qué hace |
|---------|----------|
| [`packages/ticket-rounds`](packages/ticket-rounds/SKILL.md) | cola de tickets: el dev elige, subagentes resuelven en slots paralelos, la revisión converge antes de que mire un humano, notifica por tier de riesgo y cierra el ticket tras el merge |
| [`packages/pr-review`](packages/pr-review/SKILL.md) | revisión local por rondas pinneadas a un rango: hunters, gates, panel de 3 votantes, caps por severidad, tope de rondas, `tally.py` |
| [`packages/spec-plan`](packages/spec-plan/SKILL.md) | schema de OpenSpec: specs de comportamiento en el repo, plan y seguimiento en el tracker; `spec_check.py` |

`ticket-rounds` usa los otros dos: instalarlo los trae. Requiere OpenSpec CLI >= 2.1.

## Instalar

Cada paquete se publica con un tag `<paquete>_v<versión>` (por ejemplo
`ticket-rounds_v0.2.0`, `pr-review_v0.2.0`, `spec-plan_v0.2.0`). Los tres
salen juntos y con la misma versión; el
[CHANGELOG](CHANGELOG.md) dice qué cambió en cada uno.

```sh
apm install stevearagonsite/agent-rounds/packages/ticket-rounds#ticket-rounds_v0.2.0   # trae pr-review y spec-plan
apm install stevearagonsite/agent-rounds/packages/pr-review#pr-review_v0.2.0           # solo la revisión
```

Desde un checkout local (desarrollo):

```sh
apm install <ruta>/packages/ticket-rounds --target claude,codex,copilot
```

## Primer uso

En la raíz del repo donde vas a trabajar (`<skills>` es la carpeta donde
APM dejó las skills, por ejemplo `.claude/skills`):

1. Instalá `ticket-rounds` (ver arriba). Necesitás OpenSpec: o está en el
   `PATH`, o exportás `OPENSPEC_BIN="npx -y @fission-ai/openspec@2.4.1"`
   en cada sesión.
2. Tracker: si es Linear, Jira, GitHub Issues o Trello, usá su adaptador.
   Si no, copiá `<skills>/ticket-rounds/references/trackers/_template.md` a
   `.ticket-rounds/extensions/trackers/<nombre>.md` y completalo.
3. Escribí la config mínima en `.ticket-rounds/config.json`:
   `{"tracker": {"adapter": "<nombre>"}}`. Los estados, las ramas y los
   topes tienen defaults
   ([config.md](packages/ticket-rounds/references/config.md)).
   `notify` y `system1` van solo en tu config personal
   (`~/.config/ticket-rounds/config.json`), nunca en la del repo.
4. Corré `python3 <skills>/ticket-rounds/scripts/preflight.py`. La primera
   vez instala el schema de OpenSpec en `openspec/`.
5. Si el repo trae comandos o un adaptador propio, preflight falla en
   `repo-trust`. Leé lo que lista
   `python3 <skills>/ticket-rounds/scripts/settings.py trust --show` y,
   en tu terminal, aprobalo con `settings.py trust` (sin `--show`).
   Aprobar es aceptar que ese código corra en tu máquina.
6. Hacé commit de `.ticket-rounds/config.json`, `.ticket-rounds/extensions/`
   y `openspec/` en la rama base. Los worktrees salen de `origin/<base>`:
   sin ese commit no ven la config.
7. Pedile al agente que trabaje la cola. Empieza con
   `python3 <skills>/ticket-rounds/scripts/journal.py resume`, te muestra
   tus tickets listos y espera a que elijas. Después sigue
   [workflow.md](packages/ticket-rounds/references/workflow.md) hasta el PR.
   Lo aprobás y mergeás vos; después el agente cierra el ticket.

Un ticket chico de punta a punta son unos 70 comandos del agente. La
mayoría (los del tracker, el journal y tally) son cortos y no necesitan
que intervengas.

## Configurar

Capas: defaults del paquete < `.ticket-rounds/config.json` del repo <
`~/.config/ticket-rounds/config.json` del dev. Ver
[config.md](packages/ticket-rounds/references/config.md). Nada de claves,
hosts ni rutas absolutas: los secretos van por nombre de variable de entorno.

## Tests

```sh
python3 -m unittest discover -s tests
OPENSPEC_BIN=$(command -v openspec) python3 -m unittest discover -s tests   # + integración con OpenSpec real
```

Requiere Python 3.9 o posterior (solo stdlib; probado de 3.9 a 3.15) y `git`. En Windows,
`python3` suele ser `py -3`; los comandos que un ajuste define corren con `sh` (Git Bash).
