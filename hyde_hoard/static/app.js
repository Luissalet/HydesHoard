import { createAvatarPanel, createLipPortrait, VIDEO_LEAD_MS, VIDEO_WAIT_MS } from "./avatar.js";
import { finishOnPause, playSpeech, readEvents } from "./voice.js";
import { icon } from "./studio-icons.js";

const $ = (id) => document.getElementById(id);
const COPY = {
  es: {
    scripts: "Guiones", voicePart: "Voz", themeSwitch: "Tema claro u oscuro", side: "Lista y ajustes", info: "Datos del guion", back: "Volver",
    scripts: "Guiones", trialNav: "Estilo", voicePart: "Voz", themeSwitch: "Tema claro u oscuro", side: "Lista y ajustes", info: "Datos del guion", back: "Volver",
    studio: "Estudio", studioError: "No se ha podido abrir el estudio.",
    avatarTitle: "Avatar", avatarWaiting: "Esperando vídeo",
    avatarStart: "Encender avatar", avatarStop: "Apagar avatar", avatar_stopped: "Motor apagado",
    avatar_lent: "Aorus cedida al aprendizaje", avatar_returning: "Esperando recuperar la Aorus…",
    avatarReason_card_unavailable: "Aorus ocupada o sin reserva del Hub",
    avatar_starting: "Arrancando motor…", avatar_running: "Motor listo", avatar_failed: "El motor no arrancó",
    avatar_failed_runtime: "El motor ha fallado",
    avatar_warming: "Calentando el motor… la primera vez en una gráfica puede tardar más de un minuto",
    avatarEngineChoice: "Motor del avatar", avatarChoiceNumbered: "Motor de prueba (fotogramas numerados)",
    avatarReason_engine_misconfigured: "la configuración apunta a algo que no existe", avatarReason_engine_failed: "el trabajador informó de un fallo",
    avatarReason_stage_stuck: "una etapa dejó de responder",
    avatarReason_worker_exited: "el proceso se cerró", avatarReason_startup_timeout: "no respondió a tiempo",
    chat: "Conversación", trial: "Ensayo de estilo", audit: "Registro", language: "Idioma", nav: "Secciones",
    demoOnly: "Archivo de demostración", enabled: "Doble activo", disabled: "Doble apagado",
    myActivity: "Mi actividad", chatSource: "Contexto", refreshActivity: "Actualizar",
    activityNote: "Consulta tus historiales y titulares recientes. Las respuestas quedan en el registro local.",
    activityStart: "Pregúntame por una peli, un libro o una noticia de hoy.",
    activityRefreshed: "La próxima consulta traerá los datos actualizados.",
    activity_unavailable: "La conexión a tus fuentes ha cambiado. Recarga la página para continuar.",
    activity_movie: "Películas de WatchHoard", activity_show: "Series de WatchHoard", activity_book: "BookHoard", activity_news: "El País",
    enable: "Activar", disable: "Apagar", audience: "Audiencia", owner: "Solo para mí", thirdParty: "Terceros",
    audienceChanged: "Solo ves la conversación de esta audiencia. Vuelve a la anterior para recuperarla.",
    intent: "Tipo de respuesta", auto: "Automático", answer: "Respuesta", memory: "Recuerdo",
    opinion: "Opinión", inference: "Inferencia", message: "Mensaje", send: "Enviar", sending: "Preparando respuesta…",
    unsentDraft: "Mensaje sin enviar", restoreDraft: "Recuperar mensaje",
    start: "Escribe un mensaje para empezar.", off: "Activa el doble para conversar.",
    thirdNote: "La respuesta se presentará como la de un doble digital.", ownerNote: "Usa únicamente datos sintéticos.",
    you: "Tú", double: "Doble digital", evidence: "Citas de recuerdos", personaSources: "Fuentes de la ficha consultada",
    trialStart: "Iniciar ensayo demo", trialBrief: "Compara dos respuestas sintéticas por pareja. Las identidades se revelan al terminar la valoración.",
    known: "Reconozco la autoría. Abstenerme en esta pareja.", previous: "Anterior", next: "Siguiente",
    reveal: "Puntuar y revelar", discard: "Descartar ensayo", pair: "Pareja", result: "Resultados por dimensión",
    dimension: "Dimensión", score: "Puntuación", evaluated: "Votos", abstained: "Abstenciones",
    ownerSlot: "Muestra de referencia", replicaSlot: "Muestra del doble", refresh: "Actualizar",
    auditBrief: "Texto entregado, audiencia y pruebas disponibles de cada turno.", auditEmpty: "Todavía no hay respuestas registradas.",
    unknownScore: "Sin valoración", duplicate_prompt: "Las consignas deben ser distintas.",
    insufficient_sample: "Hacen falta cinco parejas válidas y dos contextos.",
    catchphrases: "Muletillas", turns_of_phrase: "Giros", rhythm: "Ritmo", humor: "Humor", register: "Registro",
    match: "Coincide", partial: "Parcial", no_match: "No coincide", abstain: "Abstención",
    general: "General", casual: "Coloquial", formal: "Formal", technical: "Técnico", intimate: "Íntimo",
    persona_unconfigured: "Prepara la ficha sintética del archivo para conversar con Hyde.",
    persona_denied: "La ficha de esta audiencia no está autorizada.",
    persona_unavailable: "El archivo de demostración no está disponible.",
    demoPrepare: "Preparar la demostración", demoRetry: "Reintentar", demoSettings: "Ajustes de demostración",
    demoUndo: "Deshacer la preparación de la demostración",
    demo_expired: "El permiso para la ficha de demostración ha caducado o ya no sirve. Vuelve a preparar la demostración.",
    demo_archive_stopped: "El archivo de demostración (Dorian Demo) no está en marcha. Arráncalo desde el Hub y vuelve a intentarlo.",
    demo_archive_not_demo: "Hyde solo puede preparar un archivo de demostración vacío o con los ejemplos sintéticos de Dorian Demo.",
    demo_external_credential: "Hyde está configurado para usar una credencial externa de demostración.",
    demoCredentialOverrideMissing: "No se encuentra el archivo indicado en HYDE_DORIAN_CREDENTIAL_FILE. Hyde usará la credencial guardada al preparar la demostración.",
    demo_setup_undo_pending: "Termina de deshacer la preparación antes de volver a prepararla.",
    demo_setup_conflict: "No se pudo identificar la concesión de Hyde. Revisa las concesiones en Dorian Demo.",
    demo_setup_denied: "Dorian Demo ha denegado el permiso para preparar la ficha.",
    demo_setup_failed: "No se pudo preparar la ficha de demostración. Vuelve a intentarlo.",
    demo_setup_save_failed: "Hyde no pudo guardar los ajustes de demostración.",
    demo_setup_state_invalid: "Hyde no pudo leer los ajustes guardados de la demostración.",
    demoUndone: "Se ha deshecho la preparación de la demostración.",
    demoUndoneWithPreservedPermissions: "Se ha deshecho la preparación. Se han conservado los permisos cuyo origen Hyde no pudo confirmar.",
    demoUndoneWithPreservedSettings: "Se ha deshecho la preparación. Se han conservado los ajustes cuyo origen Hyde no pudo confirmar.",
    invalid_persona: "La ficha recibida no es válida.", persona_changed: "La ficha ha cambiado. Vuelve a enviar el turno.",
    disclosure_required: "Esta respuesta para terceros necesita un aviso de doble digital coherente.",
    unsupported_citation: "El borrador incluía una cita sin respaldo.",
    model_unavailable: "El modelo local no está disponible.", invalid_reply: "El modelo no devolvió una respuesta válida.",
    hub_authorization_required: "Hyde no tiene autorización del Hub para consultar el modelo. Comprueba la credencial de Hyde.",
    network: "No se pudo completar la operación.", invalid_fields: "Revisa los campos e inténtalo de nuevo.",
    voice: "Leer respuestas en voz alta", voiceProfile: "Voz", voiceDefault: "Por defecto",
    voiceOwn: "Mi voz", voiceStop: "Parar voz",
    voiceSetup: "Configurar perfil de voz", voiceSaveGrant: "Guardar perfil", voiceImportGrant: "Importar archivo…",
    voiceGrant: "Pega las credenciales del perfil de Boltagon. Hyde usará la concesión para «hyde».",
    voice_grant_invalid: "Pega una concesión de Boltagon que incluya el permiso para Hyde.",
    voice_grant_file_invalid: "El archivo no contiene una concesión válida para Hyde.",
    voice_grant_file_too_large: "El archivo supera el límite de 64 KiB.",
    voice_grant_saved: "Perfil guardado. Puedes elegirlo en el selector de voz.",
    importCadence: "Importar cadencia de Dorian…", removeCadence: "Quitar cadencia",
    noCadence: "Cadencia natural de la voz", cadenceRate: "palabras/min", cadencePause: "Pausa",
    lipSync: "Sincronizar labios", lipsMissing: "La voz no ha proporcionado movimientos de boca.",
    cadence_invalid: "Elige un archivo JSON de cadencia exportado por Dorian.",
    cadence_removed: "Se ha restablecido la cadencia natural de la voz.",
    voiceAck: "Avisarme mientras prepara una respuesta", voice_disclosure: "Soy un doble digital.",
    voice_acknowledgement: "Un momento.", turnTimings: "Tiempos del turno",
    timing_persona: "Lectura de la ficha",
    timing_classifier: "Clasificación", timing_generation: "Generación", timing_verification: "Comprobación",
    timing_recall: "Consulta de recuerdos", timing_publication: "Publicación", timing_text_ready: "Hasta el texto",
    timing_first_audio: "Hasta el primer audio", timing_first_reply_audio: "Hasta el audio de la respuesta",
    microphone: "Dictar con el micrófono", recording: "Terminar grabación", transcribing: "Transcribiendo…",
    dictationEnd: "Fin del dictado", manualEnd: "Manual", shortPause: "Tras 1,2 s de silencio", longPause: "Tras 2,4 s de silencio",
    pauseUnavailable: "No se puede detectar el silencio. Pulsa «Terminar grabación» cuando acabes.",
    transcription_retry: "La transcripción no ha respondido. Reintentando…",
    transcription_unavailable: "La transcripción no está disponible. Puedes dictar de nuevo o escribir.",
    microphone_unavailable: "No se ha podido acceder al micrófono. Puedes escribir el mensaje.",
    invalid_recording: "No se ha podido leer la grabación.", no_speech: "No se ha oído ninguna palabra.",
    recording_too_large: "La grabación es demasiado larga.",
    transcription_too_long: "La transcripción es demasiado larga para un mensaje. Acórtala y envíala.",
    voice_waiting: "Preparando la voz…", voice_stopped: "Voz detenida.",
    voice_unavailable: "Voz no disponible. Puedes seguir la conversación por escrito.",
    voice_truncated: "La locución se ha interrumpido. La respuesta completa está escrita.",
    voice_settings_failed: "No se ha podido guardar el ajuste de voz.",
    voice_profile_unavailable: "El perfil de voz seleccionado no está disponible.",
    voice_profile_fallback: "Tu voz no está disponible. Esta respuesta usa la voz por defecto.",
    voice_profile_interrupted: "Tu voz dejó de estar disponible. Si sigue así, el próximo turno usará la voz por defecto.",
    voice_profile_third_party_blocked: "El perfil clonado necesita marca de agua y metadatos para hablar a terceros.",
    voice_disabled: "La lectura en voz alta está apagada.",
  },
  en: {
    scripts: "Scripts", voicePart: "Voice", themeSwitch: "Light or dark theme", side: "List and settings", info: "Script details", back: "Back",
    scripts: "Scripts", trialNav: "Style", voicePart: "Voice", themeSwitch: "Light or dark theme", side: "List and settings", info: "Script details", back: "Back",
    studio: "Studio", studioError: "Could not open the studio.",
    avatarTitle: "Avatar", avatarWaiting: "Waiting for video",
    avatarStart: "Start avatar", avatarStop: "Stop avatar", avatar_stopped: "Engine off",
    avatar_lent: "Aorus on loan for training", avatar_returning: "Waiting to reclaim the Aorus…",
    avatarReason_card_unavailable: "Aorus busy or no Hub reservation",
    avatar_starting: "Starting engine…", avatar_running: "Engine ready", avatar_failed: "The engine did not start",
    avatar_failed_runtime: "The engine failed",
    avatar_warming: "Warming up the engine… the first run on a graphics card can take over a minute",
    avatarEngineChoice: "Avatar engine", avatarChoiceNumbered: "Test engine (numbered frames)",
    avatarReason_engine_misconfigured: "the configuration points to something missing", avatarReason_engine_failed: "the worker reported a failure",
    avatarReason_stage_stuck: "a stage stopped responding",
    avatarReason_worker_exited: "the process closed", avatarReason_startup_timeout: "it did not answer in time",
    chat: "Conversation", trial: "Style trial", audit: "Activity log", language: "Language", nav: "Sections",
    demoOnly: "Demo archive", enabled: "Double on", disabled: "Double off",
    myActivity: "My activity", chatSource: "Context", refreshActivity: "Refresh",
    activityNote: "Uses your history and recent headlines. Answers are saved in the local activity log.",
    activityStart: "Ask me about a film, a book or today's news.",
    activityRefreshed: "The next query will fetch fresh data.",
    activity_unavailable: "Your sources have changed. Reload the page to continue.",
    activity_movie: "WatchHoard movies", activity_show: "WatchHoard series", activity_book: "BookHoard", activity_news: "El País",
    enable: "Turn on", disable: "Turn off", audience: "Audience", owner: "Just me", thirdParty: "Third parties",
    audienceChanged: "You are viewing this audience’s conversation. Switch back to return to the previous conversation.",
    intent: "Reply type", auto: "Automatic", answer: "Answer", memory: "Memory",
    opinion: "Opinion", inference: "Inference", message: "Message", send: "Send", sending: "Preparing reply…",
    unsentDraft: "Unsent message", restoreDraft: "Restore message",
    start: "Write a message to start.", off: "Turn on the double to start chatting.",
    thirdNote: "The reply will identify itself as coming from a digital double.", ownerNote: "Use synthetic data only.",
    you: "You", double: "Digital double", evidence: "Memory citations", personaSources: "Persona sheet sources consulted",
    trialStart: "Start demo trial", trialBrief: "Compare two synthetic replies per pair. Their identities are revealed when you finish rating.",
    known: "I recognize the authorship. Abstain on this pair.", previous: "Back", next: "Next",
    reveal: "Score and reveal", discard: "Discard trial", pair: "Pair", result: "Results by dimension",
    dimension: "Dimension", score: "Score", evaluated: "Ratings", abstained: "Abstentions",
    ownerSlot: "Reference sample", replicaSlot: "Double sample", refresh: "Refresh",
    auditBrief: "Delivered text, audience and available evidence for each turn.", auditEmpty: "No replies have been recorded yet.",
    unknownScore: "Unrated", duplicate_prompt: "Prompts must be distinct.",
    insufficient_sample: "Five eligible pairs and two contexts are needed.",
    catchphrases: "Catchphrases", turns_of_phrase: "Turns of phrase", rhythm: "Rhythm", humor: "Humor", register: "Register",
    match: "Match", partial: "Partial", no_match: "No match", abstain: "Abstain",
    general: "General", casual: "Casual", formal: "Formal", technical: "Technical", intimate: "Intimate",
    persona_unconfigured: "Prepare the archive’s synthetic persona sheet to chat with Hyde.",
    persona_denied: "The sheet for this audience is unavailable or its permission was revoked.",
    persona_unavailable: "The demo archive is unavailable.",
    demoPrepare: "Prepare the demo", demoRetry: "Retry", demoSettings: "Demo settings",
    demoUndo: "Undo demo setup",
    demo_expired: "Permission to use the demo persona sheet has expired or no longer works. Prepare the demo again.",
    demo_archive_stopped: "The demo archive (Dorian Demo) isn’t running. Start it from the Hub and try again.",
    demo_archive_not_demo: "Hyde can only prepare an empty demo archive or one containing Dorian Demo’s synthetic examples.",
    demo_external_credential: "Hyde is configured to use an external demo credential.",
    demoCredentialOverrideMissing: "The file specified by HYDE_DORIAN_CREDENTIAL_FILE was not found. Hyde will use the credential saved during demo setup.",
    demo_setup_undo_pending: "Finish undoing the demo setup before preparing it again.",
    demo_setup_conflict: "Hyde’s grant could not be identified. Review the grants in Dorian Demo.",
    demo_setup_denied: "Dorian Demo denied permission to prepare the persona sheet.",
    demo_setup_failed: "The demo persona sheet could not be prepared. Try again.",
    demo_setup_save_failed: "Hyde could not save the demo settings.",
    demo_setup_state_invalid: "Hyde could not read the saved demo settings.",
    demoUndone: "Demo setup has been undone.",
    demoUndoneWithPreservedPermissions: "Demo setup has been undone. Permissions Hyde could not confirm were kept.",
    demoUndoneWithPreservedSettings: "Demo setup has been undone. Settings Hyde could not confirm were kept.",
    invalid_persona: "The received persona sheet is invalid.", persona_changed: "The sheet changed. Send the turn again.",
    disclosure_required: "This reply to third parties requires a consistent digital-double disclosure.",
    unsupported_citation: "The draft included an unsupported citation.",
    model_unavailable: "The local model is unavailable.", invalid_reply: "The model did not return a valid reply.",
    hub_authorization_required: "Hyde lacks Hub authorization to use the model. Check Hyde’s credential.",
    network: "The operation could not be completed.", invalid_fields: "Check the fields and try again.",
    voice: "Read replies aloud", voiceProfile: "Voice", voiceDefault: "Default",
    voiceOwn: "My voice", voiceStop: "Stop voice",
    voiceSetup: "Configure voice profile", voiceSaveGrant: "Save profile", voiceImportGrant: "Import file…",
    voiceGrant: "Paste the Boltagon profile credentials. Hyde will use the grant for “hyde”.",
    voice_grant_invalid: "Paste a Boltagon grant that includes permission for Hyde.",
    voice_grant_file_invalid: "The file does not contain a valid grant for Hyde.",
    voice_grant_file_too_large: "The file exceeds the 64 KiB limit.",
    voice_grant_saved: "Profile saved. You can select it in the voice profile list.",
    importCadence: "Import cadence from Dorian…", removeCadence: "Remove cadence",
    noCadence: "Natural voice timing", cadenceRate: "words/min", cadencePause: "Pause",
    lipSync: "Sync lips", lipsMissing: "The voice did not provide mouth movements.",
    cadence_invalid: "Choose a cadence JSON file exported by Dorian.",
    cadence_removed: "Natural voice timing restored.",
    voiceAck: "Acknowledge while preparing a reply", voice_disclosure: "You are speaking with a digital replica.",
    voice_acknowledgement: "One moment.", turnTimings: "Turn timings",
    timing_persona: "Persona sheet lookup",
    timing_classifier: "Classification", timing_generation: "Generation", timing_verification: "Verification",
    timing_recall: "Memory lookup", timing_publication: "Publication", timing_text_ready: "Time to text",
    timing_first_audio: "Time to first audio", timing_first_reply_audio: "Time to reply audio",
    microphone: "Dictate with microphone", recording: "Finish recording", transcribing: "Transcribing…",
    dictationEnd: "End dictation", manualEnd: "Manual", shortPause: "After 1.2 s of silence", longPause: "After 2.4 s of silence",
    pauseUnavailable: "Silence detection is unavailable. Select “Finish recording” when you are done.",
    transcription_retry: "Transcription did not respond. Retrying…",
    transcription_unavailable: "Transcription is unavailable. Try dictating again or type your message.",
    microphone_unavailable: "The microphone could not be accessed. You can type your message.",
    invalid_recording: "The recording could not be read.", no_speech: "No speech was detected.",
    recording_too_large: "The recording is too long.",
    transcription_too_long: "The transcript is too long for one message. Shorten it and send it.",
    voice_waiting: "Preparing the voice…", voice_stopped: "Voice stopped.",
    voice_unavailable: "Voice is unavailable. You can continue the conversation in text.",
    voice_truncated: "Playback was interrupted. The full reply is available in text.",
    voice_settings_failed: "The voice setting could not be saved.",
    voice_profile_unavailable: "The selected voice profile is unavailable.",
    voice_profile_fallback: "Your voice is unavailable. This reply uses the default voice.",
    voice_profile_interrupted: "Your voice became unavailable. The default voice will be used next if needed.",
    voice_profile_third_party_blocked: "A cloned profile needs a watermark and metadata to speak to third parties.",
    voice_disabled: "Reading aloud is off.",
  },
};
const state = {
  lang: new URLSearchParams(location.search).get("lang") === "en" ? "en" : "es",
  enabled: false, sessionReady: false, switching: false, sending: false,
  panel: "chat", messages: { owner: [], third_party: [], activity: [] },
  unsent: { owner: [], third_party: [], activity: [] }, restoredDraft: null, hasActivity: false,
  activeThread: "owner", drafts: {},
  trial: null, review: {}, pair: 0, trialBusy: false, audit: [],
  voice: null, avatarEnabled: false, avatarEngine: null, avatarBusy: false, savingVoice: false, playback: null, microphone: null, dictating: false,
  demoSetup: null, demoBusy: false, pendingDemoTurn: null,
};
const demoMessages = {
  not_prepared: "persona_unconfigured", expired: "demo_expired",
  archive_stopped: "demo_archive_stopped", archive_not_demo: "demo_archive_not_demo",
};
const demoActions = { not_prepared: "demoPrepare", expired: "demoPrepare", archive_stopped: "demoRetry" };
const demoArchiveStates = { demo_archive_stopped: "archive_stopped", demo_archive_not_demo: "archive_not_demo" };
const demoTurnErrors = new Set([
  "persona_unconfigured", "persona_unavailable", "persona_denied", "demo_archive_stopped", "demo_archive_not_demo",
]);
let audioContext;
const lipPortrait = createLipPortrait($("lip-portrait"));
const avatarPanel = createAvatarPanel({
  image: $("avatar-frame"), outgoing: $("avatar-outgoing"), waiting: $("avatar-waiting"),
});
const tr = (key) => COPY[state.lang][key] || key;
const node = (tag, text, className) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
};

// A resting loop is optional for both a managed engine and an external relay.
const IDLE_RETRY_MS = [1000, 3000];
let idleRequest = null;

async function loadIdleLoop(request, attempt = 0) {
  try {
    const loop = await api("/api/avatar/idle");
    if (idleRequest === request) avatarPanel.setIdle(loop);
  } catch {
    if (idleRequest !== request) return;
    const delay = IDLE_RETRY_MS[attempt];
    if (delay === undefined) {
      idleRequest = null; // the next controls refresh can try again
      return;
    }
    request.timer = setTimeout(() => loadIdleLoop(request, attempt + 1), delay);
  }
}

function syncIdleLoop(engine, visible) {
  let key = null;
  if (visible && !engine) key = "relay";
  if (visible && engine?.state === "running") key = `local:${engine.engine}:${engine.warm_seconds ?? ""}`;
  if (key === (idleRequest?.key ?? null)) return;
  clearTimeout(idleRequest?.timer);
  // A new object identifies this activation even when a restarted engine reports the same key.
  idleRequest = key ? { key, timer: null } : null;
  avatarPanel.setIdle(null);
  if (idleRequest) void loadIdleLoop(idleRequest);
}

async function api(path, method = "GET", body) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", "X-Hoard-Request": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.code || "network");
  return data;
}

function notice(id, key = "", error = false) {
  const el = $(id);
  el.dataset.key = key;
  el.dataset.error = error;
  el.textContent = key ? (COPY[state.lang][key] || tr("network")) : "";
}

function references(label, rows, format) {
  const details = node("details");
  details.append(node("summary", tr(label)));
  const list = node("ul", undefined, "references");
  for (const row of rows) list.append(node("li", format(row)));
  details.append(list);
  return details;
}

function activityChat() {
  return state.hasActivity && $("audience").value === "owner" && $("chat-source").value === "activity";
}

function threadKey(turn) {
  return turn ? (turn.activity ? "activity" : turn.audience) : (activityChat() ? "activity" : $("audience").value);
}

function replyNode(reply, prompt) {
  const item = node("article", undefined, "turn");
  if (prompt) item.append(node("p", prompt, "prompt"));
  let shown = reply.display_text ?? reply.text;
  if (!reply.display_text) {
    for (const ref of reply.evidence) shown = shown.replace(` [${ref.claim_id || ref.card_id} · ${ref.source_id}]`, "");
  }
  item.append(node("strong", tr("double")), node("p", shown));
  if (reply.evidence.length) {
    item.append(references("evidence", reply.evidence, (ref) => `${ref.claim_id || ref.card_id} · ${ref.source_id}`));
  }
  if (reply.persona_sources.length) {
    item.append(references("personaSources", reply.persona_sources, (ref) => `${ref.card_id} · ${ref.source_id}`));
  }
  for (const ref of reply.activity || []) {
    const time = new Date(ref.checked_at).toLocaleString(state.lang, { dateStyle: "short", timeStyle: "short" });
    const line = node("p", `${tr("activity_" + ref.source)}, ${time}`, "muted activity-source");
    for (const article of ref.links) {
      if (!article.link.startsWith("https://elpais.com/")) continue;
      const link = node("a", article.title);
      link.href = article.link;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      line.append(document.createElement("br"), link);
    }
    item.append(line);
  }
  return item;
}

function refreshSwitch() {
  $("nav-scripts").disabled = !state.sessionReady || state.dictating || state.sending;
  $("nav-studio").disabled = !state.sessionReady || state.dictating || state.sending || state.avatarBusy;
  $("state-label").textContent = tr(state.enabled ? "enabled" : "disabled");
  $("state-label").dataset.active = state.enabled;
  $("enable").textContent = tr(state.enabled ? "disable" : "enable");
  $("enable").disabled = !state.sessionReady || state.switching;
  $("enable").setAttribute("aria-pressed", String(state.enabled));
  $("send").disabled = !state.enabled || state.sending || state.dictating || state.demoBusy;
  $("send").textContent = tr(state.sending ? "sending" : "send");
  $("composer-note").textContent = tr(activityChat() ? "activityNote" : $("audience").value === "third_party" ? "thirdNote" : "ownerNote");
  $("chat-sources").hidden = !state.hasActivity || $("audience").value !== "owner";
  $("demo-label").hidden = !$("chat-sources").hidden;
  $("activity-refresh").hidden = !activityChat();
  $("activity-refresh").disabled = $("chat-source").disabled = state.sending || state.dictating || state.demoBusy;
  $("voice-enabled").disabled = $("voice-profile").disabled = !state.voice || state.savingVoice;
  $("voice-ack").disabled = !state.voice || state.savingVoice;
  $("dictation-pause").disabled = !state.voice || state.savingVoice || state.dictating;
  $("import-cadence").disabled = $("remove-cadence").disabled = !state.voice || state.savingVoice;
  $("voice-grant").disabled = $("save-voice-grant").disabled = $("import-voice-grant").disabled =
    !state.voice || state.savingVoice;
  $("voice-stop").hidden = !state.playback;
  const owner = $("audience").value === "owner";
  $("lip-option").hidden = !owner;
  $("lip-sync").disabled = !state.voice || state.savingVoice || Boolean(state.playback);
  const light = owner && state.voice?.enabled && state.voice.lip_sync &&
    (!state.avatarEnabled || (state.avatarEngine && state.avatarEngine.state !== "running"));
  const showAvatar = owner && (state.avatarEnabled || Boolean(light));
  if ($("lip-portrait").hidden === Boolean(light)) {
    $("lip-portrait").hidden = !light;
    lipPortrait.stop();
  }
  $("avatar-panel").hidden = !showAvatar;
  $("chat-stage").dataset.avatar = String(showAvatar);
  const engine = state.avatarEngine;
  $("avatar-engine").hidden = $("avatar-engine-state").hidden = !engine;
  const choices = engine?.choices || [];
  $("avatar-engine-choice").hidden = !engine || choices.length < 2;
  syncIdleLoop(engine, showAvatar && !light);
  if (engine) {
    const running = Object.hasOwn(AVATAR_POLL_MS, engine.state);
    const failed = engine.state === "failed";
    const failureReason = engine.detail === "stage_stuck" ? "stage_stuck" : engine.reason;
    const reason = failed ? COPY[state.lang][`avatarReason_${failureReason}`] : "";
    const runtimeFailure = failed && ["engine_failed", "worker_exited"].includes(engine.reason);
    const status = runtimeFailure ? "avatar_failed_runtime" : `avatar_${engine.state}`;
    $("avatar-engine-state").textContent = tr(state.avatarBusy ? "avatar_starting" : status)
      + (reason && !state.avatarBusy ? ` (${reason})` : "");
    // The technical cause (missing file, import error) stays one hover away for the owner.
    $("avatar-engine-state").title = engine.state === "failed" ? engine.detail || "" : "";
    $("avatar-engine").textContent = tr(running ? "avatarStop" : "avatarStart");
    $("avatar-engine").disabled = state.avatarBusy;
    const select = $("avatar-engine-choice");
    select.setAttribute("aria-label", tr("avatarEngineChoice"));
    select.disabled = state.avatarBusy || running;
    if (choices.length > 1 && (select.options.length !== choices.length || select.dataset.lang !== state.lang)) {
      select.dataset.lang = state.lang;
      select.replaceChildren(...choices.map((name, index) => {
        const option = document.createElement("option");
        option.value = index === 0 ? "primary" : "numbered";
        option.textContent = name === "numbered" ? tr("avatarChoiceNumbered") :
          name === "avatar_ditto" ? "Ditto" : name;
        return option;
      }));
    }
    if (choices.length > 1) {
      const current = engine.engine === "numbered" ? "numbered" : "primary";
      select.value = running ? current : (state.avatarChoice || current);
    }
  }
  $("microphone").disabled = !state.enabled || state.sending || state.demoBusy ||
    ((state.dictating || state.savingVoice) && !state.microphone);
  $("microphone").setAttribute("aria-pressed", String(Boolean(state.microphone)));
  $("microphone").textContent = tr(state.microphone ? "recording" : "microphone");
  renderDemoSetup();
}

function renderDemoSetup() {
  const status = state.demoSetup?.state;
  const action = demoActions[status];
  $("demo-help").hidden = activityChat() || !demoMessages[status];
  notice("demo-status", demoMessages[status]);
  $("demo-action").hidden = !action;
  $("demo-action").disabled = state.demoBusy || state.sending || state.dictating;
  $("demo-action").textContent = action ? tr(action) : "";
  $("demo-undo").disabled = !state.sessionReady || state.demoBusy || state.sending || state.dictating;
}

let demoStatusRequest = 0;

async function readDemoStatus() {
  const avatarRevision = state.avatarBusy ? null : engineRequest;
  const demoRevision = demoStatusRequest;
  const session = await api("/api/session");
  if (session.avatar && avatarRevision === engineRequest && demoRevision === demoStatusRequest && !state.avatarBusy) {
    engineRequest += 1;
    applyAvatarSession(session.avatar);
  }
  return session.demo_setup;
}

async function refreshDemoAfterTurnError(request, code, pendingTurn) {
  let setup;
  try { setup = await readDemoStatus(); }
  catch { return; }
  if (request !== demoStatusRequest) return;
  state.demoSetup = setup;
  state.pendingDemoTurn = demoActions[setup?.state] ? pendingTurn : null;
  if (demoMessages[setup?.state] && $("chat-status").dataset.key === code) notice("chat-status");
  renderDemoSetup();
}

async function changeDemoSetup(undo = false) {
  if (state.demoBusy || state.sending || state.dictating) return;
  const retry = state.demoSetup?.state === "archive_stopped";
  if (!undo && !demoActions[state.demoSetup?.state]) return;
  demoStatusRequest += 1;
  if (!undo && state.pendingDemoTurn && state.voice?.enabled) unlockAudio();
  state.demoBusy = true;
  refreshSwitch();
  let resume;
  let noticeKey = "";
  try {
    if (!undo && retry) state.demoSetup = await readDemoStatus();
    else state.demoSetup = await api("/api/demo-setup", undo ? "DELETE" : "POST");
    if (undo) {
      state.pendingDemoTurn = null;
      stopVoice();
      if (state.demoSetup.consent_preserved || state.demoSetup.switch_preserved) {
        noticeKey = "demoUndoneWithPreservedSettings";
      } else {
        noticeKey = state.demoSetup.permissions_preserved ? "demoUndoneWithPreservedPermissions" : "demoUndone";
      }
    } else if (state.demoSetup?.state === "ready" && state.enabled) {
      resume = state.pendingDemoTurn;
      state.pendingDemoTurn = null;
    }
    notice("chat-status", noticeKey);
  } catch (error) {
    if (Object.hasOwn(demoArchiveStates, error.message)) state.demoSetup = { state: demoArchiveStates[error.message] };
    else notice("chat-status", error.message, true);
  } finally {
    state.demoBusy = false;
    refreshSwitch();
  }
  if (resume) {
    const input = $("message");
    if (state.restoredDraft === resume && input.value === resume.draft) {
      input.value = "";
      state.restoredDraft = null;
    }
    const drafts = state.unsent[resume.turn.audience];
    const index = drafts.indexOf(resume);
    if (index !== -1) drafts.splice(index, 1);
    await sendTurn(resume);
  }
}

function renderVoiceSettings() {
  if (!state.voice) return;
  $("voice-enabled").checked = state.voice.enabled;
  $("voice-ack").checked = state.voice.acknowledge;
  $("lip-sync").checked = Boolean(state.voice.lip_sync);
  $("dictation-pause").value = String(state.voice.dictation_pause_ms ?? 0);
  const { cadence, cadence_playback: playback } = state.voice;
  $("remove-cadence").hidden = !cadence;
  $("cadence-summary").textContent = cadence && playback
    ? [`${cadence.words_per_minute.toLocaleString(state.lang)} ${tr("cadenceRate")}`,
       `${playback.speed.toLocaleString(state.lang)}×`, `${tr("cadencePause")} ${playback.pause_ms} ms`].join(", ")
    : tr("noCadence");
  $("voice-profile").value = state.voice.voice_profile === "default" ? "default" : "own_voice";
}

function unlockAudio() {
  try {
    audioContext ??= new AudioContext();
    if (audioContext.state !== "running") audioContext.resume().catch(() => {});
  } catch { /* The reply can still be read in the conversation. */ }
}

function cancelJob(voice) {
  if (voice?.cancel_url) api(voice.cancel_url, "DELETE").catch(() => {});
}

function stopVoice(showNotice = false) {
  lipPortrait.stop();
  avatarPanel.stop();
  const playback = state.playback;
  if (!playback) return;
  state.playback = null;
  playback.controller.abort();
  cancelJob(playback.lead);
  cancelJob(playback.voice);
  notice("voice-status", showNotice ? "voice_stopped" : "");
  refreshSwitch();
}

function addAudioTimings(reply, timings) {
  if (!reply) return;
  for (const [key, value] of Object.entries(timings)) {
    if (value !== null) reply.timings_ms[key] = value;
  }
}

function showVoiceWarning(warning) {
  if (warning?.code) notice("voice-status", warning.code);
}

async function speakReply(playback, voice, reply) {
  if (!playback) return;
  if (state.playback !== playback) {
    cancelJob(voice);
    return;
  }
  playback.voice = voice;
  try {
    if (!voice?.stream_url || audioContext?.state !== "running") {
      throw new Error(voice?.reason || "voice_unavailable");
    }
    notice("voice-status", voice.warning?.code);
    let scheduleAvatar;
    if (voice.lip_sync === false && !voice.warning) notice("voice-status", "lipsMissing");
    try {
      scheduleAvatar = !$("lip-portrait").hidden && !voice.avatar_url
        ? lipPortrait.start(audioContext, playback.controller.signal)
        : avatarPanel.start(voice, audioContext, playback.controller.signal);
    }
    catch { /* The visual feed must not keep audio from playing. */ }
    // With the avatar on, the voice starts with the first video frame (or alone if none comes in time).
    const hold = scheduleAvatar?.ready
      ? Promise.race([
        scheduleAvatar.ready.then((ok) => ok && new Promise((resolve) => setTimeout(resolve, VIDEO_LEAD_MS))),
        new Promise((resolve) => setTimeout(resolve, VIDEO_WAIT_MS)),
      ])
      : null;
    await playSpeech(voice.stream_url, audioContext, playback.controller.signal,
      (timings) => addAudioTimings(reply, timings), showVoiceWarning, scheduleAvatar, hold);
  } catch (error) {
    if (!playback.controller.signal.aborted) {
      if (!["voice_truncated", "voice_profile_interrupted"].includes(error.message)) cancelJob(voice);
      notice("voice-status", COPY[state.lang][error.message] ? error.message : "voice_unavailable", true);
    }
  } finally {
    if (state.playback === playback) {
      lipPortrait.stop();
      avatarPanel.stop();
      state.playback = null;
      refreshSwitch();
    }
  }
}

async function liveReply(data, playback, showReply) {
  const response = await fetch("/api/reply/live", {
    method: "POST", headers: { "Content-Type": "application/json", "X-Hoard-Request": "1" },
    body: JSON.stringify(data),
  });
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).code || "network");
  let lead = Promise.resolve();
  let reply;
  for await (const event of readEvents(response)) {
    if (event.type === "error") throw new Error(event.code);
    if (event.type === "lead") {
      playback.lead = event.voice;
      if (state.playback === playback && audioContext?.state === "running") {
        notice("voice-status", event.voice.warning?.code || `voice_${event.kind}`);
        lead = playSpeech(event.voice.stream_url, audioContext, playback.controller.signal,
          (timings) => addAudioTimings(reply, timings), showVoiceWarning)
          .catch(() => cancelJob(event.voice));
      } else {
        cancelJob(event.voice);
      }
    }
    if (event.type === "reply") {
      reply = event.reply;
      showReply(reply);
    }
    if (event.type === "voice") {
      addAudioTimings(reply, event.timings_ms);
      playback.voice = event.voice;
      if (state.playback !== playback) cancelJob(event.voice);
      else void lead.then(() => speakReply(playback, event.voice, reply));
    }
  }
  if (!reply) throw new Error("network");
  if (state.playback === playback && !playback.voice) {
    stopVoice();
    notice("voice-status", "voice_unavailable", true);
  }
}

async function saveVoiceSettings() {
  if (!state.voice || state.savingVoice) return;
  const enabled = $("voice-enabled").checked;
  const selected = $("voice-profile").value;
  const current = state.voice.voice_profile === "default" ? "default" : "own_voice";
  if (!enabled || selected !== current) stopVoice();
  state.savingVoice = true;
  refreshSwitch();
  try {
    const saved = await api("/api/voice/settings", "PUT", {
      enabled, voice_profile: selected === current ? state.voice.voice_profile : selected, acknowledge: $("voice-ack").checked,
      dictation_pause_ms: Number($("dictation-pause").value),
      lip_sync: $("lip-sync").checked,
    });
    state.voice = { ...state.voice, ...saved };
    notice("voice-status");
  } catch (error) { notice("voice-status", error.message, true); }
  finally {
    state.savingVoice = false;
    renderVoiceSettings();
    refreshSwitch();
  }
}

async function changeCadence(file) {
  if (!state.voice || state.savingVoice) return;
  state.savingVoice = true;
  refreshSwitch();
  try {
    let data;
    if (file) {
      if (file.size > 65536) throw new Error("voice_grant_file_too_large");
      try { data = JSON.parse(await file.text()); }
      catch { throw new Error("cadence_invalid"); }
      if (data?.version !== "hoard.cadence/v1") throw new Error("cadence_invalid");
    }
    const saved = await api("/api/voice/cadence", file ? "PUT" : "DELETE", data);
    state.voice = { ...state.voice, ...saved };
    notice("voice-status", file ? "" : "cadence_removed");
  } catch (error) {
    notice("voice-status", error.message === "invalid_fields" ? "cadence_invalid" : error.message, true);
  } finally {
    state.savingVoice = false;
    renderVoiceSettings();
    refreshSwitch();
  }
}

// `text` comes from an imported file: it is parsed in memory and never written to the page.
async function saveVoiceGrant(text) {
  if (!state.voice || state.savingVoice) return;
  const input = $("voice-grant");
  const fromFile = typeof text === "string";
  if (!fromFile) grantChoice += 1;  // a pasted grant is the newest choice: a file still being read is dropped
  let grant;
  try {
    const data = JSON.parse(fromFile ? text : input.value);
    const selected = Array.isArray(data?.grants) ? data.grants.find((item) => item?.app_id === "hyde") : data;
    if (selected?.app_id !== "hyde" || !/^[0-9a-f]{32}$/.test(selected.profile_id) ||
        !/^[A-Za-z0-9_-]{43}$/.test(selected.key)) throw new Error();
    grant = { profile_id: selected.profile_id, app_id: selected.app_id, key: selected.key };
  } catch {
    notice("voice-status", fromFile ? "voice_grant_file_invalid" : "voice_grant_invalid", true);
    if (!fromFile) input.focus();
    return;
  }
  stopVoice();
  state.savingVoice = true;
  refreshSwitch();
  try {
    const saved = await api("/api/voice/profile", "PUT", grant);
    state.voice = { ...state.voice, ...saved };
    input.value = "";
    input.closest("details").open = false;
    notice("voice-status", "voice_grant_saved");
  } catch (error) { notice("voice-status", error.message, true); }
  finally {
    state.savingVoice = false;
    renderVoiceSettings();
    refreshSwitch();
  }
}

async function transcribeRecording(blob, lang, origin) {
  if (!blob.size) throw new Error("invalid_recording");
  if (blob.size > 12 * 1024 * 1024) throw new Error("recording_too_large");
  notice("voice-status", "transcribing");
  const send = () => fetch(`/api/voice/transcribe?lang=${lang}`, {
    method: "POST", headers: { "X-Hoard-Request": "1", "Content-Type": blob.type }, body: blob,
  });
  let response = await send();
  let result = await response.json().catch(() => ({}));
  if (response.status === 503 && result.code === "transcription_retry" && state.enabled) {
    notice("voice-status", "transcription_retry");
    response = await send();
    result = await response.json().catch(() => ({}));
  }
  if (!response.ok) {
    throw new Error(result.code === "transcription_retry" || !result.code ? "transcription_unavailable" : result.code);
  }
  if (!state.enabled) return;
  const input = $("message");
  if (threadKey() !== origin) {
    state.unsent[origin].push({ draft: result.text });
    notice("voice-status");
    return false;
  }
  const canSend = !input.value.trim() && state.lang === lang;
  input.value = [input.value.trim(), result.text].filter(Boolean).join(" ");
  input.focus();
  if (input.value.length > input.maxLength) {
    notice("voice-status", "transcription_too_long", true);
  } else {
    notice("voice-status");
    if (canSend) return true;
  }
}

async function toggleMicrophone() {
  if (state.microphone) {
    if (state.microphone.state === "recording") state.microphone.stop();
    return;
  }
  if (!state.enabled || state.dictating || state.sending) return;
  const origin = threadKey();
  const lang = state.lang;
  stopVoice();
  const pauseMs = state.voice?.dictation_pause_ms;
  if (state.voice?.enabled || pauseMs) unlockAudio();
  state.dictating = true;
  refreshSwitch();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (!state.enabled || origin !== threadKey()) {
      stream.getTracks().forEach((track) => track.stop());
      state.dictating = false;
      refreshSwitch();
      return;
    }
    const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"]
      .find((type) => MediaRecorder.isTypeSupported(type));
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const parts = [];
    let failed = false;
    recorder.addEventListener("dataavailable", (event) => parts.push(event.data));
    recorder.addEventListener("error", () => { failed = true; }, { once: true });
    recorder.addEventListener("stop", async () => {
      stream.getTracks().forEach((track) => track.stop());
      state.microphone = null;
      refreshSwitch();
      let send = false;
      try {
        if (failed) throw new Error("invalid_recording");
        if (state.enabled) send = await transcribeRecording(new Blob(parts, { type: recorder.mimeType }), lang, origin);
      } catch (error) {
        notice("voice-status", COPY[state.lang][error.message] ? error.message : "transcription_unavailable", true);
      } finally {
        state.dictating = false;
        refreshSwitch();
      }
      if (send && threadKey() === origin) $("composer").requestSubmit();
    }, { once: true });
    recorder.start();
    state.microphone = recorder;
    notice("voice-status");
    if (pauseMs) {
      try { finishOnPause(audioContext, recorder, pauseMs); }
      catch { notice("voice-status", "pauseUnavailable", true); }
    }
    refreshSwitch();
  } catch {
    stream?.getTracks().forEach((track) => track.stop());
    state.dictating = false;
    refreshSwitch();
    notice("voice-status", "microphone_unavailable", true);
  }
}

function renderUnsentDrafts() {
  const container = $("unsent-drafts");
  const drafts = state.unsent[threadKey()];
  container.hidden = drafts.length === 0;
  container.replaceChildren(...drafts.map((submission, index) => {
    const details = node("details");
    const restore = node("button", tr("restoreDraft"), "h-btn h-btn-s");
    restore.type = "button";
    restore.addEventListener("click", () => {
      const input = $("message");
      const parked = input.value ? [{ draft: input.value }] : [];
      drafts.splice(index, 1, ...parked);
      input.value = submission.draft;
      state.restoredDraft = submission;
      input.focus();
      renderUnsentDrafts();
    });
    details.append(node("summary", tr("unsentDraft")), node("p", submission.draft), restore);
    return details;
  }));
}

function renderChat() {
  const key = threadKey();
  if (key !== state.activeThread) {
    const input = $("message");
    state.drafts[state.activeThread] = { text: input.value, restored: state.restoredDraft };
    input.value = state.drafts[key]?.text || "";
    state.restoredDraft = state.drafts[key]?.restored || null;
    state.activeThread = key;
  }
  const messages = state.messages[key];
  const empty = node("p", tr(state.enabled ? (activityChat() ? "activityStart" : "start") : "off"), "muted empty");
  $("turns").replaceChildren(...(messages.length ? messages.map(({ reply, prompt }) => replyNode(reply, prompt)) : [empty]));
  renderUnsentDrafts();
  refreshSwitch();
}

function renderAudit() {
  const items = state.audit.map((reply) => {
    const item = replyNode(reply);
    const date = new Date(reply.at).toLocaleString(state.lang === "en" ? "en-GB" : "es-ES");
    item.prepend(node("p", `${date}. ${tr(reply.audience === "third_party" ? "thirdParty" : "owner")}, ${tr(reply.kind).toLowerCase()}`, "muted"));
    const timings = Object.entries(reply.timings_ms ?? {}).filter(([, ms]) => ms !== null);
    if (timings.length) {
      item.append(references("turnTimings", timings,
        ([key, ms]) => `${tr(`timing_${key}`)}: ${ms.toLocaleString(state.lang)} ms`));
    }
    return item;
  });
  $("audit-body").replaceChildren(...(items.length ? items : [node("p", tr("auditEmpty"), "muted")]));
}

async function readAudit() {
  try {
    state.audit = (await api("/api/audit")).turns;
    renderAudit();
    notice("audit-status");
  } catch (error) { notice("audit-status", error.message, true); }
}

function compare(pair) {
  const grid = node("div", undefined, "sample-grid");
  for (const side of ["a", "b"]) {
    const item = node("article", undefined, "sample");
    item.append(node("h2", side.toUpperCase()), node("p", pair[side]));
    grid.append(item);
  }
  return grid;
}

function button(label, action, style = "") {
  const item = node("button", tr(label), style === "primary" ? "h-btn h-btn-1" : "h-btn");
  item.type = "button";
  item.disabled = state.trialBusy;
  item.addEventListener("click", action);
  return item;
}

async function discardTrial() {
  if (state.trialBusy) return;
  state.trialBusy = true;
  renderTrial();
  try {
    await api("/api/trials/undo", "POST", { undo_token: state.trial.undo_token });
    state.trial = null;
  } catch (error) { notice("trial-status", error.message, true); }
  finally { state.trialBusy = false; renderTrial(); }
}

function revealed(trial) {
  const result = node("div");
  result.append(node("h2", tr("result")));
  const table = node("table", undefined, "table");
  const header = node("tr");
  for (const label of ["dimension", "score", "evaluated", "abstained"]) {
    const heading = node("th", tr(label));
    heading.scope = "col";
    header.append(heading);
  }
  const head = node("thead");
  head.append(header);
  table.append(head);
  const body = node("tbody");
  for (const dim of trial.rubric) {
    const row = node("tr");
    const score = trial.scores[dim];
    const title = node("th", tr(dim));
    title.scope = "row";
    row.append(title, node("td", score.score === null ? tr("unknownScore") : Math.round(score.score * 100) + "%"),
      node("td", score.evaluated), node("td", score.abstained));
    body.append(row);
  }
  table.append(body);
  result.append(table);
  for (const pair of trial.pairs) {
    const details = node("details", undefined, "reveal");
    const owner = trial.reveal[pair.prompt_id].toUpperCase();
    const replica = owner === "A" ? "B" : "A";
    details.append(node("summary", `${pair.prompt_id}: ${tr("ownerSlot").toLowerCase()} ${owner}, ${tr("replicaSlot").toLowerCase()} ${replica}`), compare(pair));
    result.append(details);
  }
  result.append(button("discard", discardTrial));
  return result;
}

async function finishTrial() {
  if (state.trialBusy) return;
  const token = state.trial.undo_token;
  state.trialBusy = true;
  renderTrial();
  try {
    state.trial = { ...await api(`/api/trials/${state.trial.id}/review`, "POST", { pairs: state.review }), undo_token: token };
    notice("trial-status");
  } catch (error) { notice("trial-status", error.message, true); }
  finally { state.trialBusy = false; renderTrial(); }
}

function renderTrial() {
  const trial = state.trial;
  $("trial-start").disabled = state.trialBusy;
  if (!trial) { $("trial-body").replaceChildren(); return; }
  if (trial.status === "revealed") { $("trial-body").replaceChildren(revealed(trial)); return; }
  const pair = trial.pairs[state.pair];
  const review = state.review[pair.prompt_id] ??= { dimensions: {}, identity_known: false };
  const caption = node("p", `${tr("pair")} ${state.pair + 1}/${trial.pairs.length}. ${tr(pair.context)}, ${pair.prompt_id}`, "muted");
  const card = node("div", undefined, "comparison");
  card.append(compare(pair));
  const controls = node("div", undefined, "trial-controls");
  const grading = node("div", undefined, "grading");
  for (const dim of trial.rubric) {
    const label = node("label", tr(dim));
    const select = node("select", undefined, "h-sel");
    select.dataset.dimension = dim;
    for (const grade of ["abstain", "match", "partial", "no_match"]) {
      const item = node("option", tr(grade));
      item.value = grade;
      select.append(item);
    }
    select.value = review.dimensions[dim] || "abstain";
    select.disabled = review.identity_known || state.trialBusy;
    select.addEventListener("change", () => { review.dimensions[dim] = select.value; });
    label.append(select);
    grading.append(label);
  }
  const known = node("label");
  const checkbox = node("input", undefined, "h-cas");
  checkbox.type = "checkbox";
  checkbox.checked = review.identity_known;
  checkbox.disabled = state.trialBusy;
  checkbox.addEventListener("change", () => {
    review.identity_known = checkbox.checked;
    grading.querySelectorAll("select").forEach((select) => { select.disabled = checkbox.checked; });
  });
  known.append(checkbox, node("span", tr("known")));
  const actions = node("div", undefined, "trial-actions");
  const back = button("previous", () => { state.pair--; renderTrial(); });
  back.disabled ||= state.pair === 0;
  actions.append(back, button("discard", discardTrial));
  const last = state.pair === trial.pairs.length - 1;
  actions.append(button(last ? "reveal" : "next", last ? finishTrial : () => { state.pair++; renderTrial(); }, "primary"));
  controls.append(grading, known, actions);
  card.append(controls);
  $("trial-body").replaceChildren(caption, card);
}

function localize() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-copy]").forEach((el) => { el.textContent = tr(el.dataset.copy); });
  document.querySelector("nav").setAttribute("aria-label", tr("nav"));
  $("message").placeholder = tr("message");
  for (const [id, key] of [["theme", "themeSwitch"], ["show-side", "side"], ["show-info", "info"]]) { $(id).title = tr(key); $(id).setAttribute("aria-label", tr(key)); }
  renderVoiceSettings();
  renderChat();
  renderTrial();
  renderAudit();
  for (const id of ["chat-status", "voice-status", "trial-status", "audit-status", "audience-status"]) {
    if ($(id).dataset.key) notice(id, $(id).dataset.key, $(id).dataset.error === "true");
  }
}

let studio;
let studioRequest = 0;
async function showStudio() {
  const request = ++studioRequest;
  studio?.close();
  stopVoice();
  try {
    const { mountStudio } = await import("./studio.js");
    if (request !== studioRequest || state.panel !== "studio") return;
    studio = mountStudio($("studio"), state.lang, api, async () => {
      const session = await api("/api/session");
      state.voice = session.voice;
      clearTimeout(idleRequest?.timer);
      idleRequest = null;
      avatarPanel.setIdle(null);
      engineRequest++;
      applyAvatarSession(session.avatar);
      renderVoiceSettings();
    });
  } catch {
    $("studio").textContent = tr("studioError");
  }
}

let scripts;
let scriptsRequest = 0;
async function showScripts() {
  const request = ++scriptsRequest;
  scripts?.close();
  scripts = null;
  const { mountScripts } = await import("./scripts.js");
  if (request !== scriptsRequest || state.panel !== "scripts") return;
  scripts = mountScripts({ side: $("scripts-side"), page: $("scripts"), info: $("scripts-info"), lang: state.lang, api, onInfo: () => look(null) });
}

/** On a phone one column is seen at a time: what is open, its list or its details. */
function look(column) {
  column ? $("app").dataset.ve = column : delete $("app").dataset.ve;
  $("show-side").innerHTML = icon(column === "lateral" ? "back" : "stack");
}
$("show-side").onclick = () => look($("app").dataset.ve === "lateral" ? null : "lateral");
$("show-info").onclick = () => look($("app").dataset.ve === "inspector" ? null : "inspector");
$("show-info").innerHTML = icon("controls");
$("theme").innerHTML = icon("theme");
for (const item of document.querySelectorAll("[data-icon]")) item.innerHTML = icon(item.dataset.icon);
$("theme").onclick = () => {
  const light = document.documentElement.dataset.theme !== "light";
  light ? document.documentElement.dataset.theme = "light" : delete document.documentElement.dataset.theme;
  localStorage.setItem("hyde.theme", light ? "light" : "dark");
};

$("lang").value = state.lang;
$("lang").addEventListener("change", () => {
  state.lang = $("lang").value;
  localize();
  if (state.panel === "studio") void showStudio();
  if (state.panel === "scripts") void showScripts();
});
const PANELS = ["chat", "scripts", "studio", "trial", "audit"];
const COLUMNS = { chat: "inspector", scripts: "" };
function openPanel(panel) {
  if (panel === state.panel) return;
  if (["studio", "scripts"].includes(panel) && (state.dictating || state.sending)) return;
  if (state.panel === "studio") {
    studioRequest++;
    studio?.close();
    studio = null;
  }
  if (state.panel === "scripts") {
    scriptsRequest++;
    scripts?.close();
    scripts = null;
  }
  state.panel = panel;
  $("app").dataset.panel = panel;
  $("app").dataset.sin = COLUMNS[panel] ?? "lateral inspector";
  for (const name of PANELS) {
    $(name).hidden = name !== panel;
    $("nav-" + name).setAttribute("aria-pressed", String(name === panel));
  }
  for (const part of document.querySelectorAll("[data-part]")) part.hidden = part.dataset.part !== panel;
  $("show-side").hidden = !(panel in COLUMNS);
  $("show-info").hidden = panel !== "scripts";
  look(null);
  if (panel === "audit") readAudit();
  if (panel === "studio") void showStudio();
  if (panel === "scripts") {
    stopVoice();
    if (!location.hash.startsWith("#scripts")) history.replaceState(null, "", "#scripts");
    void showScripts();
  } else if (location.hash.startsWith("#scripts")) history.replaceState(null, "", location.pathname + location.search);
}
document.querySelectorAll("nav [data-panel]").forEach((item) => {
  item.addEventListener("click", () => openPanel(item.dataset.panel));
});
addEventListener("hashchange", () => { if (location.hash.startsWith("#scripts") && state.sessionReady) openPanel("scripts"); });

const word = (key) => ({ es: COPY.es[key], en: COPY.en[key] });
window.hoardGestures = Object.assign(window.hoardGestures || {}, {
  ctrlK: true,
  open: (thing) => { location.hash = `#scripts/${thing.id}`; },
  actions: () => [
    { id: "new-script", title: { es: "Guion nuevo", en: "New script" }, icon: "plus", run: () => { location.hash = "#scripts/new"; } },
    { id: "rehearse", title: { es: "Ensayar este guion", en: "Rehearse this script" }, icon: "video", keys: "E", when: () => Boolean(scripts?.current()), run: () => scripts.rehearse() },
    { id: "undo-script", title: { es: "Deshacer el último cambio", en: "Undo the last change" }, icon: "previous", when: () => Boolean(scripts?.current()?.can_undo), run: () => scripts.undo() },
    ...PANELS.map((panel) => ({ id: "go-" + panel, title: word(panel), icon: "arrow", run: () => openPanel(panel) })),
  ],
});
document.addEventListener("keydown", (event) => {
  if (event.key.toLowerCase() !== "e" || event.ctrlKey || event.metaKey || event.altKey || event.target.closest?.("input, textarea, select, [contenteditable], .prompter")) return;
  if (scripts?.current()) { event.preventDefault(); scripts.rehearse(); }
});
look(null);
$("nav-chat").setAttribute("aria-pressed", "true");
$("nav-scripts").setAttribute("aria-pressed", "false");
$("nav-trial").setAttribute("aria-pressed", "false");
$("nav-audit").setAttribute("aria-pressed", "false");
$("chat-source").addEventListener("change", () => {
  stopVoice();
  notice("chat-status");
  renderChat();
});
$("activity-refresh").addEventListener("click", async () => {
  $("activity-refresh").disabled = true;
  try {
    const result = await api("/api/activity/refresh", "POST");
    if (!result.activity_sources.length) throw new Error("activity_unavailable");
    notice("chat-status", "activityRefreshed");
  } catch (error) { notice("chat-status", error.message, true); }
  finally { refreshSwitch(); }
});
$("audience").addEventListener("change", () => {
  stopVoice();
  renderChat();
  notice("audience-status", "audienceChanged");
});
$("voice-enabled").addEventListener("change", saveVoiceSettings);
$("voice-profile").addEventListener("change", saveVoiceSettings);
$("voice-ack").addEventListener("change", saveVoiceSettings);
$("lip-sync").addEventListener("change", saveVoiceSettings);
$("dictation-pause").addEventListener("change", saveVoiceSettings);
$("import-cadence").addEventListener("click", () => $("cadence-file").click());
$("cadence-file").addEventListener("change", (event) => {
  const [file] = event.target.files;
  event.target.value = "";
  if (file) void changeCadence(file);
});
$("remove-cadence").addEventListener("click", () => changeCadence());
$("save-voice-grant").addEventListener("click", saveVoiceGrant);
// The grant file exported from Boltagon goes through the same checks as a pasted one, without showing the key.
$("import-voice-grant").addEventListener("click", () => $("voice-grant-file").click());
// Only the owner's latest choice counts, pasted or imported: a file whose reading finishes after any newer
// choice is dropped.
let grantChoice = 0;
$("voice-grant-file").addEventListener("change", async (event) => {
  const [file] = event.target.files || [];
  event.target.value = "";
  const choice = ++grantChoice;
  if (!file) return;
  if (file.size > 65536) {
    notice("voice-status", "voice_grant_file_too_large", true);
    return;
  }
  const text = await file.text().catch(() => "");
  while (state.savingVoice && choice === grantChoice) await new Promise((resolve) => setTimeout(resolve, 50));
  if (choice !== grantChoice) return;
  await saveVoiceGrant(text);
});
$("voice-grant").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    saveVoiceGrant();
  }
});
$("voice-stop").addEventListener("click", () => stopVoice(true));
const AVATAR_POLL_MS = { starting: 3000, warming: 3000, running: 6000, returning: 3000 };
let avatarPoll = null;
// An older poll or session response must not undo the owner's latest start or stop.
let engineRequest = 0;

function applyAvatarEngine(engine) {
  if (state.avatarEngine?.state === "running" && engine?.state !== "running") avatarPanel.stop();
  state.avatarEngine = engine;
  refreshSwitch();
  watchAvatarEngine();
}

function applyAvatarSession(avatar) {
  state.avatarEnabled = avatar?.enabled === true;
  applyAvatarEngine(avatar?.engine || null);
}

function watchAvatarEngine() {
  clearTimeout(avatarPoll);
  const delay = state.avatarEngine?.state === "lent" ? 6000 : AVATAR_POLL_MS[state.avatarEngine?.state];
  if (!delay || state.avatarBusy) return;
  avatarPoll = setTimeout(async () => {
    const request = ++engineRequest;
    try {
      const engine = await api("/api/avatar/engine");
      if (request === engineRequest) applyAvatarEngine(engine);
    } catch {
      // A missed status request leaves the last worker state visible until the next poll.
      if (request === engineRequest) watchAvatarEngine();
    }
  }, delay);
}
$("avatar-engine-choice").addEventListener("change", (event) => {
  state.avatarChoice = event.target.value;
});
$("avatar-engine").addEventListener("click", async () => {
  if (!state.avatarEngine || state.avatarBusy) return;
  const running = Object.hasOwn(AVATAR_POLL_MS, state.avatarEngine.state);
  const action = running ? "stop" : "start";
  if (action === "stop") avatarPanel.stop();
  const body = { action };
  if (action === "start" && (state.avatarEngine.choices || []).length > 1) {
    body.engine = state.avatarChoice || (state.avatarEngine.engine === "numbered" ? "numbered" : "primary");
  }
  state.avatarBusy = true;
  clearTimeout(avatarPoll);
  const request = ++engineRequest;
  refreshSwitch();
  let engine;
  try {
    engine = await api("/api/avatar/engine", "POST", body);
  } catch {
    engine = { ...state.avatarEngine, state: "failed" };
  } finally {
    state.avatarBusy = false;
  }
  if (request === engineRequest) applyAvatarEngine(engine);
});
$("microphone").addEventListener("click", toggleMicrophone);
$("demo-action").addEventListener("click", () => changeDemoSetup());
$("demo-undo").addEventListener("click", () => changeDemoSetup(true));
$("enable").addEventListener("click", async () => {
  if (!state.sessionReady || state.switching) return;
  state.switching = true;
  refreshSwitch();
  try {
    state.enabled = (await api("/api/enable", "PUT", { enabled: !state.enabled })).enabled;
    if (!state.enabled) {
      stopVoice();
      studio?.stop();
      if (state.microphone?.state === "recording") state.microphone.stop();
    }
    notice("chat-status");
  } catch (error) { notice("chat-status", error.message, true); }
  finally { state.switching = false; renderChat(); }
});
$("message").addEventListener("input", () => { state.restoredDraft = null; });
$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!state.enabled || state.sending || state.dictating || state.demoBusy) return;
  const input = $("message");
  const draft = input.value;
  const message = draft.trim();
  if (!message || message.length > input.maxLength) return;
  state.pendingDemoTurn = null;
  state.restoredDraft = null;
  input.value = "";
  input.focus();
  const turn = { message, audience: $("audience").value, intent: $("intent").value, lang: state.lang };
  if (activityChat()) turn.activity = true;
  const previous = state.messages[threadKey(turn)].at(-1);
  if (previous && (turn.activity || previous.reply.kind === "answer") && !previous.reply.evidence.length) {
    if (turn.activity) turn.activity_context = previous.reply.activity_context;
    turn.previous = { request: previous.prompt, answer: Array.from(previous.reply.text).slice(0, 3500).join("").trim() };
  }
  void sendTurn({ turn, draft });
});

async function sendTurn(submission) {
  const { turn, draft } = submission;
  const { message, audience } = turn;
  const demoRequest = ++demoStatusRequest;
  stopVoice();
  const speak = Boolean(state.voice?.enabled && !state.savingVoice);
  if (speak) unlockAudio();
  const playback = speak ? { controller: new AbortController() } : null;
  state.playback = playback;
  state.sending = true;
  renderUnsentDrafts();
  refreshSwitch();
  notice("chat-status", "sending");
  notice("voice-status", speak ? "voice_waiting" : "");
  let delivered = false;
  const showReply = (reply) => {
    delivered = true;
    state.messages[threadKey(turn)].push({ prompt: message, reply });
    notice("chat-status");
    renderChat();
  };
  try {
    const data = { ...turn, speak };
    if (speak) await liveReply(data, playback, showReply);
    else showReply(await api("/api/reply", "POST", data));
  } catch (error) {
    if (!delivered) {
      const input = $("message");
      if (threadKey() === threadKey(turn) && input.value === "") {
        input.value = draft;
        state.restoredDraft = submission;
      } else {
        state.unsent[threadKey(turn)].push(submission);
      }
    }
    const code = error.message;
    if (code === "disabled") state.enabled = false;
    if (playback && state.playback === playback) stopVoice();
    let noticeKey = code;
    if (demoTurnErrors.has(code)) {
      const archiveState = demoArchiveStates[code];
      if (archiveState) {
        state.demoSetup = { state: archiveState };
        if (!delivered && demoActions[archiveState]) state.pendingDemoTurn = submission;
        noticeKey = "";
      } else {
        void refreshDemoAfterTurnError(demoRequest, code, delivered ? null : submission);
      }
    }
    notice("chat-status", noticeKey, true);
  } finally { state.sending = false; renderChat(); }
}
$("trial-start").addEventListener("click", async () => {
  if (state.trialBusy) return;
  if (state.trial) await discardTrial();
  if (state.trial) return;
  state.trialBusy = true;
  renderTrial();
  try {
    const result = await api("/api/trials/demo", "POST", { lang: state.lang });
    if (result.status === "abstain") { notice("trial-status", result.reason); return; }
    state.trial = result;
    state.pair = 0;
    state.review = {};
    notice("trial-status");
  } catch (error) { notice("trial-status", error.message, true); }
  finally { state.trialBusy = false; renderTrial(); }
});
$("audit-refresh").addEventListener("click", readAudit);

localize();
try {
  const session = await api("/api/session");
  document.title = session.name;
  $("brand").textContent = session.name.replace(/['’]s Hoard$/, "");
  state.enabled = session.enabled;
  state.hasActivity = Boolean(session.activity_sources?.length);
  state.voice = session.voice;
  engineRequest += 1;
  state.demoSetup = session.demo_setup;
  applyAvatarSession(session.avatar);
  $("demo-credential-warning").hidden = !session.demo_credential_override_missing;
  state.sessionReady = true;
  if (["#studio", "#prosody", "#interview"].includes(location.hash)) {
    refreshSwitch();
    $("nav-studio").click();
  } else if (location.hash.startsWith("#scripts")) {
    refreshSwitch();
    openPanel("scripts");
  }
  renderVoiceSettings();
  renderChat();
} catch (error) { notice("chat-status", error.message, true); }
