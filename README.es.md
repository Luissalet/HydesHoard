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

Al terminar, el guion enseña qué frases dijiste igual, cuáles con otras palabras, cuáles saltaste y cuáles repetiste, con el ritmo, las pausas, las muletillas y lo que duró cada apartado frente a lo previsto. **Usar lo que dije** cambia una frase del guion por la que te salió. Los cambios se deshacen.

Un agente puede leer un guion y las medidas de sus ensayos, pero no las palabras que se oyeron, y proponer una versión más corta: cada cambio aparece en su párrafo para conservarlo o descartarlo.

### Estudio de voz y gestos

Abre **Estudio** o `/#studio`. Necesitas FFmpeg en el servidor y un navegador que grabe WebM. **Preparar cámara** abre una vista previa. **Empezar a grabar** inicia la guía y la cuenta atrás. El indicador rojo identifica cada grabación. La videollamada es un ensayo local con un guía de voz. Usa el texto de tu última respuesta para pedir una repregunta al modelo común. Si no responde, la guía continúa con preguntas locales. También puedes leer, contestar diálogos con distintas emociones y grabar gestos sin micrófono.

Con **Seguir por turnos**, la guía espera una pausa de 1,8 segundos después de detectar la voz o el fin manual. Cada turno dura hasta 24 segundos y los gestos duran 6. **Guardar y salir** conserva el último turno. Salir durante la grabación o dejar la pestaña en segundo plano descarta el fragmento en curso y cierra los dispositivos. Las tomas terminadas se guardan en la carpeta local de datos.

En **Mis tomas**, puedes revisar el vídeo junto al texto. El último botón del reproductor alterna entre los controles de Hyde y los del navegador. Despliega **Voz e imagen del avatar** para gestionar las referencias. Para probar una voz propia, confirma que es tu grabación y escucha la misma frase con ambas voces. Solo se activa la que elijas. Puedes restaurar la voz inicial. La adaptación opcional del ritmo usa la mediana de palabras por minuto de las tomas válidas del idioma de la respuesta. Tiene prioridad la cadencia importada. El motor local de avatar admite un fotograma o dos segundos de un gesto como referencia. Después de cambiarla, enciende el avatar en Conversación. Para combinar gestos en reposo, añade las tomas que prefieras. De cada emoción se usa una según la luz y el contraste. Estos ajustes adaptan las referencias y la reproducción sin entrenar los pesos del modelo. Las tomas no pasan al archivo de recuerdos.

Abre **Entrevista con Dorian** desde Estudio o entra en `/#interview`. La guía usa la cobertura de temas del archivo personal y las tomas recientes para proponer una situación o una elección. Puedes contestar con tus propias palabras, proponer una tercera opción o contar una anécdota. El modelo del Hub recibe la situación inicial, la última pregunta y tu respuesta en texto para seguir el hilo. Pulsa **Otra situación** antes de grabar, durante la pregunta o en la cuenta atrás para cambiar de tema sin cerrar la cámara. Si Dorian está apagado, propone preguntas locales. En **Mis tomas**, revisa el texto de la ficha y el tema, confirma que son tus palabras y pulsa **Proponer a Dorian**. Abre Dorian desde el Hub si está apagado. Solo la respuesta revisada, el tema y una referencia de procedencia se guardan como ficha privada pendiente de revisión en el archivo personal. La pregunta, el vídeo y el audio quedan fuera. Borrar la toma en Hyde conserva la ficha de Dorian. Conversación sigue usando la ficha de demostración.

En la entrevista, **Tema** alterna situaciones, películas vistas, series con episodios vistos, libros leídos y titulares de [El País](https://elpais.com/info/rss/) de las últimas 48 horas. Puedes elegir un tema fijo. **Otra pregunta** cambia la propuesta. La noticia muestra fecha y enlace antes de grabar. Si una fuente no responde, aparece una situación alternativa.

Las fuentes son opcionales. En el directorio privado de datos de Hyde, configura `interview-sources.json` con `news` como booleano y las entradas `watch` y `book` que quieras usar. Cada entrada contiene la referencia de proyecto `project` y el UUID del perfil `owner`. La conexión local requiere la CLI de Supabase autenticada con acceso de consulta a esos proyectos. Hyde lee títulos, fechas, favoritos, episodios vistos y puntuaciones de lectura. Guarda los resultados en memoria hasta seis horas y los titulares hasta quince minutos.

Con `"chat": true`, abre **Conversación → Solo para mí → Mi actividad** y activa el doble. Puedes preguntar por lo último que has visto, una nota de lectura, tus favoritos o una noticia. El modelo del Hub interpreta la consulta y recibe una selección de resultados para opinar o recomendar. La conversación indica la fuente y cuándo se consultó. **Actualizar** descarta los datos en memoria para la próxima consulta. Con el chat conectado, las fuentes se renuevan al consultarlas pasados cinco minutos. Las respuestas se conservan en el registro local. El archivo de demostración se elige por separado y es el único disponible para terceros y agentes.

En Windows, `HYDE_AVATAR_CPU_LIMIT` limita el proceso auxiliar del avatar con GPU al número indicado de procesadores lógicos disponibles y reduce su prioridad. Con este ajuste el arranque admite hasta seis minutos.

### Afinar la entonación

En **Estudio → Entonación** o `/#prosody`, elige una frase del avatar o genera una con **Mi voz**. Pulsa una palabra para destacar su fragmento en la onda. **Oír** reproduce el fragmento y avisa cuando el recorte es aproximado. Pulsa en la onda para desplazarte y elige 1×, 0,75× o 0,5× para escuchar la frase. Los tiradores sobre la onda delimitan el fragmento de escucha. Muévelos con el ratón o con las flechas del teclado. **Restablecer** recupera los límites de la palabra. **Otras frases** propone tres contextos. Cada frase generada permanece en el equipo y se puede borrar al retirar sus tomas asociadas. La frase sintética se guarda aparte de los ejemplos de aprendizaje.

Prepara la cámara e inicia la grabación. Lee la frase completa con tu entonación natural. La sesión termina al guardar una toma. En **Mis tomas**, ajusta el inicio y el fin de la palabra en las dos pistas. **Avatar y después yo** reproduce los fragmentos consecutivos. Guardar los recortes conserva ambos audios originales. La curva muestra el tono estimado en tramos con voz. Las barras indican el nivel del sonido en cada pista. La variación en semitonos compara las medianas de los primeros y últimos tercios con voz. Los límites iniciales son aproximados.

Confirma el dictado literal. Para probar una nueva referencia de voz se requiere una toma incluida de al menos tres segundos que coincida con el guion. Autoriza la referencia privada y escucha la frase generada con ella. Puedes activar esa referencia para la palabra marcada. Al usar **Mi voz** en una respuesta privada del navegador, la primera palabra con una preferencia del mismo idioma y perfil elige la referencia para toda la respuesta. Esta guía de síntesis es independiente del entrenamiento. La entonación puede variar. Desmarcar la preferencia, cambiar la corrección, excluir o borrar la toma retira la asociación.

Por MCP, `hyde_prosody_guide` propone ejercicios y `hyde_studio_status` devuelve recuentos. La API privada se describe en `FAUSTUS.md`.

### Medir el dictado con Boltagon

En **Mis tomas**, escucha una grabación con voz. En **Corregir dictado**, **Original de Boltagon** conserva lo que reconoció el motor. **Tu corrección** empieza con una copia editable del mismo texto. Escribe lo que dijiste y pulsa **Guardar corrección**. Si ya era exacto, puedes guardarlo sin cambios. **Recuperar original** vuelve a copiar el reconocimiento inicial al editor. En las lecturas también puedes consultar y copiar el guion. Al proponer una respuesta revisada a Dorian, su texto sirve de referencia si todavía no has guardado una para esa toma.

La tasa de error por palabra es el número mínimo de sustituciones, omisiones y palabras añadidas dividido entre las palabras de referencia. Se ignoran signos y mayúsculas y se conservan las tildes. Las flechas muestran el reconocimiento y la corrección. El símbolo ∅ representa una ausencia. Los porcentajes por idioma cuentan solo tomas revisadas. **Repetir con el mismo audio** compara el primer reconocimiento con el último intento sobre el mismo WAV. El resumen de repeticiones solo cuenta las tomas probadas de nuevo.

Selecciona las palabras que quieras guardar y pulsa **Añadir a Boltagon y usar en Hyde**. Esto añade términos a los ajustes generales de dictado de Boltagon y activa sus pistas en las próximas transcripciones de Hyde. El reconocedor recibe hasta 1000 caracteres de vocabulario, empezando por los últimos términos añadidos. Puedes desactivar las pistas en Hyde y eliminar términos en los ajustes de Boltagon. Borrar una toma elimina sus mediciones y conserva el vocabulario. Las pistas orientan al reconocedor sin reentrenar el modelo.

Si Boltagon no detectó voz, **Probar el audio completo con más volumen** usa una copia temporal sin recortar con hasta 9 dB de ganancia. Escucha el original y revisa la sugerencia antes de confirmarla. Esta prueba conserva el audio y el resultado inicial. No modifica la tasa de error por sí sola.

### Aprendizaje local de Boltagon

**Guardar corrección** añade al conjunto de ajuste el texto literal y el audio apto, incluso si ya era correcto. Enviar una ficha a Dorian por sí solo no autoriza el ajuste. Los gestos, el silencio, la saturación y los duplicados quedan fuera. Desmarca la casilla de una toma para excluirla. Corregir, excluir o borrar un ejemplo utilizado retira la revisión afectada. En **Aprendizaje**, **Pausar** interrumpe el trabajo y conserva los ajustes activos. **Volver a los modelos base** retira ambos ajustes y pausa la cola sin borrar las tomas.

La aplicación abierta espera 30 minutos de audio para dictado y 60 para el perfil vocal. Las siguientes rondas requieren 15 y 30 minutos adicionales respectivamente. Para voz se necesita una referencia autorizada y tomas con evaluación de voz de al menos tres segundos. Una partición reproducible por frase reserva en torno al 20 % para evaluación, con al menos cinco frases distintas de prueba y diez de aprendizaje. Solo se activa una revisión que mejore a la original y a la activa en las mismas muestras de prueba. El dictado cambia en la siguiente petición de Boltagon. El ajuste vocal conserva la referencia y personaliza el vector de hablante del perfil. Escucha el resultado para valorar el parecido.

Para habilitarlo en Windows configura fuera del repositorio `learning.json` en la carpeta de datos. Incluye `root` (directorio privado compartido con `BOLTAGON_LEARNING_DIR`), `devices` (lista de UUID de RTX 5060 Ti), `hub_token_file`, `python`, `worker` (training_worker.py), `whisper` (pesos Transformers), `baseline` (directorio CTranslate2), `qwen` y `profiles`. Usa rutas absolutas. La cola espera 90 segundos de disponibilidad, reserva 13 824 MiB por el Hub y limita el proceso a dos procesadores lógicos de baja prioridad. Excluye la GPU 0 y se interrumpe por presión del sistema, otra petición en cola o pérdida de reserva. No detiene otros motores. Si ambas tarjetas están reservadas, puedes apagar el avatar en Conversación. El estado agregado se consulta mediante `hyde_studio_status`. Solo el propietario controla `/api/studio/learning` y `/api/studio/learning/include`.

En **Mis tomas**, **Revisar pendientes** recorre las grabaciones con voz que esperan confirmación y los borradores de la sesión. Usa **Guardar y siguiente** o Ctrl+Enter desde el texto editable. El original de Boltagon sigue disponible. El avance solo ocurre después de guardar.

Con el aprendizaje de gestos configurado, el motor local requiere `HYDE_AVATAR_GPU` con un UUID de `devices`. Hyde solicita 8192 MiB al Hub y vincula la reserva al proceso. Si hay un ajuste pendiente sin otra tarjeta disponible, el avatar puede ceder su Aorus tras diez minutos de inactividad. Comprueba que su motor está libre y espera los 90 segundos de disponibilidad antes del ajuste. Iniciar una conversación o encender el avatar interrumpe el ajuste y solicita recuperar la tarjeta. El motor necesita volver a calentarse. Pausar la cola también devuelve la tarjeta al avatar. Apagar el motor cancela su retorno automático.

### Aprendizaje de gestos al hablar

En **Estudio → Aprendizaje**, **Gestos al hablar** muestra los minutos de vídeo con voz y el número de gestos silenciosos. Las grabaciones nuevas de al menos 1,5 segundos se inscriben al guardarse. La casilla **Usar este vídeo para aprender mis gestos** incorpora también grabaciones anteriores o excluye una toma. Esta selección es independiente de la corrección del dictado, el envío a Dorian y la reproducción en reposo. Al retirar una toma utilizada, Hyde retira su ajuste y descarta las mediciones de ese vídeo.

El primer ajuste pide cinco minutos de vídeo hablado y los siguientes dos minutos adicionales. Graba con una sola cara visible, luz uniforme y variedad de frases. Los gestos silenciosos ayudan a estimar qué movimientos aparecen juntos. El modelo temporal aprende a relacionar la intensidad, periodicidad y distribución de frecuencias de la voz con la orientación de la cabeza y los cambios de expresión. El análisis usa las dos pistas del vídeo original y guarda mediciones locales en `tracks`. La cola descarta vídeos sin movimiento útil, con detecciones ambiguas o con audio insuficiente para una toma hablada.

Se separan al menos ocho ejemplos hablados para entrenar y tres para evaluar. Las lecturas del mismo guion permanecen en el mismo grupo. La activación exige una reducción del error normalizado de movimiento de al menos un 1 % respecto al movimiento neutro y al ajuste activo en los vídeos reservados. Esta métrica no mide el parecido visual. En la siguiente respuesta Ditto aplica los desplazamientos limitados a la cabeza y los puntos de expresión ajenos a la boca. Se conservan el retrato y los pesos originales de Ditto.

Cuando haya una revisión validada, enciende el avatar y pulsa **Comparar gestos** en una toma hablada. Se muestran hasta tres segundos con el mismo audio y el mismo retrato. Las dos vistas se generan por turnos y se reproducen juntas. La casilla **Usar mis gestos al hablar** cambia la siguiente respuesta y conserva el modelo aprendido. La vista previa se solicita mediante `POST /api/studio/learning/compare` con `id`. La selección usa `PUT /api/studio/learning/gestures` con `enabled`. Ambas rutas son privadas y las vistas no se guardan en la biblioteca.

En `learning.json` añade `motion_python` (intérprete del motor de vídeo) y `ditto` (carpeta con `code` y `checkpoints`). Se aplican las mismas reservas y límites del aprendizaje de voz. El propietario cambia la participación mediante `PUT /api/studio/learning/motion` con `id` y `enabled`. La herramienta `hyde_studio_status` expone las cifras agregadas de `learning.motion`.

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

Con el avatar configurado, en **Solo para mí** aparece un recuadro cuadrado junto a la conversación. En pantallas estrechas queda encima. Cuando el motor o el relé ofrece una animación de reposo, el panel la reproduce hacia delante y aplica fundidos de hasta 160 ms en el empalme del bucle y en los cambios entre reposo y habla. En un hueco breve entre bloques de audio se puede mantener el último fotograma de habla hasta 160 ms. Durante un bloque, el reloj de salida del audio elige el fotograma por su muestra de origen. Un fotograma sigue siendo válido hasta 200 ms después de su muestra. Si no hay ninguno válido, el panel muestra la animación de reposo o el mensaje **Esperando vídeo**.

Configura `HYDE_AVATAR_PYTHON` para habilitar el trabajador local, que se ejecuta como proceso oculto en segundo plano en Windows. Pulsa **Encender avatar** o **Apagar avatar** en el panel. El motor local de cabeza parlante puede preparar una animación de reposo durante el calentamiento si hay un retrato configurado. El primer calentamiento en una tarjeta nueva puede tardar más de un minuto. Si no se configura ni el motor local ni el relé externo, el panel queda oculto. Si configuras un motor gestionado distinto del numerado, el selector también ofrece el motor numerado.

El panel consulta el estado del motor gestionado durante el arranque, el calentamiento y mientras está en marcha. Si una etapa sigue atascada unos 60 segundos después de detener el trabajo, el trabajador puede indicar `failed` con el detalle `stage_stuck`. Puede recuperarse si la etapa termina antes de que Hyde detecte el fallo. Cuando Hyde detecta el fallo, detiene el trabajador gestionado y el panel muestra **El motor ha fallado**, con la causa si está disponible. Pulsa **Encender avatar** para iniciar otro trabajador. Si falta un fichero o una carpeta, corrige la configuración antes de reiniciar Hyde. Se puede seguir usando el texto y la voz.

| Ajuste | Qué controla |
| --- | --- |
| `HYDE_AVATAR_PYTHON` | Intérprete de Python del motor gestionado. |
| `HYDE_AVATAR_ENGINE` | Fichero Python que implementa el motor, como `hyde_hoard/avatar_ditto.py`. Por defecto usa el motor de prueba numerado. |
| `HYDE_AVATAR_ENGINE_ROOT` | Carpeta que contiene `code` y `checkpoints` del motor local de cabeza parlante. |
| `HYDE_AVATAR_REFERENCE` | Retrato que utiliza el motor local. |
| `HYDE_AVATAR_GPU` | Índice de la tarjeta gráfica en orden PCI o su UUID. |
| `HYDE_AVATAR_STEPS` | Pasos de difusión, de 1 a 50. Por defecto, 10. |
| `HYDE_AVATAR_SIZE` | Tamaño de trabajo en píxeles, de 256 a 1920. Por defecto, 512. |
| `HYDE_AVATAR_EVERY` | Intervalo mínimo entre dibujos, de 1 a 3 fotogramas de movimiento. Por defecto, 2. Con la adaptación desactivada, el intervalo es fijo. El movimiento se calcula a 25 fotogramas por segundo. |
| `HYDE_AVATAR_ADAPT` | Cadencia adaptativa, activada por defecto (`1`). Usa `0` para mantener la cadencia fija de `HYDE_AVATAR_EVERY`. |

El motor numerado funciona en la CPU. El motor local de cabeza parlante necesita sus propias dependencias de Python, el código del motor y los pesos. Consulta las licencias de los pesos que instales. El motor registra los valores de ajuste inválidos y usa los predeterminados.

Para usar el relé externo, establece `HYDE_AVATAR_ENABLED=1` y configura `HYDE_AVATAR_URL` con el prefijo del relé local, `http://127.0.0.1:<puerto>/api/apps/<id-avatar>/stream/avatar`. También se admite un endpoint `/api/avatar` de bucle local. Usa `HYDE_AVATAR_TOKEN_FILE` para indicar su credencial. Por defecto Hyde usa la credencial de la aplicación. Un relé habilitado con una URL válida tiene prioridad sobre el motor gestionado.

Con la cadencia adaptativa activada, el motor estima cuándo estarán listos los fotogramas con un margen de antelación. Puede omitir incluso un fotograma de rescate si estima que estaría listo más de 150 ms después de su instante de presentación. Antes de leer la respuesta en voz alta, el navegador espera al vídeo hasta 12 segundos, incluidos hasta 0,8 segundos de margen tras recibir el primer fotograma. Si el vídeo falla, la respuesta puede seguir reproduciéndose en voz alta junto al texto. El proceso del avatar acepta hasta 120 segundos de audio de voz por trabajo. Un atasco o una cancelación pueden hacer que el vídeo termine antes.
