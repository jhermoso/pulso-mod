# pulso

Panel de coordinación para quien lleva varios proyectos con sesiones de Claude Code a la vez.

## Instalación

En el prompt de una sesión de terminal:

```
/plugin install pulso --marketplace jhermoso/pulso-mod
```

Responde `y` para añadir el marketplace y elige el ámbito (el de usuario sale primero). Desde un shell:

```
claude plugin install pulso --marketplace jhermoso/pulso-mod
```

En la app de escritorio, donde `/plugin` no funciona: pulsa + junto a la caja del prompt, luego Plugins, Add marketplace con `jhermoso/pulso-mod`, y después Add plugin.

Hace falta Python 3.9 o posterior para el harness (opción `python`).

## Cómo funciona

- **Datos.** `config.json` y `coordinacion.json` viven en la carpeta de datos (opción `carpetaDatos`, o la variable `PULSO_DATOS`). El harness escribe allí `medido.json`, `panel.json`, `resumen.json` y el buzón de informes; el mod sólo los lee.
- **Qué se configura** en `config.json`: `proyectos` (id, nombre, repo, `otrosCheckouts`, `subcarpeta`), `pulso` (el fichero versionado con lo hecho y lo que falta), `orquestadoras` (las sesiones que coordinan), `asignaciones` (sesiones concretas, por prefijo de id o por título, que cuentan para otro proyecto, para las orquestadoras o para ninguno; por id para sesiones concretas, porque los títulos se reutilizan), `guarda` (abajo), `formatoPulso` y `baremo` (niveles C1 a C5 y la familia de modelo que espera cada uno). `python harness/pulso.py validar --datos <carpeta>` comprueba ambos ficheros.
- **Orquestadoras.** El panel se abre solo y el temporizador mide en las sesiones orquestadoras. Se reconocen por su título; por la carpeta, sólo si la entrada no tiene título (en una misma carpeta trabajan varias sesiones; el `cwd` de una entrada con título sólo sirve hasta que la primera recogida la liga, y `validar` avisa de quitarlo). En una orquestadora nueva basta un `/pulso refrescar`: recoge y después la reconoce.
- **Guarda de versiones.** Cuando aparece en los transcripts un modelo nuevo o una versión menor nueva de Claude Code, el panel lo avisa en todas las orquestadoras.
  - `guarda` en `config.json`: `orquestadora` (título de la guardiana), `modo` (`lanzar` o `proponer`), `plantilla` (el documento que describe la investigación) y `enPrompt`. Si el título no existe, `validar` avisa y la guarda se queda en el aviso del panel.
  - La guardiana recibe la indicación en su prompt de sistema, al empezar hilo o al compactar. **Sólo actúa si el mod está cargado en esa sesión**; cargarlo es un ajuste de Claude Code que hace la persona.
  - **Una guardiana nueva con el mismo título hereda la guarda tras un `/pulso refrescar` (o una recarga) posterior a la recogida que la liga. El temporizador no vuelve a evaluar. La sección llega en la compactación o el hilo siguiente.**
  - Cuando la investigación está lanzada (o descartada), la guardiana llama a la herramienta `visto` (diferida; sólo en la conversación principal de la guardiana). La persona puede usar `/pulso visto` o `python harness/pulso.py visto --datos <carpeta>`.
- **Memoria.** Bajo la cabecera, una línea con la RAM libre, la memoria comprometida libre, el margen que queda para órdenes pesadas y las reservas vivas de la guarda de memoria (un hook de usuario aparte que pausa compilaciones y pruebas cuando falta memoria), cada una con la sesión que la tiene, su carpeta y cuándo caduca. La recogida mide la memoria y lee las reservas de la carpeta de la guarda (`~/.claude/guarda-memoria`, o la variable `GUARDA_MEMORIA_DIR`); sin guarda instalada, la línea lo dice.
- **Respaldo.** Una sesión que pidió un modelo y respondió con otro (`requestedModel` distinto de `message.model` en el transcript principal) sale como `respaldo` y no como `corto`. `respaldos: null` = no medido (caché anterior o CLI anterior a 2.1.295, que no escribe `requestedModel`).
- **Informes.** Las sesiones informan con la herramienta `mcp__pulso__informar`, o con `python harness/pulso.py informe --datos <carpeta>` y el JSON por la entrada estándar.
- **`vigilar`.** Donde el anfitrión no deja lanzar procesos (escritorio, SDK), deja corriendo `python harness/pulso.py vigilar --cada 300 --datos <carpeta>` en una terminal: mide igual y el panel relee los ficheros.
- **Sólo lectura.** El harness no hace `fetch`, ni `checkout`, ni escribe en los repositorios, ni usa la red.

## Licencia

GPL-2.0-or-later: GNU General Public License, versión 2 o (a tu elección) cualquier versión posterior. Texto en [LICENSE](LICENSE).
