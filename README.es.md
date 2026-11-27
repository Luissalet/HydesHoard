# Hyde's Hoard

[English](README.md)

## Qué es

Hyde es una aplicación local de navegador para probar un doble digital por escrito. Redacta respuestas con rasgos de escritura revisados de un archivo de demostración y permite a la persona titular comparar textos sintéticos en una evaluación a ciegas.

## Qué hace

- **Conversación escrita.** La persona titular activa las respuestas en el navegador y elige entre **Solo para mí** y **Terceros**. Hyde lee la ficha autorizada para ese público y la comprueba de nuevo antes de entregar la respuesta. Identifica las opiniones y las inferencias e incluye un aviso de doble digital en las respuestas para terceros.
- **Recuerdos con citas.** Las respuestas sobre recuerdos citan literalmente las pruebas autorizadas para ese público e incluyen sus referencias. Si faltan pruebas, Hyde dice que no lo recuerda.
- **Registro de actividad.** La persona titular puede consultar las respuestas entregadas, el público al que iban dirigidas, la revisión de la ficha y las referencias. El registro guarda la respuesta sin copiar la petición escrita ni la ficha completa.
- **Evaluación de estilo a ciegas.** Compara pares sintéticos A/B y puntúa muletillas, giros, ritmo, humor y registro. Puedes abstenerte en cada criterio. Al enviar la evaluación se revela qué texto era la referencia y cuál el del doble, con el recuento de puntuaciones y abstenciones de cada criterio.

## Límites

- Las conversaciones solo usan el archivo de demostración. Necesitan una credencial de la ficha con permiso para el público seleccionado y acceso al modelo común a través de Hoard Hub. El interruptor de conversación empieza apagado en cada arranque.
- Hyde entrega únicamente texto, en la aplicación o al agente que lo pidió.
- Las evaluaciones a ciegas usan pares sintéticos escritos de forma independiente. Se guardan en memoria y pueden hacerse con la conversación apagada. Las respuestas entregadas se añaden al registro de actividad.

## Arrancar

Abre **Hyde's Hoard** desde Hoard Hub. La dirección local predeterminada es `http://127.0.0.1:5254`.

Para desarrollar desde el código fuente con Python 3.11 o posterior:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\python -m hyde_hoard --no-browser
```

Indica en `HYDE_DORIAN_CREDENTIAL_FILE` una credencial JSON local con la dirección de bucle local (`url`) y el `token` del archivo de fichas. El permiso de demostración requiere `persona.owner.read` para **Solo para mí** o `persona.third_party.read` para **Terceros**. Hyde usa el modelo común a través de la dirección de bucle local `HOARD_HUB_URL`. Configura `HOARD_HUB_TOKEN_FILE` si ese servicio requiere una credencial del Hub.

La carpeta predeterminada de datos es `data/`. Usa `--port` y `--data-dir` para arrancar con otro puerto y otra carpeta.

## Conexión con Faustus y Hoard Hub

El manifiesto registra la aplicación como `hyde`. Su puente MCP por stdio, `mcp_server.py`, se conecta a una instancia en marcha mediante `HYDE_URL` y `HYDE_TOKEN_FILE` (normalmente `<data>/mcp-token`).

| Herramienta MCP | Uso |
| --- | --- |
| `hyde_status` | Consulta el interruptor y el alcance de demostración. |
| `hyde_reply` | Solicita una respuesta escrita con sus referencias. La respuesta entregada queda en el registro local. |
| `hyde_trial_demo` / `hyde_trial_create` | Abre una evaluación a ciegas con pares sintéticos incluidos en la aplicación o aportados por el agente y devuelve el token para deshacerla. |
| `hyde_trial_read` | Consulta la evaluación a ciegas o el resultado revelado tras el envío de las puntuaciones. |
| `hyde_trial_undo` | Descarta una evaluación con su token para deshacerla. |

La persona titular controla el interruptor, consulta la actividad y envía las puntuaciones en el navegador. Consulta los contratos para agentes en [FAUSTUS.md](FAUSTUS.md).

## Estructura del proyecto

- `hyde_hoard/` contiene la API, la conversación, el registro de actividad, las evaluaciones y la interfaz web.
- `faustus-plugin.json` es el manifiesto del plugin. `tests/` contiene datos sintéticos y comprobaciones.

## Licencia

[MIT](LICENSE). Consulta los [avisos de terceros](THIRD_PARTY_NOTICES.md).
