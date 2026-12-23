// The teleprompter: the text beside the lens, moving with the voice. Nothing is recorded, only phrases are recognised and measured.
import { clock, make } from "./scripts.js";
import { PhraseMic } from "./phrase-mic.js";

const SIZES = [30, 36, 44, 54, 66];

export function openPrompter({ script, lang, api, url, from, onEnd }) {
  const t = (es, en) => lang === "es" ? es : en;
  const kept = { size: 2, follow: true, mirror: false, camera: true, ...JSON.parse(localStorage.getItem("hyde.prompter") ?? "{}") };
  const keep = () => localStorage.setItem("hyde.prompter", JSON.stringify(kept));
  let closed = false, session = null, running = false, begun = 0, before = 0, place = null, heardAt = 0, mic = null, stream = null, frame = 0, sending = Promise.resolve();

  const lines = [], words = [];
  const text = make("div", { className: "prompter-text", tabIndex: -1 });
  for (const block of script.blocks) {
    if (block.kind !== "say") { text.append(make("p", { className: block.kind === "cue" ? "direction" : "section", textContent: block.text })); continue; }
    text.append(make("p", {}, ...block.sentences.map((sentence, index) => {
      const line = make("span", { className: "line", data: { block: block.id, index }, onclick: () => go(lines.indexOf(row)) }, ...sentence.split(/(\s+)/).filter(Boolean).map(piece => {
        if (!/[\p{L}\p{N}]/u.test(piece)) return piece;
        const word = make("span", { textContent: piece });
        // A written word can be several spoken ones: «y/o», «2-3».
        for (const _ of piece.match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)?/gu)) words.push(word);
        return word;
      }), " ");
      const row = { line, block: block.id, index, first: words.length - (sentence.match(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)?/gu) ?? []).length, last: words.length };
      lines.push(row);
      return line;
    })));
  }

  const video = make("video", { muted: true, autoplay: true, playsInline: true });
  const status = make("p", { className: "prompter-status", role: "status" });
  const time = make("b", { textContent: "0:00" }), left = make("span"), bar = make("progress", { max: 1, value: 0, ariaLabel: t("Avance", "Progress") }), level = make("progress", { className: "prompter-level", max: 1, value: 0, ariaLabel: t("Micrófono", "Microphone") });
  const start = make("button", { type: "button", className: "primary", id: "prompter-start", textContent: t("Empezar", "Start"), onclick: toggle });
  const finish = make("button", { type: "button", id: "prompter-finish", textContent: t("Terminar", "Finish"), onclick: () => end(true) });
  const key = (name, label, text, run, pressed) => {
    const item = make("button", { type: "button", className: "quiet", id: "prompter-" + name, title: label, textContent: text, aria: { label } });
    item.onclick = () => { run(); if (pressed) item.setAttribute("aria-pressed", String(pressed())); };
    if (pressed) item.setAttribute("aria-pressed", String(pressed()));
    return item;
  };
  const follow = make("div", { className: "prompter-pace", role: "group" }, ...[[true, t("Sigue mi voz", "Follow my voice")], [false, t("A ritmo fijo", "Steady pace")]].map(([value, label]) =>
    make("button", { type: "button", className: "quiet", textContent: label, aria: { pressed: String(kept.follow === value) }, onclick: event => {
      kept.follow = value;
      keep();
      for (const other of follow.children) other.setAttribute("aria-pressed", String(other === event.currentTarget));
      if (running) value ? listen() : mic?.stop();
      if (place) heardAt = now();
    } })));
  const root = make("div", { className: "prompter", role: "dialog", aria: { modal: "true", label: t("Ensayo", "Rehearsal") + ": " + script.title } },
    make("div", { className: "prompter-top" }, make("div", { className: "prompter-time" }, time, left, bar), make("div", { className: "prompter-lens" }, video), status),
    text,
    make("div", { className: "prompter-bar" }, start, finish, level, follow,
      key("smaller", t("Letra más pequeña", "Smaller text"), "A−", () => size(-1)), key("bigger", t("Letra más grande", "Bigger text"), "A+", () => size(1)),
      key("mirror", t("Reflejar el texto para un cristal", "Mirror the text for a glass"), t("Espejo", "Mirror"), () => { kept.mirror = !kept.mirror; keep(); root.classList.toggle("mirror", kept.mirror); }, () => kept.mirror),
      key("camera", t("Ver la cámara", "Show the camera"), t("Cámara", "Camera"), () => { kept.camera = !kept.camera; keep(); kept.camera ? camera() : dark(); }, () => kept.camera),
      key("leave", t("Salir sin guardar", "Leave without saving"), t("Salir sin guardar", "Leave without saving"), () => end(false))));
  const back = document.activeElement;
  document.body.append(root);
  root.classList.toggle("mirror", kept.mirror);
  size(0);

  const now = () => performance.now();
  const elapsed = () => before + (running ? now() - begun : 0);

  function size(by) {
    kept.size = Math.max(0, Math.min(SIZES.length - 1, kept.size + by));
    keep();
    text.style.setProperty("--size", `${SIZES[kept.size]}px`);
    if (place) paint(true);
  }

  async function camera() {
    try {
      const got = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 } } });
      if (closed || !kept.camera) return got.getTracks().forEach(track => track.stop());
      stream = got;
      video.srcObject = got;
      root.classList.add("seen");
    } catch { root.classList.remove("seen"); }
  }
  function dark() {
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    root.classList.remove("seen");
  }

  /** The word that is being said now: where the last phrase ended, and what the pace says since then. */
  function word() {
    if (!place) return 0;
    const since = running ? (now() - heardAt) / 60000 * script.wpm : 0;
    const line = lines[place.line];
    const ahead = kept.follow ? Math.min(since, 14, (lines[Math.min(place.line + 1, lines.length - 1)]?.last ?? words.length) - place.word) : since;
    return Math.min(words.length, place.word + Math.max(0, line ? ahead : 0));
  }

  let lit = -1, at = -1;
  function paint(jump = false) {
    const current = Math.floor(word());
    const line = Math.max(0, lines.findIndex(row => current < row.last));
    const number = current >= words.length ? lines.length - 1 : line;
    if (number !== at || jump) {
      at = number;
      lines.forEach((row, index) => { row.line.classList.toggle("now", index === number); row.line.classList.toggle("past", index < number); });
      const row = lines[number]?.line;
      if (row) text.scrollTo({ top: row.offsetTop - text.clientHeight * 0.3, behavior: jump === "still" ? "instant" : "smooth" });
      bar.value = (number + 1) / Math.max(1, lines.length);
    }
    if (current !== lit) {
      for (let index = Math.max(0, Math.min(lit, current) - 1); index <= Math.min(words.length - 1, Math.max(lit, current)); index += 1) words[index].classList.toggle("heard", index < current);
      lit = current;
    }
    const seconds = elapsed() / 1000;
    time.textContent = clock(seconds);
    if (script.target_s) {
      const rest = script.target_s - seconds;
      left.textContent = rest >= 0 ? t(`Quedan ${clock(rest)}`, `${clock(rest)} left`) : t(`Te pasas ${clock(-rest)}`, `${clock(-rest)} over`);
      left.dataset.over = rest < 0;
    }
    if (!kept.follow && running && current >= words.length) toggle();
  }
  function tick() { paint(); frame = requestAnimationFrame(tick); }

  async function go(number) {
    const row = lines[Math.max(0, Math.min(lines.length - 1, number))];
    if (!row || !session) return;
    place = { ...place, word: row.first, line: lines.indexOf(row) };
    heardAt = now();
    paint(true);
    await sending;
    api(`${url}/rehearsals/${session}/move`, "POST", { block: row.block, index: row.index }).catch(() => {});
  }

  function hear({ wav, start_ms, end_ms }) {
    const offset = before;
    sending = sending.then(async () => {
      if (closed) return;
      const response = await fetch(`${url}/rehearsals/${session}/speech?start_ms=${Math.round(offset + start_ms)}&end_ms=${Math.round(offset + end_ms)}`, { method: "POST", headers: { "Content-Type": "audio/wav", "X-Hoard-Request": "1" }, body: wav });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(answer.code);
      status.textContent = "";
      if (!answer.text || closed) return;
      place = answer.place;
      // The phrase ended a moment ago and the voice may already be further on.
      heardAt = now() - Math.max(0, Math.min(1500, elapsed() - (offset + end_ms)));
      if (place.done && running) toggle();
    }).catch(() => {
      status.textContent = t("El reconocimiento de voz no responde. El texto sigue a tu ritmo habitual.", "Speech recognition does not answer. The text follows your usual pace.");
    });
  }

  async function listen() {
    mic?.stop();
    const mine = mic = new PhraseMic({ pauseMs: 550, limitMs: 9000 });
    mine.onphrase = hear;
    mine.onlevel = value => { level.value = value; };
    try { await mine.start(); } catch {
      mic = null;
      if (closed) return;
      status.textContent = t("Sin micrófono. El texto avanza a ritmo fijo.", "No microphone. The text moves at a steady pace.");
      kept.follow = false;
      follow.children[1].click();
    }
    if (closed || !running) mine.stop();
  }

  async function toggle() {
    if (!session) return;
    if (running) {
      before = elapsed();
      running = false;
      if (place) place = { ...place, word: Math.floor(Math.min(words.length, place.word)) };
      cancelAnimationFrame(frame);
      start.textContent = t("Seguir", "Go on");
      await mic?.stop();
      mic = null;
      return;
    }
    if (!before) for (const count of [3, 2, 1]) {
      status.textContent = String(count);
      root.classList.add("counting");
      await new Promise(done => setTimeout(done, 700));
      if (closed) return;
    }
    root.classList.remove("counting");
    status.textContent = "";
    running = true;
    begun = heardAt = now();
    start.textContent = t("Pausar", "Pause");
    if (kept.follow) await listen();
    begun = heardAt = now();
    tick();
  }

  async function end(save) {
    if (closed) return;
    const seconds = elapsed() / 1000;
    if (running) { running = false; await mic?.stop(); }
    cancelAnimationFrame(frame);
    if (save && seconds > 1) status.textContent = t("Midiendo el ensayo", "Measuring the rehearsal");
    await sending;
    let result = null;
    if (session) result = await api(`${url}/rehearsals/${session}/finish`, "POST", { seconds: Math.max(0.1, seconds), keep: save && seconds > 1 }).catch(() => null);
    close();
    onEnd(save && seconds > 1 ? result : null);
  }

  function close() {
    if (closed) return;
    closed = true;
    running = false;
    mic?.stop();
    dark();
    cancelAnimationFrame(frame);
    removeEventListener("keydown", keys, true);
    root.remove();
    back?.focus?.({ preventScroll: true });
  }

  function keys(event) {
    if (event.target.closest?.("button") && [" ", "Enter"].includes(event.key)) return;
    const run = { " ": toggle, Escape: () => end(true), ArrowDown: () => go(at + 1), ArrowUp: () => go(at - 1), PageDown: () => go(at + 1), PageUp: () => go(at - 1), "+": () => size(1), "-": () => size(-1) }[event.key];
    if (!run) return;
    event.preventDefault();
    event.stopPropagation();
    run();
  }
  addEventListener("keydown", keys, true);
  start.disabled = true;
  if (kept.camera) camera();
  api(`${url}/${script.id}/rehearsals`, "POST").then(answer => {
    session = answer.id;
    place = answer.place;
    start.disabled = false;
    start.focus();
    const first = from ? lines.findIndex(row => row.block === from) : 0;
    first > 0 ? go(first) : paint("still");
  }, () => { status.textContent = t("No se ha podido empezar.", "It could not start."); });
  return { close };
}
