// Refresh counters independently. A background change must never reset an unfinished transcript.
export function learningPanel($, t, api, selected, renderLibrary, inform, message) {
  const panel = $("training");
  const url = "/api/studio/learning";
  const labels = {asr: t("Dictado","Dictation"), voice: t("Perfil de voz","Voice profile")};
  const states = {
    collecting:t("Reuniendo tomas","Collecting takes"), paused:t("En pausa","Paused"),
    waiting:t("En espera de una Aorus libre","Waiting for a free Aorus"),
    training:t("Ajustando","Training"), disk:t("Se necesitan 10 GB de espacio libre","10 GB of free storage required"),
    error:t("Ajuste interrumpido. Se reintentará en 30 minutos.","Training interrupted. Retrying in 30 minutes.")
  };
  panel.innerHTML = `
    <div class="st-field-head"><h3>${t("Aprendizaje de Boltagon","Boltagon training")}</h3>
      <button id="st-pauseTraining" type="button"></button></div>
    <p id="st-trainState" role="status"></p>
    <div class="st-meters">${Object.entries(labels).map(([key,title])=>`
      <div>
        <div class="st-field-head"><label for="st-meter-${key}">${title}</label><span id="st-time-${key}"></span></div>
        <progress id="st-meter-${key}" value="0" max="1"></progress>
        <small id="st-count-${key}"></small>
        <p id="st-eval-${key}"></p>
      </div>`).join("")}</div>
    <p class="muted">${t("Al guardar una corrección, el audio y el texto literal cuentan para el siguiente ajuste local. Para la voz también hace falta una toma clara de al menos 3 s. Puedes excluir cada toma.",
      "Saving a correction adds audio and verbatim text to the next local update. The voice profile also requires a clear take of at least 3 seconds. You can exclude individual takes.")}</p>
    <details><summary>${t("Cómo se comprueban las mejoras","How improvements are checked")}</summary>
      <p>${t("El ajuste espera a que una Aorus lleve 90 s libre. Reserva frases para evaluar el resultado. Solo se activa si bajan los errores de palabras o la distancia entre perfiles de voz, según el caso. Escucha el resultado para valorar el parecido.",
        "Training waits for an Aorus to stay free for 90 s. It holds out phrases and only activates a model if word errors or voice embedding distance decrease. Listen to judge the result.")}</p>
      <p>${t("Excluir, borrar o volver a corregir una muestra utilizada retira el ajuste correspondiente. Volver a los modelos base pausa la cola y conserva tus tomas.",
        "Excluding, deleting or editing a sample in use retires its model. Returning to the base models pauses training and keeps your takes.")}</p>
      <button type="button" id="st-rollback">${t("Volver a los modelos base","Restore base models")}</button>
    </details>`;
  let current, closed = false, writing = false, timer, generation = 0;
  const duration = s => Math.floor(s/60) + " min " + String(Math.floor(s%60)).padStart(2,"0") + " s";
  function render(data) {
    if (closed) return;
    generation++;
    clearTimeout(timer);
    current = data;
    panel.hidden = !data?.configured;
    if (panel.hidden) return;
    $("pauseTraining").textContent = data.paused ? t("Reanudar","Resume") : t("Pausar","Pause");
    $("rollback").hidden = !data.asr.active && !data.voice.active;
    $("trainState").textContent = states[data.state] + (data.running ? " · " + labels[data.running] : "");
    for (const key of Object.keys(labels)) {
      const row = data[key], check = row.last, meter = $("meter-"+key);
      meter.max = row.goal;
      meter.value = row.seconds;
      $("time-"+key).textContent = duration(row.seconds) + " / " + Math.ceil(row.goal/60) + " min";
      $("count-"+key).textContent = row.count + t(" tomas"," takes") +
        (row.active ? t(" · Personalizado"," · Personalized") : t(" · Modelo base"," · Base model")) +
        (!row.diverse && row.seconds >= row.goal ? t(" · Graba frases distintas"," · Record more distinct phrases") : "");
      const metric = x => key === "asr" ? (x*100).toFixed(1)+"%" : x.toFixed(4);
      $("eval-"+key).textContent = check ? (key === "asr" ? t("Error de palabras","Word error") : t("Distancia vocal","Voice distance")) +
        " · " + metric(check.before) + " → " + metric(check.after) + " · " + check.tested +
        t(" pruebas"," tests") + (check.improved ? t(" · Aplicado"," · Applied") : t(" · Sin cambio"," · Unchanged")) : "";
    }
    if (!data.paused && (data.asr.ready || data.voice.ready || data.running)) {
      timer = setTimeout(poll, 12000);
    }
  }
  async function poll() {
    const token = generation;
    try {
      if (!document.hidden && !writing) {
        const data = await api(url);
        if (token === generation && !writing) return render(data);
      }
    } catch { /* Retry without interrupting an ongoing recording. */ }
    if (!closed && token === generation) timer = setTimeout(poll, 12000);
  }
  function showTake(row) {
    const eligible = current?.configured && row.training;
    $("participation").hidden = !eligible;
    $("include").checked = !!eligible && !row.excluded;
    $("eligibility").hidden = !current?.configured || !!eligible;
    $("eligibility").textContent = row.training === null ?
      t("Toma fuera del ajuste. Revisa la duración, el volumen y el texto.","Excluded from training. Check length, volume and text.") :
      t("Guarda el texto literal para usar esta toma.","Save the verbatim transcript to include this take.");
  }
  async function change(method, body, include=false) {
    if (writing) return;
    writing = true;
    $("pauseTraining").disabled = $("rollback").disabled = $("include").disabled = true;
    try {
      const data = await api(url+(include ? "/include" : ""), method, body);
      if (!closed) {
        if (include) renderLibrary(data,selected()?.id);
        else render(data);
      }
    } catch (err) {
      if (!closed) {
        if (selected()) showTake(selected());
        inform(message(err),true);
      }
    } finally {
      writing=false;
      if (!closed) $("pauseTraining").disabled = $("rollback").disabled = $("include").disabled = false;
    }
  }
  $("pauseTraining").onclick = () => change("PUT",{enabled:current.paused});
  $("include").onchange = () => change("PUT",{id:selected().id,enabled:$("include").checked},true);
  $("rollback").onclick = () => {
    if (confirm(t("¿Retirar los ajustes de voz y dictado y pausar el aprendizaje?","Retire both personalizations and pause training?"))) change("DELETE");
  };
  return {render,showTake,close(){ closed=true; clearTimeout(timer); }};
}
