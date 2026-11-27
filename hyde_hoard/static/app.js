const $ = (id) => document.getElementById(id);
const COPY = {
  es: {
    chat: "Conversación", trial: "Ensayo de estilo", audit: "Registro", language: "Idioma", nav: "Secciones",
    demoOnly: "Archivo de demostración", enabled: "Doble activo", disabled: "Doble apagado",
    enable: "Activar", disable: "Apagar", audience: "Audiencia", owner: "Solo para mí", thirdParty: "Terceros",
    intent: "Tipo de respuesta", auto: "Automático", answer: "Respuesta", memory: "Recuerdo",
    opinion: "Opinión", inference: "Inferencia", message: "Mensaje", send: "Enviar", sending: "Preparando respuesta…",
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
    persona_unconfigured: "Falta configurar una clave de agente para el archivo de demostración.",
    persona_denied: "La ficha de esta audiencia no está autorizada.",
    persona_unavailable: "El archivo de demostración no está disponible.",
    invalid_persona: "La ficha recibida no es válida.", persona_changed: "La ficha ha cambiado. Vuelve a enviar el turno.",
    disclosure_required: "Esta respuesta para terceros necesita un aviso de doble digital coherente.",
    unsupported_citation: "El borrador incluía una cita sin respaldo.",
    model_unavailable: "El modelo local no está disponible.", invalid_reply: "El modelo no devolvió una respuesta válida.",
    network: "No se pudo completar la operación.", invalid_fields: "Revisa los campos e inténtalo de nuevo.",
  },
  en: {
    chat: "Conversation", trial: "Style trial", audit: "Activity log", language: "Language", nav: "Sections",
    demoOnly: "Demo archive", enabled: "Double on", disabled: "Double off",
    enable: "Turn on", disable: "Turn off", audience: "Audience", owner: "Just me", thirdParty: "Third parties",
    intent: "Reply type", auto: "Automatic", answer: "Answer", memory: "Memory",
    opinion: "Opinion", inference: "Inference", message: "Message", send: "Send", sending: "Preparing reply…",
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
    persona_unconfigured: "Configure a demo archive agent key.",
    persona_denied: "The sheet for this audience is unavailable or its permission was revoked.",
    persona_unavailable: "The demo archive is unavailable.",
    invalid_persona: "The received persona sheet is invalid.", persona_changed: "The sheet changed. Send the turn again.",
    disclosure_required: "This reply to third parties requires a consistent digital-double disclosure.",
    unsupported_citation: "The draft included an unsupported citation.",
    model_unavailable: "The local model is unavailable.", invalid_reply: "The model did not return a valid reply.",
    network: "The operation could not be completed.", invalid_fields: "Check the fields and try again.",
  },
};
const state = {
  lang: new URLSearchParams(location.search).get("lang") === "en" ? "en" : "es",
  enabled: false, switching: false, sending: false, panel: "chat", messages: { owner: [], third_party: [] },
  trial: null, review: {}, pair: 0, trialBusy: false, audit: [],
};
const tr = (key) => COPY[state.lang][key] || key;
const node = (tag, text, className) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
};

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

function replyNode(reply, prompt) {
  const item = node("article", undefined, "turn");
  if (prompt) item.append(node("p", `${tr("you")} · ${prompt}`, "prompt"));
  item.append(node("strong", tr("double")), node("p", reply.text));
  if (reply.evidence.length) {
    item.append(references("evidence", reply.evidence, (ref) => `${ref.claim_id || ref.card_id} · ${ref.source_id}`));
  }
  if (reply.persona_sources.length) {
    item.append(references("personaSources", reply.persona_sources, (ref) => `${ref.card_id} · ${ref.source_id}`));
  }
  return item;
}

function refreshSwitch() {
  $("state-label").textContent = tr(state.enabled ? "enabled" : "disabled");
  $("state-label").dataset.active = state.enabled;
  $("enable").textContent = tr(state.enabled ? "disable" : "enable");
  $("enable").disabled = state.switching;
  $("enable").setAttribute("aria-pressed", String(state.enabled));
  $("send").disabled = !state.enabled || state.sending;
  $("send").textContent = tr(state.sending ? "sending" : "send");
  $("composer-note").textContent = tr($("audience").value === "third_party" ? "thirdNote" : "ownerNote");
}

function renderChat() {
  const messages = state.messages[$("audience").value];
  const empty = node("p", tr(state.enabled ? "start" : "off"), "muted empty");
  $("turns").replaceChildren(...(messages.length ? messages.map(({ reply, prompt }) => replyNode(reply, prompt)) : [empty]));
  refreshSwitch();
}

function renderAudit() {
  const items = state.audit.map((reply) => {
    const item = replyNode(reply);
    const date = new Date(reply.at).toLocaleString(state.lang === "en" ? "en-GB" : "es-ES");
    item.prepend(node("p", `${date} · ${tr(reply.audience === "third_party" ? "thirdParty" : "owner")} · ${tr(reply.kind)}`, "muted"));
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

function button(label, action, style = "quiet") {
  const item = node("button", tr(label), style);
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
    details.append(node("summary", `${pair.prompt_id} · ${tr("ownerSlot")} ${owner} · ${tr("replicaSlot")} ${replica}`), compare(pair));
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
  const caption = node("p", `${tr("pair")} ${state.pair + 1}/${trial.pairs.length} · ${pair.prompt_id} · ${tr(pair.context)}`, "muted");
  const card = node("div", undefined, "comparison");
  card.append(compare(pair));
  const controls = node("div", undefined, "trial-controls");
  const grading = node("div", undefined, "grading");
  for (const dim of trial.rubric) {
    const label = node("label", tr(dim));
    const select = node("select");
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
  const checkbox = node("input");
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
  renderChat();
  renderTrial();
  renderAudit();
  for (const id of ["chat-status", "trial-status", "audit-status"]) {
    if ($(id).dataset.key) notice(id, $(id).dataset.key, $(id).dataset.error === "true");
  }
}

$("lang").value = state.lang;
$("lang").addEventListener("change", () => { state.lang = $("lang").value; localize(); });
document.querySelectorAll("[data-panel]").forEach((item) => {
  item.addEventListener("click", () => {
    state.panel = item.dataset.panel;
    for (const panel of ["chat", "trial", "audit"]) {
      $(panel).hidden = panel !== state.panel;
      $("nav-" + panel).setAttribute("aria-pressed", String(panel === state.panel));
    }
    if (state.panel === "audit") readAudit();
  });
});
$("nav-chat").setAttribute("aria-pressed", "true");
$("nav-trial").setAttribute("aria-pressed", "false");
$("nav-audit").setAttribute("aria-pressed", "false");
$("audience").addEventListener("change", renderChat);
$("enable").addEventListener("click", async () => {
  state.switching = true;
  refreshSwitch();
  try {
    state.enabled = (await api("/api/enable", "PUT", { enabled: !state.enabled })).enabled;
    notice("chat-status");
  } catch (error) { notice("chat-status", error.message, true); }
  finally { state.switching = false; renderChat(); }
});
$("composer").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.enabled || state.sending) return;
  const message = $("message").value.trim();
  if (!message) return;
  const audience = $("audience").value;
  state.sending = true;
  refreshSwitch();
  notice("chat-status", "sending");
  try {
    const reply = await api("/api/reply", "POST", { message, audience, intent: $("intent").value, lang: state.lang });
    state.messages[audience].push({ prompt: message, reply });
    if ($("message").value.trim() === message) $("message").value = "";
    notice("chat-status");
  } catch (error) {
    if (error.message === "disabled") state.enabled = false;
    notice("chat-status", error.message, true);
  } finally { state.sending = false; renderChat(); }
});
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
  document.title = $("brand").textContent = session.name;
  state.enabled = session.enabled;
  renderChat();
} catch (error) { notice("chat-status", error.message, true); }
