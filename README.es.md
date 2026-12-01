# Hyde's Hoard

[English](README.md)

## Qué es

Hyde es una aplicación local de navegador para probar un doble digital por escrito y de viva voz. Redacta respuestas con rasgos de escritura revisados de un archivo de demostración y permite a la persona titular comparar textos sintéticos en una evaluación a ciegas.

## Qué hace

- **Conversación.** La persona titular activa las respuestas en el navegador y elige entre **Solo para mí** y **Terceros**. Hyde lee la ficha autorizada para ese público y la comprueba de nuevo antes de entregar la respuesta. Identifica las opiniones y las inferencias e incluye un aviso de doble digital en las respuestas para terceros.
- **Dictado y lectura en voz alta.** Escribe o pulsa **Dictar con el micrófono** y termina la grabación para transcribirla en la caja del mensaje. Si la caja estaba vacía, se envía automáticamente. Activa **Leer respuestas en voz alta** para oír las respuestas a medida que se genera el audio. **Parar voz** corta la reproducción. Hyde recuerda el ajuste y el perfil elegido.
- **Aviso y acuse.** La voz de serie se presenta a terceros mientras Hyde prepara la respuesta. En **Solo para mí**, Hyde dice «Un momento» al recibir la pregunta. Puedes desactivar ese acuse en **Configurar perfil de voz**.
- **Recuerdos con citas.** Hyde relaciona las preguntas en lenguaje natural con los recuerdos documentados y puede presentarse con hasta tres extractos. Las respuestas sobre recuerdos citan literalmente las pruebas autorizadas para ese público, incluidas las declaraciones que la persona titular comparte con terceros. Las referencias se consultan en **Citas de recuerdos**. Si faltan pruebas, Hyde dice que no lo recuerda.
- **Registro de actividad.** La persona titular puede consultar las respuestas entregadas, el público al que iban dirigidas, la revisión de la ficha, las referencias y los tiempos por etapa. El registro guarda la respuesta sin copiar la petición escrita ni la ficha completa.
- **Evaluación de estilo a ciegas.** Compara pares sintéticos A/B y puntúa muletillas, giros, ritmo, humor y registro. Puedes abstenerte en cada criterio. Al enviar la evaluación se revela qué texto era la referencia y cuál el del doble, con el recuento de puntuaciones y abstenciones de cada criterio.

## Límites

- Las conversaciones solo usan el archivo de demostración. Necesitan una credencial de la ficha con permiso para el público seleccionado y acceso al modelo común a través de Hoard Hub. El interruptor de conversación empieza apagado en cada arranque.
- La voz de serie lee el aviso de doble digital a terceros. Los perfiles autorizados se limitan a **Solo para mí** hasta que la síntesis entregue una marca de agua detectable y metadatos de origen sintético. Las respuestas escritas siguen disponibles si falla la voz.
- Las evaluaciones a ciegas usan pares sintéticos escritos de forma independiente. Se guardan en memoria y pueden hacerse con la conversación apagada. Las respuestas entregadas se añaden al registro de actividad.

## Arrancar

Abre **Hyde's Hoard** desde Hoard Hub. La dirección local predeterminada es `http://127.0.0.1:5254`.

Arranca **Dorian Demo** desde el Hub y pulsa **Preparar la demostración** en Hyde. Puedes activar el doble antes o después de preparar la ficha. Si había un mensaje pendiente, Hyde lo reintenta al terminar. Para retirar el acceso que creó Hyde, abre **Ajustes de demostración** y pulsa **Deshacer la preparación de la demostración**. Los ejemplos sintéticos se conservan en el archivo.

Para desarrollar desde el código fuente con Python 3.11 o posterior:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\python -m hyde_hoard --no-browser
```

La preparación usa `HYDE_DORIAN_DEMO_URL`, que apunta por defecto a `http://127.0.0.1:18743`. Hyde guarda la credencial que crea en `<data_dir>/dorian-credential.json` y la renueva antes de que caduque mientras Dorian siga permitiendo el acceso. En desarrollo y pruebas se puede indicar `HYDE_DORIAN_CREDENTIAL_FILE` con una `url` de bucle local y un `token`. Ese fichero tiene prioridad y sus permisos quedan a cargo de quien lo configuró. La concesión requiere `persona.owner.read` para **Solo para mí** y `persona.third_party.read` para **Terceros**.

Hyde usa el modelo común a través del Hub local y se autentica con la credencial de la propia aplicación. Configura `HOARD_HUB_URL` si el Hub usa otra dirección local. Si el fichero de credencial de demostración configurado no existe, Hyde avisa y permite preparar la demostración desde la página.

La voz usa el servicio local configurado en `CYRANO_URL`. La conversación empieza con **Voz → Por defecto**. Para usar **Mi voz**, autoriza la aplicación `hyde` al crear el perfil en Boltagon. Copia las credenciales, pégalas en **Configurar perfil de voz** y pulsa **Guardar perfil**. Después elige **Mi voz**. Si el perfil deja de estar disponible, Hyde usa la voz por defecto y muestra un aviso. Si la respuesta ya está sonando, la voz por defecto se aplica al siguiente turno.

La carpeta predeterminada de datos es `data/`. Usa `--port` y `--data-dir` para arrancar con otro puerto y otra carpeta.

## Conexión con Faustus y Hoard Hub

El manifiesto registra la aplicación como `hyde`. Su puente MCP por stdio, `mcp_server.py`, se conecta a una instancia en marcha mediante `HYDE_URL` y `HYDE_TOKEN_FILE` (normalmente `<data>/mcp-token`).

| Herramienta MCP | Uso |
| --- | --- |
| `hyde_status` | Consulta el interruptor, el estado de la preparación y la disponibilidad de voz. |
| `hyde_reply` | Solicita una respuesta escrita con referencias y voz en directo opcional. El texto entregado queda en el registro local. |
| `hyde_voice_cancel` | Cancela una locución con el token para deshacerla. |
| `hyde_trial_demo` / `hyde_trial_create` | Abre una evaluación a ciegas con pares sintéticos incluidos en la aplicación o aportados por el agente y devuelve el token para deshacerla. |
| `hyde_trial_read` | Consulta la evaluación a ciegas o el resultado revelado tras el envío de las puntuaciones. |
| `hyde_trial_undo` | Descarta una evaluación con su token para deshacerla. |

La persona titular controla el interruptor, consulta la actividad y envía las puntuaciones en el navegador. Consulta los contratos para agentes en [FAUSTUS.md](FAUSTUS.md).

## Estructura del proyecto

- `hyde_hoard/` contiene la API, la conversación, el registro de actividad, las evaluaciones y la interfaz web.
- `faustus-plugin.json` es el manifiesto del plugin. `tests/` contiene datos sintéticos y comprobaciones.

## Licencia

[MIT](LICENSE). Consulta los [avisos de terceros](THIRD_PARTY_NOTICES.md).

## Panel opcional del avatar

La conversación del propietario puede mostrar fotogramas sincronizados con el audio existente. Activa HYDE_AVATAR_ENABLED=1 y configura HYDE_AVATAR_URL con el prefijo del relé (http://127.0.0.1:<puerto-hub>/api/apps/<id-avatar>/stream/avatar). Para el doble aislado se admite un /api/avatar de bucle local. HYDE_AVATAR_TOKEN_FILE permite indicar su credencial. Por defecto se usa el token de la aplicación. El panel está oculto hasta que se configura. Ante un retraso o fallo del vídeo, la imagen de espera conserva su sitio y siguen el texto y la voz. Las pruebas usan audio sintético.

Hyde también puede gestionar el motor. Configura HYDE_AVATAR_PYTHON con el intérprete del entorno del motor y HYDE_AVATAR_ENGINE con un fichero de motor. Hyde lanza `hyde_hoard/avatar_worker.py` con ese intérprete como proceso hijo oculto. El hijo escucha en bucle local, usa un token propio y prioridad baja, y termina con Hyde. En el panel, **Encender avatar** arranca el motor y **Apagar avatar** lo detiene. `hyde_hoard/avatar_ditto.py` es el motor de cabeza parlante (Ditto, modo en línea). Necesita HYDE_AVATAR_ENGINE_ROOT (carpeta con `code` y `checkpoints`), HYDE_AVATAR_REFERENCE (el retrato) y HYDE_AVATAR_GPU (índice de la tarjeta en orden PCI o su UUID). Carga los modelos en segundo plano, y el panel muestra **Calentando el motor** hasta que está listo. La primera vez en una tarjeta nueva compila kernels y puede tardar más de un minuto. El adaptador fuerza cargas con `weights_only`, abre el pickle de configuración con un deserializador que solo admite numpy, rechaza conexiones salientes, mantiene los fotogramas en memoria y envía fotogramas JPEG fechados por muestra de origen. Con un motor real configurado, el motor de prueba numerado sigue disponible en el panel como reserva. Algunos pesos auxiliares de detección que usa el motor tienen licencia solo para investigación no comercial. Las pruebas del adaptador usan un doble del pipeline y se ejecutan si HYDE_TEST_ENGINE_PYTHON apunta al intérprete del motor. Si falta el intérprete o la carpeta del motor configurados, el panel indica que el motor está mal configurado y por qué, y el texto y la voz siguen. Un calentamiento fallido muestra su último error. Un segundo trabajo de avatar mientras hay otro en curso recibe 409 `engine_busy`. Los motores que envían JPEG admiten tamaños con los dos lados de al menos 128 px y una proporción dentro de 1:3; el resto recibe 422 `unsupported_frame_size` con un mensaje. Un fotograma que supera el límite de 24 KiB del trabajador se envía con menos calidad y, si no basta, más pequeño y con la misma proporción, de modo que no se pierde ninguno. Un error del motor al cancelar un trabajo queda en el log del trabajador. Ajustes de velocidad del motor real: HYDE_AVATAR_STEPS (pasos de difusión, de 1 a 50, 10 por defecto), HYDE_AVATAR_SIZE (tamaño de trabajo en píxeles, de 256 a 1920, 512 por defecto) y HYDE_AVATAR_EVERY (pinta un fotograma de cada N, de 1 a 3, 2 por defecto; el movimiento se sigue calculando 25 veces por segundo). Medido en una tarjeta de 16 GB, los valores por defecto siguen el ritmo de la voz a 12,5 fotogramas por segundo. Un valor fuera de rango se ignora y queda en el log. Mientras calienta, el motor hace un trabajo en silencio para que la primera respuesta no espere al ajuste de kernels. Con el avatar encendido, la voz de una respuesta espera a su primer fotograma y 0,8 s más (como mucho 12 s; después suena sola), para que imagen y voz empiecen juntas; el acuse suena en el acto. El motor convierte la voz en movimiento solo unos segundos por delante de lo ya dibujado, para que el primer fotograma no espere a toda la respuesta, y envía un fotograma solo si puede mostrarse a tiempo: en una tarjeta que no da abasto, la imagen tiene menos fotogramas en vez de retrasarse respecto a la voz (HYDE_AVATAR_ADAPT=0 lo desactiva y dibuja siempre uno de cada HYDE_AVATAR_EVERY). Una respuesta puede durar hasta 120 segundos.
