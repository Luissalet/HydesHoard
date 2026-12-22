// Scripts to say in front of the camera: the list, the text by blocks with its times, how it went and what is proposed.
import { icon } from "./studio-icons.js";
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

export function mountScripts({ side, page, info, lang, api, onInfo }) {
  const t = (es, en) => lang === "es" ? es : en;
  const url = "/api/scripts";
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
  const button = (label, run, className = "h-btn", props = {}) => make("button", { type: "button", className, textContent: label, onclick: run, ...props });
  const mark = (name, label, run, props = {}) => make("button", { type: "button", className: "h-btn h-btn-0 h-btn-i", title: label, innerHTML: icon(name), onclick: run, aria: { label }, ...props });

  let closed = false, script = null, shown = null, prompter = null, editing = null;

  /* ------------------------------------------------------------ list */
  const search = make("input", { type: "search", className: "h-campo", placeholder: t("Buscar guiones", "Search scripts"), aria: { label: t("Buscar guiones", "Search scripts") } });
  const list = make("ul", { className: "rows" });
  const picker = make("input", { type: "file", hidden: true, multiple: true, accept: ".txt,.md,.markdown,.html,.htm,.pdf,.docx,.odt,.rtf,.epub,.pptx" });
  side.replaceChildren(
    make("div", { className: "side-add" }, button(t("Guion nuevo", "New script"), () => { location.hash = "#scripts/new"; }, "h-btn"), button(t("Fichero", "File"), () => picker.click())), picker, search, list);
  picker.onchange = () => { upload([...picker.files]); picker.value = ""; };
  let typed;
  search.oninput = () => { clearTimeout(typed); typed = setTimeout(load, 180); };

  async function load() {
    const { items } = await api(`${url}?limit=200&query=${encodeURIComponent(search.value.trim())}`).catch(() => ({ items: [] }));
    if (closed) return items;
    list.replaceChildren(...items.map(item => {
      const row = make("a", { className: "h-fila", href: `#scripts/${item.id}`, title: item.title, data: { hoardThing: item.uri, hoardTitle: item.title, hoardType: "text" } },
        make("span", { className: "h-crece", textContent: item.title }), make("small", { textContent: clock(item.seconds) }));
      if (item.id === script?.id) row.setAttribute("aria-current", "true");
      return make("li", {}, row);
    }));
    if (!items.length) list.append(make("li", { className: "side-note", textContent: search.value ? t("Ningún guion coincide.", "No script matches.") : t("Aquí se guardan tus guiones.", "Your scripts are kept here.") }));
    return items;
  }

  async function upload(files) {
    for (const file of files) {
      say(t("Leyendo ", "Reading ") + file.name);
      try {
        const response = await fetch(`${url}/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "X-Hoard-Request": "1" }, body: file });
        const made = await response.json();
        if (!response.ok) throw new Error(made.code);
        say("");
        location.hash = `#scripts/${made.id}`;
      } catch (error) { fail(error); }
    }
    load();
  }

  /* ------------------------------------------------------------ text */
  const title = make("input", { className: "title-field", maxLength: 200, aria: { label: t("Título", "Title") } });
  const note = make("p", { className: "notice", role: "status" });
  const undo = mark("back", t("Deshacer", "Undo"), () => change(() => api(`${url}/${script.id}/undo?revision=${script.revision}`, "POST")));
  const play = button(t("Ensayar", "Rehearse"), rehearse, "h-btn h-btn-1", { id: "script-rehearse" });
  const strip = make("div", { className: "h-aviso proposal-strip", hidden: true, role: "group" });
  const doc = make("div", { className: "script-doc", data: { look: "content" } });
  const scroll = make("div", { className: "h-rueda" }, doc);
  const bar = make("div", { className: "h-herr" }, title, note, undo, play);
  const fresh = make("textarea", { className: "script-new", id: "script-new", placeholder: t("Pega o escribe lo que vas a decir. Los títulos con # son apartados y lo que va entre [corchetes] son indicaciones que no se dicen.",
    "Paste or write what you are going to say. Titles with # are sections, and what goes in [brackets] is a direction that is not said.") });
  const create = button(t("Guardar", "Save"), async () => {
    if (!fresh.value.trim()) return fresh.focus();
    try {
      const made = await api(url, "POST", { text: fresh.value, lang });
      fresh.value = "";
      location.hash = `#scripts/${made.id}`;
    } catch (error) { fail(error); }
  }, "h-btn h-btn-1");
  page.replaceChildren(bar, strip, scroll);
  title.onchange = () => change(() => api(`${url}/${script.id}`, "PATCH", { title: title.value }));
  title.onkeydown = event => { if (event.key === "Enter") title.blur(); };
  const proposed = followProposals({ strip, lang, repaint: () => { if (script) draw(); }, reload: () => script && open(script.id) });

  async function change(run, again = true) {
    try {
      const data = await run();
      if (closed || !data?.blocks) return data;
      say("");
      show(data);
      if (again) load();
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
    page.dataset.hoardThing = data.uri;
    if (document.activeElement !== title) title.value = data.title;
    undo.disabled = !data.can_undo;
    bar.replaceChildren(title, note, undo, play);
    if (scroll.firstElementChild !== doc) scroll.replaceChildren(doc);
    for (const row of list.querySelectorAll("a")) row.getAttribute("href") === `#scripts/${data.id}` ? row.setAttribute("aria-current", "true") : row.removeAttribute("aria-current");
    proposed.open(data.uri);
    draw();
    drawInfo();
    if (another) scroll.scrollTop = 0;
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
        make("span", { className: "went-said" }, row.heard ? make("q", { textContent: row.heard }) : t("No la dijiste", "You did not say it"),
          row.heard ? button(t("Usar lo que dije", "Use what I said"), swap(row.heard[0].toUpperCase() + row.heard.slice(1) + (text.match(/[.!?…]+$/)?.[0] ?? "")), "h-btn h-btn-s") : null,
          button(t("Quitar", "Take out"), swap(""), "h-btn h-btn-0 h-btn-s")));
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
      const row = make("div", { className: `block ${block.kind}${leaving.length ? " leaving" : ""}`, data: { block: block.id } }, make("time", { textContent: clock(block.at_ms / 1000) }), make("div", {}, text, ...leaving, ...proposed.at(`blocks/${block.id}/kind`)),
        make("button", { type: "button", className: "h-btn h-btn-0 h-btn-i more", title: t("Más", "More"), innerHTML: icon("dots"), aria: { label: t("Más acciones", "More actions") }, onclick: event => blockMenu(event.currentTarget, block) }));
      text.onclick = event => { if (!instead && !event.target.closest("button") && !getSelection().toString()) edit(row, block); };
      text.onkeydown = event => { if (event.key === "Enter" && event.target === text && !instead) { event.preventDefault(); edit(row, block); } };
      return [row, ...extra(block.id)];
    }));
  }

  function edit(row, block, isNew = false) {
    const area = make("textarea", { className: "said", value: block.text, aria: { label: t("Texto", "Text") } });
    const fit = () => { area.style.height = "auto"; area.style.height = `${area.scrollHeight}px`; };
    editing = block.id;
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

  function blockMenu(anchor, block) {
    const put = body => change(() => api(`${url}/${script.id}/blocks/${block.id}`, "PUT", body));
    const kinds = { say: t("Convertir en texto para decir", "Turn into text to say"), heading: t("Convertir en apartado", "Turn into a section"), cue: t("Convertir en indicación", "Turn into a direction") };
    menu(anchor, [
      [t("Añadir debajo", "Add below"), () => {
        const row = make("div", { className: "block say" }, make("time"), make("div"));
        anchor.closest(".block").after(row);
        edit(row, { text: "", kind: "say", after: block.id }, true);
      }],
      ...Object.entries(kinds).filter(([kind]) => kind !== block.kind).map(([kind, label]) => [label, () => put({ kind })]),
      [t("Ensayar desde aquí", "Rehearse from here"), () => rehearse(block.id), block.kind !== "say"],
      [t("Quitar", "Take out"), () => put({ text: "" })],
    ]);
  }

  /* ------------------------------------------------------------ times */
  function drawInfo() {
    const went = attempt();
    const target = make("input", { type: "number", className: "h-campo", min: 0, max: 360, step: 0.5, value: script.target_s ? script.target_s / 60 : "", placeholder: "—", id: "script-target" });
    target.onchange = () => change(() => api(`${url}/${script.id}`, "PATCH", { target_s: Math.round(Number(target.value || 0) * 60) }));
    const over = script.target_s ? script.seconds - script.target_s : 0;
    const part = text => make("h2", { className: "part", textContent: text });
    const total = item => item.said + item.changed + item.skipped + item.unread;
    const facts = rows => make("dl", { className: "facts" }, ...rows.filter(([, value]) => value).flatMap(([label, value]) => [make("dt", { textContent: label }), make("dd", { textContent: value, title: value })]));
    info.replaceChildren(
      make("div", { className: "script-time" }, make("b", { textContent: clock(script.seconds) }), make("span", { textContent: over > 5 ? t(`Sobran ${clock(over)}`, `${clock(over)} too long`) : over < -5 ? t(`Faltan ${clock(-over)}`, `${clock(-over)} to fill`) : t("Duración prevista", "Expected length") })),
      make("label", { className: "h-dato" }, make("span", { textContent: t("Minutos", "Minutes") }), target),
      facts([[t("Palabras", "Words"), String(script.words)], [t("Ritmo", "Pace"), `${script.wpm} ${t("por minuto", "a minute")}`], [t("Viene de", "Comes from"), script.source?.title ?? script.source?.uri]]),
      part(t("Ensayos", "Rehearsals")),
      ...(script.tries.length ? [make("ul", { className: "rows" }, ...script.tries.map(item => make("li", {}, make("button", { type: "button", className: "h-fila", aria: { pressed: String(item.id === shown) }, onclick: () => { shown = shown === item.id ? null : item.id; draw(); drawInfo(); } },
        make("span", { className: "h-crece", textContent: new Date(item.created).toLocaleString(lang === "es" ? "es-ES" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) }),
        make("small", { textContent: `${Math.round(100 * item.said / Math.max(1, total(item)))} %` }), make("small", { textContent: clock(item.seconds) })))))]
        : [make("p", { className: "side-note", textContent: t("Todavía no lo has ensayado.", "You have not rehearsed it yet.") })]),
      ...(went ? attemptInfo(went, facts, part) : []),
      part(t("Llevar a otro sitio", "Take elsewhere")),
      make("div", { className: "side-buttons" }, button(t("Convertir en", "Turn into"), () => window.hoardGestures?.palette?.({ things: [{ uri: script.uri, title: script.title, type: "text" }] }), "h-btn h-btn-s"),
        ...["md", "txt"].map(format => make("a", { className: "h-btn h-btn-s", href: `${url}/${script.id}/file?format=${format}`, download: "", textContent: { md: "Markdown", txt: "TXT" }[format] }))),
      make("div", { className: "side-buttons" }, button(t("Borrar guion", "Delete script"), remove, "h-btn h-btn-0 h-btn-x h-btn-s")),
    );
    onInfo?.();
  }

  function attemptInfo(went, facts, part) {
    const pauses = went.pauses.length ? `${went.pauses.length}, ${t("la mayor de", "the longest")} ${(Math.max(...went.pauses.map(item => item.ms)) / 1000).toLocaleString(lang, { maximumFractionDigits: 1 })} s` : "";
    const longest = Math.max(1, ...went.sections.flatMap(item => [item.ms ?? 0, item.expected_ms]));
    return [part(t("Cómo fue", "How it went")),
      facts([[t("Duró", "It lasted"), clock(went.seconds) + (went.target_s ? t(" de ", " of ") + clock(went.target_s) : "")], [t("Ritmo", "Pace"), went.wpm ? `${went.wpm} ${t("por minuto", "a minute")}` : ""],
        [t("Dichas igual", "Said as written"), String(went.said)], [t("Con otras palabras", "In other words"), went.changed ? String(went.changed) : ""], [t("Saltadas", "Skipped"), went.skipped ? String(went.skipped) : ""],
        [t("Repetidas", "Repeated"), went.repeated ? String(went.repeated) : ""], [t("Sin llegar", "Not reached"), went.unread ? String(went.unread) : ""], [t("Pausas", "Pauses"), pauses],
        [t("Muletillas", "Fillers"), Object.entries(went.fillers).map(([word, count]) => `${word} ${count}`).join(", ")]]),
      ...(went.sections.some(item => item.ms) ? [make("ul", { className: "sections" }, ...went.sections.map(item => {
        const bars = make("span", { className: "section-bars" }, make("i"), make("i"));
        bars.children[0].style.width = `${100 * (item.ms ?? 0) / longest}%`;
        bars.children[1].style.width = `${100 * item.expected_ms / longest}%`;
        return make("li", { title: t(`Previsto ${clock(item.expected_ms / 1000)}`, `Expected ${clock(item.expected_ms / 1000)}`) }, make("span", { textContent: item.title }), make("small", { textContent: item.ms ? clock(item.ms / 1000) : "—" }), bars);
      })), make("p", { className: "side-note legend" }, make("i"), t("lo que duró", "how long it was"), make("i"), t("lo previsto", "expected"))] : []),
      ...((went.added ?? []).length ? [make("p", { className: "side-note", textContent: t("Lo que añadiste", "What you added") }), ...went.added.map(item => make("p", { className: "added" }, make("time", { textContent: clock(item.at_ms / 1000) }), item.text))] : []),
      make("div", { className: "side-buttons" }, button(t("Borrar este ensayo", "Delete this rehearsal"), () => change(() => api(`${url}/${script.id}/rehearsals/${went.id}`, "DELETE")), "h-btn h-btn-0 h-btn-s"))];
  }

  async function remove() {
    const gone = script;
    try { await api(`${url}/${gone.id}`, "DELETE"); } catch (error) { return fail(error); }
    script = null;
    const back = () => api(`${url}/${gone.id}/restore`, "POST").then(() => { location.hash = `#scripts/${gone.id}`; load(); }, fail);
    window.hoardGestures?.toast?.(t("Guion borrado", "Script deleted"), { actions: [{ title: t("Deshacer", "Undo"), run: back }] });
    location.hash = "#scripts";
    return null;
  }

  function rehearse(from) {
    if (!script || prompter) return;
    prompter = openPrompter({ script, lang, api, url, from: typeof from === "string" ? from : null, onEnd: data => {
      prompter = null;
      if (closed || !data) return;
      shown = data.tries[0]?.id ?? null;
      show(data);
      load();
    } });
  }

  /* ------------------------------------------------------------ pages */
  let visits = 0;
  async function open(id) {
    // A slow answer must not cover the script that was opened after it.
    const visit = visits += 1;
    if (id === "new") {
      script = null;
      proposed.close();
      delete page.dataset.hoardThing;
      bar.replaceChildren(make("h1", { className: "h-crece", textContent: t("Guion nuevo", "New script") }), note, create);
      scroll.replaceChildren(fresh);
      info.replaceChildren();
      onInfo?.();
      list.querySelector("[aria-current]")?.removeAttribute("aria-current");
      return fresh.focus();
    }
    try {
      const data = await api(`${url}/${id}`);
      if (!closed && visit === visits) show(data);
    } catch (error) { if (visit === visits) fail(error); }
  }

  async function route() {
    const id = location.hash.match(/^#scripts\/([\w-]+)/)?.[1];
    if (id) { if (id !== script?.id) await open(id); return; }
    if (!location.hash.startsWith("#scripts")) return;
    const items = await load();
    if (closed || !location.hash.startsWith("#scripts") || /^#scripts\//.test(location.hash)) return;
    history.replaceState(null, "", `#scripts/${items[0]?.id ?? "new"}`);
    open(items[0]?.id ?? "new");
  }

  function menu(anchor, entries) {
    document.querySelector(".script-menu")?.remove();
    const box = make("div", { className: "h-menu h-suelto script-menu", role: "menu" }, ...entries.filter(([, , off]) => !off).map(([label, run]) => make("button", { type: "button", className: "h-fila", role: "menuitem", textContent: label, onclick: () => { end(); run(); } })));
    const outside = event => { if (!box.contains(event.target)) end(false); };
    const end = (focus = true) => { box.remove(); removeEventListener("pointerdown", outside, true); if (focus) anchor.focus?.({ preventScroll: true }); };
    box.onkeydown = event => {
      const items = [...box.children], at = items.indexOf(document.activeElement);
      if (event.key === "Escape") end();
      else if (event.key === "ArrowDown") items[(at + 1) % items.length].focus();
      else if (event.key === "ArrowUp") items.at(at - 1).focus();
      else return;
      event.preventDefault();
      event.stopPropagation();
    };
    document.body.append(box);
    const at = anchor.getBoundingClientRect(), size = box.getBoundingClientRect();
    box.style.left = `${Math.max(8, Math.min(at.right - size.width, innerWidth - size.width - 8))}px`;
    box.style.top = `${at.bottom + size.height + 8 > innerHeight ? Math.max(8, at.top - size.height - 4) : at.bottom + 4}px`;
    addEventListener("pointerdown", outside, true);
    box.firstElementChild?.focus({ preventScroll: true });
  }

  const over = event => { if (event.dataTransfer?.types.includes("Files")) event.preventDefault(); };
  const drop = event => { const files = [...event.dataTransfer?.files ?? []]; if (files.length) { event.preventDefault(); upload(files); } };
  page.addEventListener("dragover", over);
  page.addEventListener("drop", drop);
  addEventListener("hashchange", route);
  load();
  route();
  return {
    rehearse, undo: () => undo.click(), current: () => script,
    close() {
      closed = true;
      prompter?.close();
      proposed.close();
      removeEventListener("hashchange", route);
      page.removeEventListener("dragover", over);
      page.removeEventListener("drop", drop);
      delete page.dataset.hoardThing;
      for (const box of [side, page, info]) box.replaceChildren();
    },
  };
}
