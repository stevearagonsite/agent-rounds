# agent-rounds

Paquetes APM personales, independientes del harness agéntico:

| paquete | qué hace |
|---------|----------|
| [`packages/ticket-rounds`](packages/ticket-rounds/SKILL.md) | cola de tickets: el dev elige, subagentes resuelven en slots paralelos, la revisión converge antes de que mire un humano, notifica por tier de riesgo y cierra el ticket tras el merge |
| [`packages/pr-review`](packages/pr-review/SKILL.md) | revisión local por rondas pinneadas a un rango: hunters, gates, panel de 3 votantes, caps por severidad, tope de rondas, `tally.py` |
| [`packages/spec-plan`](packages/spec-plan/SKILL.md) | schema de OpenSpec: specs de comportamiento en el repo, plan y seguimiento en el tracker; `spec_check.py` |

`ticket-rounds` necesita los otros dos instalados al lado y OpenSpec CLI >= 2.1.

## Instalar (desarrollo, path local)

```sh
apm install <ruta>/packages/spec-plan <ruta>/packages/pr-review <ruta>/packages/ticket-rounds --target claude,codex,copilot
```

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
