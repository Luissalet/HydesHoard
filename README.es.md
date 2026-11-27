# hyde

Doble digital por escrito con fichas por audiencia y ensayo ciego de estilo. Funciona en este equipo. El nombre visible se toma de `faustus-plugin.json`. [English](README.md)

## Conversación

La persona activa el doble desde el navegador. Cada turno lee la ficha permitida para **Solo para mí** o **Terceros** del archivo de demostración. El modelo local usa el estilo revisado. Las opiniones y las inferencias se identifican. Los recuerdos llevan citas literales de la herramienta de evocación o la respuesta «No lo recuerdo». La aplicación añade el aviso de doble digital en cada respuesta a terceros.

El registro local guarda la respuesta entregada, su audiencia, revisión de ficha y referencias. El mensaje de entrada y las copias de la ficha quedan fuera del registro.

## Ensayo ciego

Abre un paquete sintético A/B y valora cada pareja en cinco dimensiones. Puedes abstenerte por dimensión o por pareja si reconoces la autoría. La aplicación revela qué muestra era la de referencia después de enviar la valoración. Cada dimensión muestra puntuación, votos y abstenciones.

## Uso local

Con las dependencias del proyecto disponibles, ejecuta `python -m hyde_hoard`. La aplicación escucha en loopback en el puerto 5254. Usa `--port` y `--data-dir` para una instancia aislada.

Configura `HYDE_DORIAN_CREDENTIAL_FILE` con una credencial JSON local que tenga `url` y `token`. El permiso se concede sobre el archivo de demostración y el ámbito de audiencia correspondiente. La aplicación comprueba el ámbito antes de leer cada ficha. El modelo se pide al servicio común en `HOARD_HUB_URL`, también en loopback. Si el servicio requiere un token, indica `HOARD_HUB_TOKEN_FILE`.

El manifiesto describe el puente MCP stdio. Conéctalo a una instancia ya arrancada mediante `HYDE_URL` y `HYDE_TOKEN_FILE`. Consulta [herramientas y contratos](FAUSTUS.md).

## Estructura

`hyde_hoard/` incluye API, conversación, ensayo y pantallas. `hyde_hoard/hoard_link/` lleva el transporte y el tema comunes. `tests/` usa fichas sintéticas. Licencia en [LICENSE](LICENSE).
