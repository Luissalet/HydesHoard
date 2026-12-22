// What an agent proposes for the open script, shown in its place until the person keeps or discards each change.
const waits = change => change.status === "pending" || change.status === "stale";
const pending = change => change.status === "pending";
let shelf = null;

export function followProposals({ strip, lang, repaint, reload }) {
  const t = (es, en) => lang === "es" ? es : en;
  let store = null, off = null, wanted = null;

  function make(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = text;
    return item;
  }
  function button(label, run, className = "h-btn h-btn-s") {
    const item = make("button", className, label);
    item.type = "button";
    item.disabled = store.busy;
    item.onclick = event => { event.stopPropagation(); run(); };
    return item;
  }
  function controls(change) {
    const box = make("span", "proposed-acts");
    if (pending(change)) box.append(button(t("Conservar", "Keep"), () => store.decide({ keep: [change.id] })));
    box.append(button(t("Descartar", "Discard"), () => store.decide({ discard: [change.id] }), "h-btn h-btn-0 h-btn-s"));
    if (change.reason) box.title = change.reason;
    return box;
  }
  function swap(change, show = value => value) {
    const item = make("span", "proposed-swap");
    item.dataset.change = change.id;
    if (change.before) item.append(make("del", "", show(change.before)));
    if (change.after) item.append(make("ins", "", show(change.after)));
    item.append(controls(change));
    return item;
  }
  const at = path => store?.changes.filter(change => waits(change) && change.path === path) ?? [];

  function paint() {
    const open = store?.proposals.find(item => item.changes?.length && (item.status === "ready" || item.status === "open" || item.fresh));
    strip.hidden = !open;
    if (!open) return;
    const { pending: left, total, kept, discarded } = open.counts;
    const ids = open.changes.filter(pending).map(change => change.id);
    const who = make("p", "proposal-who");
    who.append(make("strong", "", t(`Propuesta de ${open.agent || "un agente"}`, `Proposed by ${open.agent || "an agent"}`)), " ", open.summary || open.request || "");
    const step = by => () => { const change = store.step(by); document.querySelector(`[data-change="${CSS.escape(change?.id ?? "")}"], [data-block="${CSS.escape(change?.path.split("/")[1] ?? "")}"]`)?.scrollIntoView({ block: "center" }); };
    const arrow = (sign, label, by) => { const item = button(sign, step(by), "h-btn h-btn-0 h-btn-s"); item.title = label; item.setAttribute("aria-label", label); return item; };
    strip.replaceChildren(who, make("span", "proposal-count", left ? t(`Quedan ${left} de ${total}`, `${left} of ${total} left`) : t("Todo decidido", "All decided")),
      ...(left ? [arrow("↑", t("Cambio anterior", "Previous change"), -1), arrow("↓", t("Cambio siguiente", "Next change"), 1), button(t("Conservar todo", "Keep all"), () => store.decide({ keep: ids })), button(t("Descartar todo", "Discard all"), () => store.decide({ discard: ids }), "h-btn h-btn-0 h-btn-s")] : []),
      ...(kept + discarded ? [button(t("Deshacer", "Undo"), () => store.act([[`/${open.id}/undo`, {}, open.id]]), "h-btn h-btn-0 h-btn-s")] : []),
      ...(store.error ? [make("p", "proposal-error", store.error === "offline" ? t("Hyde no responde.", "Hyde does not answer.") : store.error)] : []));
  }
  const applied = ({ detail }) => { if (detail.uri === wanted) reload(); };
  document.addEventListener("hoard-proposal-applied", applied);

  return {
    async open(uri) {
      if (uri === wanted) return;
      off?.();
      off = store = null;
      strip.hidden = true;
      wanted = uri;
      shelf ??= import("/api/family/proposals.js").then(module => module.default, () => null);
      const found = await shelf;
      if (!found || wanted !== uri || store) return;
      store = found.store(uri);
      let seen = "";
      off = store.subscribe(() => {
        paint();
        // The text is only drawn again when a change arrives or is decided: somebody may be clicking on it.
        const key = JSON.stringify([store.busy, store.changes.map(change => [change.id, change.status])]);
        if (key !== seen) { seen = key; repaint(); }
      });
      paint();
    },
    at: (path, show) => at(path).map(change => swap(change, show)),
    text(path, text) {
      if (!at(path).some(pending)) return null;
      const item = document.createElement("hoard-proposal-text");
      for (const [name, value] of Object.entries({ uri: store.uri, path, text })) item.setAttribute(name, value);
      return item;
    },
    leaving: block => at(`blocks/${block}`).filter(change => change.op === "delete").map(change => swap({ ...change, before: null, after: null })),
    added: () => (store?.changes ?? []).filter(change => change.op === "insert" && pending(change) && /^blocks\/[^/]+$/.test(change.path))
      .map(change => ({ after: change.position?.after ?? null, item: change.after, controls: controls(change), id: change.id })),
    close() {
      off?.();
      off = store = wanted = null;
      strip.hidden = true;
    },
    end() { document.removeEventListener("hoard-proposal-applied", applied); },
  };
}
