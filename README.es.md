# Hyde's Hoard

[English](README.md)

## Qué es

Hyde es una aplicación local de navegador para probar un doble digital por escrito y de viva voz. Redacta respuestas con rasgos de escritura revisados de un archivo de demostración y permite a la persona titular comparar textos sintéticos en una evaluación a ciegas. El selector de idioma cambia la interfaz y el idioma de las respuestas y el dictado entre castellano e inglés.

## Qué hace

- **Conversación.** La persona titular activa las respuestas en el navegador y elige entre **Solo para mí** y **Terceros**. Cada público tiene su propia vista de conversación. **Tipo de respuesta** ofrece los modos automático, respuesta, recuerdo, opinión e inferencia. Si falla el envío, la caja recupera el borrador o lo muestra por separado. Hyde lee la ficha autorizada para el público elegido y la comprueba de nuevo antes de entregar la respuesta. Identifica las opiniones y las inferencias e incluye un aviso de doble digital en las respuestas para terceros.
- **Dictado y lectura en voz alta.** Escribe o pulsa **Dictar con el micrófono** y termina la grabación para transcribirla en la caja del mensaje. En **Fin del dictado** puedes mantener el cierre manual o elegir 1,2 o 2,4 segundos de silencio. El navegador mide el nivel del micrófono y espera a detectar sonido sostenido antes de contar la pausa. Si hay ruido o hablas muy bajo, puedes terminar la grabación a mano. El dictado funciona con el doble activo, aunque la lectura esté desactivada. Hyde envía la transcripción automáticamente si la caja sigue vacía, el público y el idioma no han cambiado y el texto cabe. Ante un HTTP 503 con `transcription_retry`, Hyde avisa y reintenta la misma grabación una vez si el doble sigue activo. Si no puede transcribirla, puedes volver a dictar o escribir. Activa **Leer respuestas en voz alta** para oír las respuestas a medida que se genera el audio. **Parar voz** corta la reproducción. Hyde recuerda el ajuste y el perfil elegido.
- **Cadencia de la voz.** En **Configurar perfil de voz**, pulsa **Importar cadencia de Dorian…** y elige el JSON de ritmo. Hyde muestra las palabras por minuto medidas, la velocidad de lectura y la pausa entre frases. La cadencia solo se aplica al audio de las respuestas. **Quitar cadencia** recupera el ritmo natural de la voz elegida.
- **Aviso y acuse.** En un turno con voz en el navegador, la voz de serie puede leer el aviso de doble digital mientras Hyde prepara una respuesta para terceros. En **Solo para mí**, Hyde puede decir «Un momento» al recibir la pregunta. Puedes desactivar ese acuse en **Configurar perfil de voz**.
- **Recuerdos con citas.** Hyde relaciona las preguntas en lenguaje natural con los recuerdos documentados y puede presentarse con hasta tres extractos. Las respuestas sobre recuerdos citan literalmente las pruebas autorizadas para ese público, incluidas las declaraciones que la persona titular comparte con terceros. Las referencias se consultan en **Citas de recuerdos**. Si faltan pruebas, Hyde dice que no lo recuerda.
- **Tareas lingüísticas.** Pide a Hyde que conjugue, traduzca, corrija, resuma o defina un texto. Para adaptar un recuerdo, indica cuál quieres recuperar y qué quieres hacer con él. Con «Escribe un texto breve sobre lo que recuerdas de aquella excursión», Hyde busca primero el recuerdo en el archivo. La respuesta identifica el texto adaptado y cita el extracto original. Si no encuentra el recuerdo, dice que no lo recuerda. También puedes pedirle una frase de ejemplo en primera persona para decirla tú.
- **Registro de actividad.** La persona titular puede consultar las respuestas entregadas, el público al que iban dirigidas, la revisión de la ficha, las referencias y los tiempos por etapa. El registro guarda la respuesta sin copiar la petición escrita ni la ficha completa.
- **Evaluación de estilo a ciegas.** Abre **Ensayo de estilo** y pulsa **Iniciar ensayo demo** para comparar parejas sintéticas A/B. Puntúa muletillas, giros, ritmo, humor y registro. Puedes abstenerte en cada criterio o en toda la pareja si reconoces la autoría. Al enviar la evaluación se revela qué texto era la referencia y cuál el del doble, con el recuento de puntuaciones y abstenciones de cada criterio.
- **Juicios de estilo para Dorian's Hoard.** Desde una ficha del reflejo, Dorian envía `compare_style_pair`: los extractos literales de la persona titular y dos respuestas por referencia. Hyde lee las dos respuestas (los elementos de Dorian y los archivos de Atlas del envío a través de la ruta de familia de Dorian), pregunta al modelo común cuál se acerca más a los extractos (`left`, `right` o `tie`, con un motivo breve), guarda el juicio como archivo JSON en el proyecto de Atlas del envío y devuelve un recibo con esa revisión exacta del archivo, la elección, el motivo y la huella del archivo. Responde `pending` al momento y trabaja en segundo plano; `family_delivery_get` devuelve el mismo recibo para la misma clave de envío, también tras un reinicio.

### Guiones

**Guiones** (`/#scripts`) prepara lo que vas a decir ante la cámara. Pega un texto, abre un documento (TXT, Markdown, HTML, PDF, DOCX, ODT, RTF, EPUB o PPTX) o recíbelo de otra aplicación: las notas de una presentación, un capítulo, una página guardada. Los títulos son apartados y lo que va entre corchetes es una indicación que no se dice. Cada párrafo lleva el instante en el que empieza, con tu ritmo medido en las tomas o 150 palabras por minuto, y el panel dice cuánto falta o cuánto sobra para la duración que quieres.

**Ensayar** abre un teleprompter junto al objetivo. Con **Sigue mi voz**, el texto avanza con lo que dices: puedes saltarte un párrafo, volver atrás o improvisar, y encuentra el sitio. Con **A ritmo fijo** avanza solo. Espacio empieza y pausa, las flechas cambian de frase, y se puede ampliar la letra o reflejar el texto para un cristal. La cámara solo se enseña. No se graba ni la imagen ni el sonido; Boltagon reconoce cada frase y Hyde guarda las palabras y las medidas en este equipo.

Un fichero soltado en la página de Guiones se abre como guion, y E empieza a ensayar el que está a la vista.

Al terminar, el guion enseña qué frases dijiste igual, cuáles con otras palabras, cuáles saltaste y cuáles repetiste, con el ritmo, las pausas, las muletillas y lo que duró cada apartado frente a lo previsto. **Usar lo que dije** cambia una frase del guion por la que te salió. Los cambios se deshacen.

Un agente puede leer un guion y las medidas de sus ensayos, pero no las palabras que se oyeron, y proponer una versión más corta: cada cambio aparece en su párrafo para conservarlo o descartarlo.

### Estudio de voz y gestos

**Estudio** (`/#studio`) graba tu voz y tu cara en sesiones cortas y guiadas: lecturas, diálogos, una entrevista o gestos en silencio. Con tus tomas puedes elegir la referencia de la voz, corregir lo que entendió el dictado, ajustar la entonación de una palabra y, en un ordenador preparado para ello, entrenar a Boltagon y los gestos del avatar con tus propios ejemplos. Una revisión entrenada solo sustituye a la anterior si acierta más en ejemplos guardados aparte. Las grabaciones se quedan en este ordenador.

Los pasos, los umbrales y los ajustes están en [docs/FEATURES.es.md](docs/FEATURES.es.md).

### Sincronizar los labios

En una conversación propia, activa la voz y marca **Sincronizar labios**. Si no está funcionando el motor de avatar, Hyde dibuja un retrato animado en el navegador. No requiere una foto ni otra GPU. Para ajustar también el ritmo, importa el perfil de cadencia exportado desde Dorian.

Boltagon estima doce posiciones de boca a partir de los fonemas y los silencios del audio. El retrato sigue el reloj de reproducción, incluidas las pausas. Con Ditto en modo adaptativo, las marcas ayudan a elegir fotogramas de contacto labial cuando hay que saltarse imágenes. El movimiento de la foto sigue dependiendo del modelo. Si faltan marcas, la voz sigue sonando.

## Límites

- Las conversaciones solo usan el archivo de demostración. Necesitan una credencial de la ficha con permiso para el público seleccionado y acceso al modelo común a través del Hub local. El interruptor de conversación empieza apagado en cada arranque. **Terceros** prepara una respuesta para ese público dentro de Hyde. Compartirla queda a cargo de la persona titular.
- Con la lectura en la voz de serie, las respuestas para terceros incluyen un aviso hablado de doble digital. La versión actual restringe los perfiles autorizados a **Solo para mí** por los requisitos de marca de agua verificable y metadatos de origen sintético para terceros. Las respuestas escritas siguen disponibles si falla la voz.
- Las evaluaciones a ciegas usan pares sintéticos escritos de forma independiente. Se guardan en memoria y pueden hacerse con la conversación apagada. El registro de respuestas entregadas es de solo adición.
- Ningún elemento tiene dirección propia. El manifiesto no declara `x-family.open` y la aplicación no monta «Relacionado en la familia» ni «Enlaces de la familia»: las conversaciones usan el archivo de demostración, las evaluaciones a ciegas viven en memoria hasta que termina el proceso y el registro de respuestas es un registro de auditoría, así que no hay ningún elemento guardado que otra aplicación pueda abrir o sobre el que preguntar. Una URI `hoard://hyde/...` abre la portada. Los juicios de estilo viven en Atlas (`hoard://atlas/file/...`) y en la ficha de Dorian; Hyde solo guarda sus recibos en `<data_dir>/style-pairs.sqlite3`.
- Los juicios de estilo no necesitan preparación. Para un envío de Dorian, Hyde lee las respuestas y los archivos de Atlas y guarda su juicio a través de la ruta de familia de Dorian en local (`POST /family/comparisons/call`), que solo responde por las referencias y el proyecto de ese envío y apunta cada llamada en la auditoría de agentes de Dorian. No hace falta ninguna concesión de Dorian ni ser miembro del proyecto de Atlas. Hyde encuentra a Dorian a través del Hub (por defecto `http://127.0.0.1:8741`; `HYDE_DORIAN_URL` lo cambia). Si Dorian no responde, el recibo falla con `dorian_unavailable` y se puede reintentar.

## Arrancar

Abre **Hyde's Hoard** desde el Hub local. La dirección local predeterminada es `http://127.0.0.1:5254`.

Arranca el archivo de demostración desde el Hub local y pulsa **Preparar la demostración** en Hyde. Puedes activar el doble antes o después de preparar la ficha. Si la preparación acaba correctamente y el doble está activo, Hyde reintenta el turno pendiente. Para revocar el permiso gestionado y deshacer los ajustes de acceso que Hyde aún puede atribuir a su preparación, abre **Ajustes de demostración** y pulsa **Deshacer la preparación de la demostración**. Los ejemplos sintéticos se conservan en el archivo.

Necesita Python 3.11 o posterior:

Windows:

```powershell
git clone https://github.com/Luissalet/HydesHoard.git
cd HydesHoard
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\python -m hyde_hoard   # http://127.0.0.1:5254
```

Linux y macOS:

```sh
git clone https://github.com/Luissalet/HydesHoard.git
cd HydesHoard
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m hyde_hoard   # http://127.0.0.1:5254
```

La preparación usa `HYDE_DORIAN_DEMO_URL`, que apunta por defecto a `http://127.0.0.1:18743`. Hyde guarda la credencial que crea en `<data_dir>/dorian-credential.json` y comprueba su caducidad al usarla. Hyde puede renovarla si el archivo de demostración sigue autorizando el acceso. En desarrollo y pruebas se puede indicar `HYDE_DORIAN_CREDENTIAL_FILE` con una `url` de bucle local y un `token`. Ese fichero tiene prioridad cuando existe. Sus permisos quedan a cargo de quien lo configuró. La concesión requiere `persona.owner.read` para **Solo para mí** y `persona.third_party.read` para **Terceros**.

Hyde usa el modelo común a través del Hub local y se autentica con la credencial de la propia aplicación. Configura `HOARD_HUB_URL` si el Hub usa otra dirección local. Si el fichero de credencial de demostración configurado no existe, Hyde avisa y permite preparar la demostración desde la página.

La voz y el dictado usan el servicio local configurado en `CYRANO_URL`, que apunta por defecto a `http://127.0.0.1:5253`. En una instalación nueva, la lectura empieza desactivada y el perfil seleccionado es **Voz → Por defecto**. Hyde guarda ambos ajustes.

Para usar **Mi voz**, autoriza la aplicación `hyde` al crear el perfil y exporta su permiso en JSON. Abre **Configurar perfil de voz**, pulsa **Importar archivo…** y elige el fichero (hasta 64 KiB). Hyde encuentra el permiso para `hyde` y lo guarda sin mostrar la clave. También puedes pegar el permiso y pulsar **Guardar perfil** o configurar un fichero de permiso en el servidor con `HYDE_VOICE_PROFILE_GRANT_FILE`. Cuando el permiso esté disponible, elige **Mi voz**. Si el perfil deja de estar disponible antes de que Hyde reenvíe el primer bloque PCM, Hyde avisa y puede usar la voz por defecto en esa respuesta. Si ya ha reenviado algún bloque PCM, avisa de la interrupción y cierra ese flujo de audio. El siguiente turno puede usar la voz por defecto.

El comando sirve Hyde en la dirección local. Ábrela en el navegador. La carpeta predeterminada de datos es `data/`, junto al paquete `hyde_hoard/`. Configura `HYDE_PORT` y `HYDE_DATA_DIR` para cambiar los valores predeterminados o indica `--port` y `--data-dir` al arrancar para sustituirlos.

## Conexión para agentes

El manifiesto registra la aplicación como `hyde`. Su puente MCP por stdio, `mcp_server.py`, se conecta a una instancia que ya está en marcha. Configura `HYDE_URL` para apuntar el puente a una instancia concreta. Por defecto utiliza la dirección de bucle local con `HYDE_PORT` o el puerto 5254. El servidor y el puente admiten `HYDE_TOKEN_FILE` para la credencial de la aplicación, que por defecto está en `<data_dir>/mcp-token`. El puente también admite `HYDE_TOKEN`, que tiene prioridad sobre el ajuste del fichero. Si usas otra carpeta de datos, indícasela al puente con `HYDE_DATA_DIR` o configura el fichero de credencial de forma explícita.

| Herramienta MCP | Uso |
| --- | --- |
| `hyde_status` | Consulta el interruptor, el estado de la preparación y la disponibilidad de voz. |
| `hyde_studio_status` / `hyde_studio_guide` | Consulta la cobertura agregada y propone un ejercicio sin activar dispositivos ni leer grabaciones. |
| `hyde_reply` | Solicita una respuesta escrita con referencias y voz en directo opcional. El texto entregado queda en el registro local. |
| `hyde_voice_cancel` | Cancela una locución con el token para deshacerla. |
| `hyde_trial_demo` / `hyde_trial_create` | Abre una evaluación a ciegas con pares sintéticos incluidos en la aplicación o aportados por el agente y devuelve el token para deshacerla. |
| `hyde_trial_read` | Consulta la evaluación a ciegas o el resultado revelado tras el envío de las puntuaciones. |
| `hyde_trial_undo` | Descarta una evaluación con su token para deshacerla. |
| `compare_style_pair` | Recibe la comparación de estilo de Dorian (sobre `v`, `request_id`, `flow_id`, `origin`, `scope`, `project`, `payload` con `prompt`, `examples` y `variants`). Devuelve un recibo pendiente, hecho o fallido. |
| `script_create` / `script_list` / `script_get` | Guarda un texto o un documento como guion, busca guiones y lee uno por bloques con sus tiempos y las medidas de sus ensayos. |
| `script_edit` / `script_export` | Cambia un guion por bloques, con deshacer, o lo devuelve como Markdown o texto. |
| `proposal_open` / `proposal_ready` / `proposal_decide` | Propone cambios en un guion para que la persona conserve o descarte cada uno. |
| `family_delivery_get` | Consulta el recibo de una comparación de estilo por `request_id`; `missing` si la clave no existe. |

Para integrar por HTTP, usa `GET /api/health` para comprobar que la aplicación responde, `GET /api/agent/tools` para consultar el catálogo y `POST /api/agent/call` con la credencial de la aplicación como bearer para invocar una herramienta. La persona titular controla el interruptor, consulta la actividad y envía las puntuaciones en el navegador. Consulta el [contrato para agentes](FAUSTUS.md).

## Estructura del proyecto

- `hyde_hoard/` contiene la API, la conversación, el registro de actividad, las evaluaciones y la interfaz web.
- `faustus-plugin.json` es el manifiesto del plugin. `tests/` contiene datos sintéticos y comprobaciones.

## Licencia

[MIT](LICENSE). Consulta los [avisos de terceros](THIRD_PARTY_NOTICES.md).

## Panel opcional del avatar

Con un motor de avatar configurado, **Solo para mí** lo muestra junto a la conversación, moviéndose con la voz. Si el vídeo llega tarde o el motor falla, la respuesta se escribe y se oye igual. Los ajustes `HYDE_AVATAR_*` y el relevo externo están en [docs/FEATURES.es.md](docs/FEATURES.es.md#panel-opcional-del-avatar).
