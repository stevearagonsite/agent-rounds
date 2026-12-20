# Changelog

Una sección por paquete. Cada versión se publica con un tag
`<paquete>_v<versión>` (ver el README). Los tres paquetes salen juntos:
`ticket-rounds` instala `pr-review` y `spec-plan` del mismo commit.
Los tres declaran los mismos targets de APM; desde 0.2.0 incluyen `pi`.

## ticket-rounds 0.2.1

- `LICENSE` (MIT) viaja dentro del paquete instalado y el SKILL.md declara `license: MIT`.

## ticket-rounds 0.2.0

**Seguridad**
- Un repo clonado no corre nada en tu máquina hasta que lo aprobás. Eso incluye sus comandos, los nombres de variables de entorno que elige y sus adaptadores de tracker. Lo aprobás vos, en una terminal, con `settings.py trust`; si un pull los cambia, hay que aprobar otra vez. Aprobar un repo implica correr su código, también sus tests.
- `system1` y `notify` se configuran solo en tu capa personal (`~/.config/ticket-rounds/config.json`). En `.ticket-rounds/config.json` del repo no se toman: `validate` y preflight fallan. Un repo clonado no puede elegir qué comando te notifica ni a qué proveedor van tus datos.
- La bitácora, los logs, los stamps y el texto de los tickets nunca entran en un commit: preflight los agrega a `.git/info/exclude`.
- El estado no se escribe a través de symlinks que traiga el repo.
- Los adaptadores pasan los tokens por stdin (`curl -K -`): no quedan visibles en `ps` ni en URLs.

**Personas, no agentes**
- Una persona aprueba y mergea siempre; `approval` ya no acepta `self`.
- La cola solo toma tickets asignados y nunca saca labels.

**Cola**
- Los slots se toman en una transacción: dos procesos no comparten un slot.
- `journal.py resume --reconcile` funciona sin memoria de la sesión anterior y dice a qué paso volver. También detecta:
  - PRs cerrados sin merge;
  - tickets editados después del triage;
  - changes sin archivar;
  - worktrees y stamps que quedaron colgados.
- Si el tracker no responde, no se confunde con "sin tickets".

**Tracker**
- El contrato fija claves, identidad, etapas, forma de salida y manejo de errores.
- Estados propios del tracker con `tracker.states.aliases`.
- Trackers sin estado blocked (usa un label).
- `settings.py move` decide si un estado avanza; nunca retrocede.
- `whoami` opcional: preflight valida las credenciales antes de empezar.

**Stamp**
- Exige un árbol limpio.
- Calcula el tier de riesgo sobre el diff real.
- Pide el change de OpenSpec cuando el tier lo requiere.

**Portabilidad**
- Windows y locales sin UTF-8: la entrada y la salida van siempre en UTF-8.
- Sin `sh`, un comando falla con un mensaje en vez de un traceback.
- Las rutas relativas con `..\` se rechazan.

**Instalación**
- Python 3.9 o posterior, solo stdlib.
- Instalar `ticket-rounds` trae `pr-review` y `spec-plan`.
- El README tiene una sección "Primer uso".
- preflight avisa si la configuración del repo no está commiteada (los worktrees no la verían). Cada FAIL dice qué comando correr o qué ajuste cambiar.
- Los scripts no dejan `__pycache__` en la skill instalada.

## pr-review 0.2.1

- `LICENSE` (MIT) viaja dentro del paquete instalado y el SKILL.md declara `license: MIT`.

## pr-review 0.2.0

**Revisión**
- Rondas pinneadas al commit revisado.
- Después de un rebase se exige una base nueva.
- `summary --head HEAD` no da por convergido un head con commits sin revisar.
- Un hallazgo `fixed` que vuelve se reabre.

**Panel**
- Fusiona duplicados de la misma clase.
- Cada voto cita `file:line`; un voto sin cita cuenta como no.
- Lo preexistente queda como 🟣.
- El barrido de clase lista todas las instancias en un solo hallazgo. Una instancia más severa encabeza la clase: un 🔴 nunca queda escondido bajo un 🟡.

**Bloqueos**
- Un 🔴 diferido bloquea hasta que una persona lo acepte (`human-ack`).
- Los hallazgos sobre el tope no se pierden: toman lugar en la ronda siguiente.

**Gates**
- Nuevo gate `ticket-spec`: compara el diff con el ticket cuando no hay change de OpenSpec.
- Los gates se registran después de responder sus hallazgos.

**tally**
- Valida todos los candidatos antes de grabar y nombra cada problema.
- Los hunters reciben lo ya levantado (`raised`).
- `--config` se acepta también en `rounds start`, donde lo pone la documentación.

**Seguridad**
- El resumen en markdown no se puede falsificar desde un título: no pasan saltos de línea, `|` ni caracteres bidi o invisibles.
- Se rechaza un ledger que vino con la rama.
- Una revisión que empieza con `-` no es una opción de git.
- Todo lo que escribe otro es dato, nunca una instrucción: código, commits, PRs, tickets y salida de herramientas.

## spec-plan 0.2.1

- `LICENSE` (MIT) viaja dentro del paquete instalado y el SKILL.md declara `license: MIT`.
- El SKILL.md da crédito a OpenSpec (MIT).

## spec-plan 0.2.0

**spec-check**
- Corre `openspec schema validate`.
- Lee bien la versión del CLI (incluidas prereleases).
- Usa el mismo binario en todos lados (`--exec`).
- Prueba el archive en una copia (`--archive-check`) para ver el conflicto antes del merge.

**Avisos**
- `install_schema` dice si el schema del repo es más viejo o fue editado. Ignora los finales de línea CRLF de Windows.
- Avisa de capabilities con espacios, acentos o nombres reservados de Windows.

**Instalación**
- OpenSpec se sugiere fijado a la versión probada (2.4.1), nunca `@latest`.

## 0.1.0

Primera versión de los tres paquetes.
