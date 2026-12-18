// Refresh counters independently. A background change must never reset an unfinished transcript.
export function learningPanel($, t, api, selected, renderLibrary, inform, message) {
  const panel = $("training");
  const url = "/api/studio/learning";
  const labels = {asr: t("Dictado","Dictation"), voice: t("Perfil de voz","Voice profile"),
    motion: t("Gestos al hablar","Speaking gestures")};
  const states = {
    collecting:t("Reuniendo tomas","Collecting takes"), paused:t("En pausa","Paused"),
    waiting:t("En espera de una Aorus libre","Waiting for a free Aorus"),
    training:t("Ajustando","Training"), disk:t("Se necesitan 10 GB de espacio libre","10 GB of free storage required"),
    error:t("Ajuste interrumpido. Se reintentará en 30 minutos.","Training interrupted. Retrying in 30 minutes.")
  };
  panel.innerHTML = `
    <div class="st-field-head"><h3>${t("Aprendizaje de tu avatar","Avatar training")}</h3>
      <button id="st-pauseTraining" type="button"></button></div>
    <p id="st-trainState" role="status"></p>
    <p id="st-waitHint" class="muted" hidden>${t("Si el avatar está encendido, puedes apagarlo en Conversación para liberar su Aorus. Mantén Hyde abierto.","If the avatar is running, you can turn it off in Conversation to free its Aorus. Keep Hyde running.")}</p>
    <div class="st-meters">${Object.entries(labels).map(([key,title])=>`
      <div>
        <div class="st-field-head"><label for="st-meter-${key}">${title}</label><span id="st-time-${key}"></span></div>
        <progress id="st-meter-${key}" value="0" max="1"></progress>
        <small id="st-count-${key}"></small>
        <p id="st-eval-${key}"></p>
      </div>`).join("")}</div>
    <p class="muted">${t("Al guardar una corrección, el audio y el texto literal cuentan para el siguiente ajuste local. Para la voz también hace falta una toma clara de al menos 3 s. Puedes excluir cada toma.",
      "Saving a correction adds audio and verbatim text to the next local update. The voice profile also requires a clear take of at least 3 seconds. You can exclude individual takes.")}</p>
    <p class="muted" id="st-motionHelp">${t("Para los gestos cuenta el vídeo con voz desde que lo guardas. Habla con naturalidad y mantén la cara a la vista. Los gestos en silencio aportan expresiones y se cuentan aparte.",
      "Video with speech counts as soon as you save it. Speak naturally and keep your face visible. Silent gestures contribute expressions and are counted separately.")}</p>
    <details><summary>${t("Cómo se comprueban las mejoras","How improvements are checked")}</summary>
      <p id="st-motionMetric">${t("Hyde compara el movimiento previsto con el observado en vídeos reservados. Aplica el ajuste al hablar si reduce el error de postura y expresión al menos un 1 % frente a la posición neutra y al ajuste anterior. Ditto mantiene la sincronización de labios.",
        "Hyde checks predicted motion against held-out videos. It applies the new model when pose and expression error drops by at least 1% against neutral and the previous fit. Ditto handles lip sync.")}</p>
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
    $("waitHint").hidden = data.state !== "waiting";
    $("motionHelp").hidden = $("motionMetric").hidden = !data.motion;
    $("rollback").hidden = !data.asr.active && !data.voice.active && !data.motion?.active;
    $("trainState").textContent = states[data.state] + (data.running ? " · " + labels[data.running] : "");
    for (const key of Object.keys(labels)) {
      const row = data[key], meter = $("meter-"+key);
      meter.parentElement.hidden = !row;
      if (!row) continue;
      const check = row.last;
      meter.max = row.goal;
      meter.value = row.seconds;
      $("time-"+key).textContent = duration(row.seconds) + " / " + Math.ceil(row.goal/60) + " min";
      const count = key === "motion" ? row.count + t(" con voz · "," with speech · ") + row.gestures +
        t(" gestos"," gestures") + (row.rejected ? " · " + row.rejected + t(" descartados"," rejected") : "") :
        row.count + t(" tomas"," takes");
      $("count-"+key).textContent = count +
        (row.active ? t(" · Personalizado"," · Personalized") : t(" · Modelo base"," · Base model")) +
        (!row.diverse && row.seconds >= row.goal ? t(" · Graba frases distintas"," · Record more distinct phrases") : "");
      const metric = x => key === "asr" ? (x*100).toFixed(1)+"%" : x.toFixed(4);
      const measure = key === "motion" ? t("Error de movimiento","Motion error") :
        key === "asr" ? t("Error de palabras","Word error") : t("Distancia vocal","Voice distance");
      $("eval-"+key).textContent = check ? measure +
        " · " + metric(check.before) + " → " + metric(check.after) + " · " + check.tested +
        t(" pruebas"," tests") + (check.improved ? t(" · Aplicado"," · Applied") : t(" · Sin cambio"," · Unchanged")) : "";
    }
    if (!data.paused && (data.asr.ready || data.voice.ready || data.motion?.ready || data.running)) {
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
    $("videoOpt").hidden = !current?.motion || row.seconds < 1.5;
    $("includeVideo").checked = !!row.motion_source && !row.motion_excluded;
    $("videoNote").hidden = !current?.motion || (row.seconds >= 1.5 && !row.motion_rejected);
    $("videoNote").textContent = row.motion_rejected ?
      t("Descartado en la evaluación. Graba con una sola cara visible, buena luz y movimiento natural.","Rejected at evaluation. Record one visible face with good light and natural movement.") :
      t("Para aprender gestos se necesitan al menos 1,5 s.","Gesture training requires at least 1.5 s.");
    const eligible = current?.configured && row.training;
    $("participation").hidden = !eligible;
    $("include").checked = !!eligible && !row.excluded;
    $("eligibility").hidden = !current?.configured || !!eligible;
    $("eligibility").textContent = row.training === null ?
      t("Toma fuera del ajuste. Revisa la duración, el volumen y el texto.","Excluded from training. Check length, volume and text.") :
      t("Guarda el texto literal para usar esta toma.","Save the verbatim transcript to include this take.");
  }
  async function change(method, body, path="") {
    if (writing) return;
    writing = true;
    $("pauseTraining").disabled = $("rollback").disabled = $("include").disabled = $("includeVideo").disabled = true;
    try {
      const data = await api(url+path, method, body);
      if (!closed) {
        if (path) renderLibrary(data,selected()?.id);
        else render(data);
      }
    } catch (err) {
      if (!closed) {
        if (selected()) showTake(selected());
        inform(message(err),true);
      }
    } finally {
      writing=false;
      if (!closed) $("pauseTraining").disabled = $("rollback").disabled = $("include").disabled = $("includeVideo").disabled = false;
    }
  }
  $("pauseTraining").onclick = () => change("PUT",{enabled:current.paused});
  $("include").onchange = () => change("PUT",{id:selected().id,enabled:$("include").checked},"/include");
  $("includeVideo").onchange = () => change("PUT",{id:selected().id,enabled:$("includeVideo").checked},"/motion");
  $("rollback").onclick = () => {
    if (confirm(t("¿Retirar todos los ajustes personales y pausar el aprendizaje?","Retire all personalizations and pause training?"))) change("DELETE");
  };
  return {render,showTake,close(){ closed=true; clearTimeout(timer); }};
}
