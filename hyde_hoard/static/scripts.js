// Scripts to say in front of the camera: the list, the text by blocks with its times, how it went and what is proposed.
import { followProposals } from "./script-proposals.js";
import { openPrompter } from "./prompter.js";

export const clock = seconds => `${Math.floor(Math.max(0, seconds) / 60)}:${String(Math.floor(Math.max(0, seconds)) % 60).padStart(2, "0")}`;
export function make(tag, props = {}, ...children) {
  const { data, aria, ...rest } = props;
  const item = Object.assign(document.createElement(tag), rest);
  for (const [name, value] of Object.entries(data ?? {})) item.dataset[name] = value;
  for (const [name, value] of Object.entries(aria ?? {})) item.setAttribute("aria-" + name, value);
  item.append(...children.flat().filter(child => child !== null && child !== undefined && child !== false));
  return item;
}

const url = "/api/scripts";
// What was being written and not yet saved survives a change of section or of language.
let draft = "";

export function mountScripts(root, lang, api) {
  const t = (es, en) => lang === "es" ? es : en;
  const errors = {
    script_empty: t("Hace falta algo que decir.", "There has to be something to say."),
    script_changed: t("El guion ha cambiado. Se ha vuelto a cargar.", "The script changed. It was loaded again."),
    script_document_type: t("Usa un texto, Markdown, HTML, PDF, DOCX, ODT, RTF, EPUB o PPTX.", "Use a text, Markdown, HTML, PDF, DOCX, ODT, RTF, EPUB or PPTX file."),
    script_document: t("No se ha podido leer el documento.", "The document could not be read."),
    script_document_empty: t("El documento no tiene texto.", "The document has no text."),
    script_too_long: t("El texto es demasiado largo.", "The text is too long."),
    nothing_to_undo: t("No hay nada que deshacer.", "There is nothing to undo."),
  };
  const say = (text, bad = false) => { note.textContent = text; note.dataset.error = bad; };
  const fail = error => say(errors[error.message] ?? t("No se ha podido completar.", "It could not be completed."), true);
  const button = (label, run, className = "quiet", props = {}) => make("button", { type: "button", className, textContent: label, onclick: run, ...props });

  let closed = false, script = null, shown = null, prompter = null, editing = null, visits = 0;

  const note = make("p", { className: "notice", role: "status" });
  const picker = make("input", { type: "file", hidden: true, multiple: true, id: "script-file", accept: ".txt,.md,.markdown,.html,.htm,.pdf,.docx,.odt,.rtf,.epub,.pptx" });
  const heading = make("h1", { id: "scripts-title", textContent: t("Guiones", "Scripts") });
  const head = make("div", { className: "section-head" }, heading, make("div", { className: "script-actions" },
    button(t("Fichero", "File"), () => picker.click()), button(t("Guion nuevo", "New script"), () => { location.hash = "#scripts/new"; }, "primary", { id: "script-add" })));
  const body = make("div", { id: "script-body" });
  root.replaceChildren(head, picker, note, body);
  picker.onchange = () => { upload([...picker.files]); picker.value = ""; };

  /* ------------------------------------------------------------ list */
  const search = make("input", { type: "search", className: "script-field", id: "script-search", placeholder: t("Buscar guiones", "Search scripts"), aria: { label: t("Buscar guiones", "Search scripts") } });
  const list = make("ul", { className: "script-list" });
  let typed;
  search.oninput = () => { clearTimeout(typed); typed = setTimeout(load, 180); };

  async function load() {
    const { items } = await api(`${url}?limit=200&query=${encodeURIComponent(search.value.trim())}`).catch(error => { fail(error); return { items: [] }; });
    if (closed) return;
    list.replaceChildren(...items.map(item => make("li", {}, make("a", { href: `#scripts/${item.id}`, data: { hoardThing: item.uri, hoardTitle: item.title, hoardType: "text" } },
      make("span", { textContent: item.title }), make("small", { textContent: clock(item.seconds) })))));
    if (!items.length) list.append(make("li", { className: "muted", textContent: search.value ? t("Ningún guion coincide.", "No script matches.") : t("Todavía no hay ninguno.", "There are none yet.") }));
  }

  async function upload(files) {
    for (const file of files) {
      say(t("Leyendo ", "Reading ") + file.name);
      try {
        const response = await fetch(`${url}/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "X-Hoard-Request": "1" }, body: file });
        const made = await response.json();
        if (!response.ok) throw new Error(made.code);
        if (closed) return;
        say("");
        location.hash = `#scripts/${made.id}`;
      } catch (error) { fail(error); }
    }
  }

  /* ------------------------------------------------------------ text */
  const title = make("input", { className: "script-field script-title", id: "script-title", maxLength: 200, aria: { label: t("Título", "Title") } });
  const undo = button(t("Deshacer", "Undo"), () => change(() => api(`${url}/${script.id}/undo?revision=${script.revision}`, "POST")), "quiet", { id: "script-undo" });
  const play = button(t("Ensayar", "Rehearse"), () => rehearse(), "primary", { id: "script-rehearse" });
  const strip = make("div", { className: "proposal-strip", hidden: true, role: "group" });
  const doc = make("div", { className: "script-doc chat-shell", data: { look: "content" } });
  const info = make("aside", { className: "script-info" });
  const back = () => make("a", { className: "script-back", href: "#scripts", textContent: "‹ " + t("Todos los guiones", "All scripts") });
  title.onchange = () => change(() => api(`${url}/${script.id}`, "PATCH", { title: title.value }));
  title.onkeydown = event => { if (event.key === "Enter") title.blur(); };
  const proposed = followProposals({ strip, lang, repaint: () => { if (script) draw(); }, reload: () => script && open(script.id) });

  async function change(run) {
    try {
      const data = await run();
      if (closed || !data?.blocks) return data;
      say("");
      show(data);
      return data;
    } catch (error) {
      fail(error);
      if (error.message === "script_changed") open(script.id);
    }
    return null;
  }

  function show(data) {
    const another = data.id !== script?.id;
    script = data;
    if (another) shown = null;
    if (shown && !data.tries.some(item => item.id === shown)) shown = null;
    root.dataset.hoardThing = data.uri;
    if (document.activeElement !== title) title.value = data.title;
    undo.disabled = !data.can_undo;
    if (!body.contains(doc)) body.replaceChildren(back(), make("div", { className: "script-bar" }, title, undo, play), strip, make("div", { className: "script-page" }, doc, info));
    proposed.open(data.uri);
    draw();
    drawInfo();
  }

  const attempt = () => script.tries.find(item => item.id === shown);

  /** The sentences of a block, with how each one went in the rehearsal that is chosen. */
  function sentences(block, went) {
    return block.sentences.map((text, index) => {
      const row = went?.sentences.find(item => item.block === block.id && item.index === index);
      const span = make("span", { className: "sentence", textContent: text + " " });
      if (!row) return span;
      span.dataset.state = row.state;
      if (row.times > 1) span.dataset.times = row.times;
      if (row.state !== "skipped" && !row.heard) return span;
      if (row.heard) span.dataset.heard = "";
      const swap = words => event => { event.stopPropagation(); change(() => api(`${url}/${script.id}/sentence`, "PUT", { block: block.id, index, text: words })); };
      return make("span", { className: "went" }, span,
        make("span", { className: "went-said" }, row.heard ? make("q", { textContent: row.heard }) : make("span", { textContent: t("No la dijiste", "You did not say it") }),
          row.heard ? button(t("Usar lo que dije", "Use what I said"), swap(row.heard[0].toUpperCase() + row.heard.slice(1) + (text.match(/[.!?…]+$/)?.[0] ?? ""))) : null,
          button(t("Quitar", "Take out"), swap(""))));
    });
  }

  function draw() {
    if (editing) return;
    const went = attempt();
    const added = proposed.added();
    const extra = after => added.filter(item => (item.after ?? null) === after).map(item => make("div", { className: `block ${item.item.kind} arriving`, data: { change: item.id } }, make("time"), make("div", {}, make("ins", { textContent: item.item.text }), item.controls)));
    doc.replaceChildren(...proposed.at("title"), ...proposed.at("target_s", value => value ? clock(value) : t("sin límite", "no limit")), ...extra(null), ...script.blocks.flatMap(block => {
      const instead = proposed.text(`blocks/${block.id}/text`, block.text);
      const tag = block.kind === "heading" ? "h2" : "p";
      const text = make(tag, { className: "said", tabIndex: 0 }, instead ?? (block.kind === "say" ? sentences(block, went) : block.text));
      const leaving = proposed.leaving(block.id);
      const holder = make("div", {}, text, ...leaving, ...proposed.at(`blocks/${block.id}/kind`));
      const row = make("div", { className: `block ${block.kind}${leaving.length ? " leaving" : ""}`, data: { block: block.id } }, make("time", { textContent: clock(block.at_ms / 1000) }), holder,
        button("⋯", () => actions(row, block), "quiet more", { title: t("Más acciones", "More actions"), aria: { label: t("Más acciones", "More actions"), expanded: "false" } }));
      text.onclick = event => { if (!instead && !event.target.closest("button") && !getSelection().toString()) edit(row, block); };
      text.onkeydown = event => { if (event.key === "Enter" && event.target === text && !instead) { event.preventDefault(); edit(row, block); } };
      return [row, ...extra(block.id)];
    }));
  }

  function edit(row, block, isNew = false) {
    const area = make("textarea", { className: "said", value: block.text, aria: { label: t("Texto", "Text") } });
    const fit = () => { area.style.height = "auto"; area.style.height = `${area.scrollHeight + 2}px`; };
    editing = block.id;
    row.querySelector(".block-actions")?.remove();
    row.children[1].replaceChildren(area);
    row.classList.add("editing");
    fit();
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
    area.oninput = fit;
    let done = false;
    const end = async keep => {
      if (done) return;
      done = true;
      editing = null;
      if (keep && isNew && area.value.trim()) await change(() => api(`${url}/${script.id}/blocks`, "POST", { text: area.value.trim(), kind: block.kind, after: block.after }));
      else if (keep && !isNew && area.value.trim() !== block.text) await change(() => api(`${url}/${script.id}/blocks/${block.id}`, "PUT", { text: area.value, revision: script.revision }));
      if (!closed) draw();
    };
    area.onblur = () => end(true);
    area.onkeydown = event => {
      if (event.key === "Escape") { event.stopPropagation(); end(false); }
      if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); end(true); }
    };
  }

  /** What can be done with a block, under it. */
  function actions(row, block) {
    const more = row.querySelector(".more");
    const open = row.querySelector(".block-actions");
    for (const other of doc.querySelectorAll(".block-actions")) { other.parentElement.querySelector(".more")?.setAttribute("aria-expanded", "false"); other.remove(); }
    if (open) return;
    const put = body => change(() => api(`${url}/${script.id}/blocks/${block.id}`, "PUT", body));
    const kinds = { say: t("Convertir en texto para decir", "Turn into text to say"), heading: t("Convertir en apartado", "Turn into a section"), cue: t("Convertir en indicación", "Turn into a direction") };
    more.setAttribute("aria-expanded", "true");
    row.append(make("div", { className: "block-actions" },
      button(t("Añadir debajo", "Add below"), () => {
        const fresh = make("div", { className: "block say" }, make("time"), make("div"));
        row.after(fresh);
        edit(fresh, { text: "", kind: "say", after: block.id }, true);
      }),
      ...Object.entries(kinds).filter(([kind]) => kind !== block.kind).map(([kind, label]) => button(label, () => put({ kind }))),
      block.kind === "say" ? button(t("Ensayar desde aquí", "Rehearse from here"), () => rehearse(block.id)) : null,
      button(t("Quitar", "Take out"), () => put({ text: "" }))));
  }

  /* ------------------------------------------------------------ times */
  function drawInfo() {
    const went = attempt();
    const target = make("input", { type: "number", className: "script-field", min: 0, max: 360, step: 0.5, value: script.target_s ? script.target_s / 60 : "", placeholder: "—", id: "script-target" });
    target.onchange = () => change(() => api(`${url}/${script.id}`, "PATCH", { target_s: Math.round(Number(target.value || 0) * 60) }));
    const over = script.target_s ? script.seconds - script.target_s : 0;
    const part = text => make("h2", { textContent: text });
    const total = item => item.said + item.changed + item.skipped + item.unread;
    const facts = rows => make("dl", { className: "script-facts" }, ...rows.filter(([, value]) => value).flatMap(([label, value]) => [make("dt", { textContent: label }), make("dd", { textContent: value })]));
    info.replaceChildren(
      make("p", { className: "script-time" }, make("b", { textContent: clock(script.seconds) }), make("span", { className: "muted", textContent: over > 5 ? t(`Sobran ${clock(over)}`, `${clock(over)} too long`) : over < -5 ? t(`Faltan ${clock(-over)}`, `${clock(-over)} to fill`) : t("Duración prevista", "Expected length") })),
      make("label", { className: "script-minutes" }, make("span", { textContent: t("Minutos", "Minutes") }), target),
      facts([[t("Palabras", "Words"), String(script.words)], [t("Ritmo", "Pace"), `${script.wpm} ${t("por minuto", "a minute")}`], [t("Viene de", "Comes from"), script.source?.title ?? script.source?.uri]]),
      part(t("Ensayos", "Rehearsals")),
      script.tries.length ? make("ul", { className: "script-tries" }, ...script.tries.map(item => make("li", {}, make("button", { type: "button", className: "quiet", aria: { pressed: String(item.id === shown) }, onclick: () => { shown = shown === item.id ? null : item.id; draw(); drawInfo(); } },
        make("span", { textContent: new Date(item.created).toLocaleString(lang === "es" ? "es-ES" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) }),
        make("small", { textContent: `${Math.round(100 * item.said / Math.max(1, total(item)))} %` }), make("small", { textContent: clock(item.seconds) })))))
        : make("p", { className: "muted", textContent: t("Todavía no lo has ensayado.", "You have not rehearsed it yet.") }),
      ...(went ? attemptInfo(went, facts, part) : []),
      part(t("Llevar a otro sitio", "Take elsewhere")),
      make("div", { className: "script-actions" }, window.hoardGestures?.palette ? button(t("Convertir en", "Turn into"), () => window.hoardGestures.palette({ things: [{ uri: script.uri, title: script.title, type: "text" }] })) : null,
        ...["md", "txt"].map(format => make("a", { href: `${url}/${script.id}/file?format=${format}`, download: "", textContent: { md: "Markdown", txt: "TXT" }[format] }))),
      make("div", { className: "script-actions" }, button(t("Borrar guion", "Delete script"), remove, "quiet", { id: "script-delete" })),
    );
  }

  function attemptInfo(went, facts, part) {
    const pauses = went.pauses.length ? `${went.pauses.length}, ${t("la mayor de", "the longest")} ${(Math.max(...went.pauses.map(item => item.ms)) / 1000).toLocaleString(lang, { maximumFractionDigits: 1 })} s` : "";
    return [part(t("Cómo fue", "How it went")),
      facts([[t("Duró", "It lasted"), clock(went.seconds) + (went.target_s ? t(" de ", " of ") + clock(went.target_s) : "")], [t("Ritmo", "Pace"), went.wpm ? `${went.wpm} ${t("por minuto", "a minute")}` : ""],
        [t("Dichas igual", "Said as written"), String(went.said)], [t("Con otras palabras", "In other words"), went.changed ? String(went.changed) : ""], [t("Saltadas", "Skipped"), went.skipped ? String(went.skipped) : ""],
        [t("Repetidas", "Repeated"), went.repeated ? String(went.repeated) : ""], [t("Sin llegar", "Not reached"), went.unread ? String(went.unread) : ""], [t("Pausas", "Pauses"), pauses],
        [t("Muletillas", "Fillers"), Object.entries(went.fillers).map(([word, count]) => `${word} ${count}`).join(", ")]]),
      went.sections.some(item => item.ms) ? make("table", { className: "table script-sections" },
        make("thead", {}, make("tr", {}, ...[t("Apartado", "Section"), t("Duró", "Lasted"), t("Previsto", "Expected")].map(text => make("th", { textContent: text })))),
        make("tbody", {}, ...went.sections.map(item => make("tr", {}, make("td", { textContent: item.title }), make("td", { textContent: item.ms ? clock(item.ms / 1000) : "—" }), make("td", { textContent: clock(item.expected_ms / 1000) }))))) : null,
      ...((went.added ?? []).length ? [make("p", { className: "muted", textContent: t("Lo que añadiste", "What you added") }), ...went.added.map(item => make("p", { className: "script-added" }, make("time", { textContent: clock(item.at_ms / 1000) + " " }), item.text))] : []),
      make("div", { className: "script-actions" }, button(t("Borrar este ensayo", "Delete this rehearsal"), () => change(() => api(`${url}/${script.id}/rehearsals/${went.id}`, "DELETE")))),
    ];
  }

  async function remove() {
    const gone = script;
    try { await api(`${url}/${gone.id}`, "DELETE"); } catch (error) { return fail(error); }
    script = null;
    await toList();
    note.dataset.error = false;
    note.replaceChildren(t("Guion borrado", "Script deleted") + ". ", button(t("Recuperar", "Restore"), () => api(`${url}/${gone.id}/restore`, "POST").then(() => { say(""); location.hash = `#scripts/${gone.id}`; }, fail)));
  }

  function rehearse(from) {
    if (!script || prompter) return;
    prompter = openPrompter({ script, lang, api, url, from: typeof from === "string" ? from : null, onEnd: data => {
      prompter = null;
      if (closed || !data) return;
      shown = data.tries[0]?.id ?? null;
      show(data);
    } });
  }

  /* ------------------------------------------------------------ pages */
  function leave() {
    script = null;
    editing = null;
    proposed.close();
    delete root.dataset.hoardThing;
    say("");
  }

  async function toList() {
    visits += 1;
    leave();
    if (location.hash !== "#scripts") history.replaceState(null, "", "#scripts");
    body.replaceChildren(search, list);
    await load();
  }

  function compose() {
    visits += 1;
    leave();
    const fresh = make("textarea", { className: "script-new", id: "script-new", rows: 14, value: draft, aria: { label: t("Guion nuevo", "New script") },
      placeholder: t("Pega o escribe lo que vas a decir. Los títulos con # son apartados y lo que va entre [corchetes] son indicaciones que no se dicen.",
        "Paste or write what you are going to say. Titles with # are sections, and what goes in [brackets] is a direction that is not said.") });
    fresh.oninput = () => { draft = fresh.value; };
    const create = button(t("Guardar", "Save"), async () => {
      if (!fresh.value.trim()) return fresh.focus();
      create.disabled = true;
      try {
        const made = await api(url, "POST", { text: fresh.value, lang });
        draft = "";
        location.hash = `#scripts/${made.id}`;
      } catch (error) { fail(error); create.disabled = false; }
    }, "primary", { id: "script-save" });
    body.replaceChildren(back(), fresh, make("div", { className: "form-foot" }, make("span"), create));
    fresh.focus();
  }

  async function open(id) {
    // A slow answer must not cover the script that was opened after it.
    const visit = visits += 1;
    try {
      const data = await api(`${url}/${id}`);
      if (!closed && visit === visits) { say(""); show(data); }
    } catch (error) { if (visit === visits) { await toList(); fail(error); } }
  }

  function route() {
    if (!location.hash.startsWith("#scripts")) return;
    const id = location.hash.match(/^#scripts\/([\w-]+)/)?.[1];
    if (id === "new") compose();
    else if (id) { if (id !== script?.id) { leave(); open(id); } }
    else toList();
  }

  // A script let go on the page as a file is read in, like one chosen with «File».
  const files = event => event.dataTransfer?.types.includes("Files") && !prompter;
  const over = event => { if (files(event)) { event.preventDefault(); root.classList.add("drop-files"); } };
  const out = event => { if (!root.contains(event.relatedTarget)) root.classList.remove("drop-files"); };
  const drop = event => { root.classList.remove("drop-files"); if (files(event)) { event.preventDefault(); upload([...event.dataTransfer.files]); } };
  root.addEventListener("dragover", over);
  root.addEventListener("dragleave", out);
  root.addEventListener("drop", drop);
  addEventListener("hashchange", route);
  route();
  return {
    rehearse, current: () => script,
    close() {
      root.removeEventListener("dragover", over);
      root.removeEventListener("dragleave", out);
      root.removeEventListener("drop", drop);
      root.classList.remove("drop-files");
      closed = true;
      prompter?.close();
      proposed.close();
      proposed.end();
      removeEventListener("hashchange", route);
      delete root.dataset.hoardThing;
      root.replaceChildren();
    },
  };
}
