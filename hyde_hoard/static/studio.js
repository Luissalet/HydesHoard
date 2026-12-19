import { replayControls } from "./replay.js";
import { icon } from "./studio-icons.js";
import { finishOnPause } from "./voice.js";
import { learningPanel } from "./learning.js";
import { prosodyPanel } from "./prosody.js";

const pause = (ms) => new Promise(resolve => setTimeout(resolve, ms));
const url = "/api/studio";

export function mountStudio(root, lang, api, sync) {
  const t = (es, en) => lang === "es" ? es : en;
  const moods = { neutral: t("Natural","Natural"), joy: t("Alegría","Joy"), surprise: t("Sorpresa","Surprise"),
    concern: t("Preocupación","Concern"), anger: t("Enfado","Anger"), calm: t("Calma","Calm") };
  const modes = { call: t("Videollamada","Video call"), profile: t("Entrevista con Dorian","Dorian interview"), read: t("Lectura","Reading"),
    dialogue: t("Diálogo","Dialogue"), face: t("Gestos","Expressions"), prosody:t("Entonación","Intonation") };
  const topics = {memory:t("Recuerdo","Memory"), criterion:t("Criterio","Judgment"), voice:t("Expresión","Expression"),
    person:t("Persona","Person"), word:t("Palabra","Word"), chapter:t("Etapa","Chapter"), wish:t("Deseo","Wish")};
  const role = { call: t("Responde a la pregunta","Answer the question"), profile:t("Habla con naturalidad","Speak naturally"), read: t("Lee en voz alta","Read aloud"),
    dialogue: t("Te dicen esto. ¿Qué contestas?","Your partner says this. How do you respond?"),
    face: t("Gesto sin voz · 6 s","Silent expression · 6 s") };
  const errors = {
    studio_test_first:t("Prueba la referencia y comprueba que «Mi voz» esté activa.","Test the reference and make sure My voice is enabled."),
    studio_already_tested:t("Ya hay un perfil con otro texto. Repite la toma para crear una referencia nueva.","A profile with different text already exists. Retake to create a new reference."),
    studio_phrase:t("Usa una frase de entre 2 y 40 palabras.","Use a sentence of 2 to 40 words."),
    studio_own_voice:t("Activa «Mi voz» antes de generar la frase.","Enable My voice before generating the sentence."),
    studio_example_used:t("Hay tomas vinculadas a esta frase. Bórralas antes de retirarla.","Delete the associated takes before removing this phrase."),
    studio_duplicate_word:t("Ya hay una referencia para esta palabra. Desactívala en la otra toma.","Disable the other take for this word first."),
    studio_same_voice:t("Esta toma ya es tu voz principal.","This is already your main voice."),
    studio_practice_check:t("Confirma el dictado y comprueba que la toma coincide con la frase.","Confirm the transcript and check that it matches the sentence."),
    studio_no_reference: t("Confirma el texto literal antes de repetir la prueba.","Confirm the exact words before retesting."),
    no_speech: t("No se distinguió la voz. Puedes escribir las palabras al escuchar la toma.","Speech was not detected. Play the recording and enter the words manually."),
    studio_vocabulary: t("No se pudo actualizar el vocabulario de Boltagon. Comprueba los ajustes.","Could not update Boltagon vocabulary. Check settings."),
    studio_vocabulary_full: t("No hay sitio para más términos. Revisa el vocabulario en Boltagon.","No room for more terms. Check vocabulary in Boltagon."),
    studio_storage: t("No se pudo guardar el cambio. Comprueba el espacio disponible.","Could not save your change. Check available disk space."),
    studio_dorian: t("Abre Dorian personal desde el Hub y vuelve a intentarlo. Tu toma sigue en Hyde.","Open personal Dorian from the Hub and try again. Your take is still in Hyde."),
    studio_dorian_check: t("Comprueba en Dorian si llegó la propuesta. Se ha evitado repetir el envío.","Check Dorian for the proposal. A duplicate submission was prevented."),
    studio_ffmpeg: t("Falta FFmpeg en el servidor de Hyde.","FFmpeg is missing on the Hyde server."),
    studio_short: t("La toma dura menos de un segundo. Repítela.","The take is under a second. Try again."),
    studio_media: t("No se pudo leer el vídeo WebM.","Could not read the WebM video."),
    studio_in_use: t("Restaura la referencia anterior antes de borrar.","Restore the previous reference before deleting."),
    studio_engine: t("Enciende el avatar en Conversación y espera a que el motor esté listo.","Start the avatar in Conversation and wait for it to be ready."),
    studio_motion: t("Hace falta un ajuste de gestos válido. Actualiza la lista de tomas.","A valid motion model is required. Refresh your takes."),
    studio_compare: t("No se pudieron generar las dos vistas. Espera a que termine el avatar y vuelve a probar.","Could not render both views. Wait until the avatar is free and try again."),
    studio_check: t("Revisa el texto, el ruido y el nivel de la voz. Puedes repetir la toma.","Check the transcript, noise and voice level. You can try another take."),
    studio_transcript_mismatch: t("Boltagon ha oído otra frase. Escucha la toma y guarda las palabras exactas antes de probar la voz.","Boltagon heard a different sentence. Listen to the take and save the exact words before testing the voice."),
    studio_incomplete: t("La prueba de voz se cortó. Prueba otra toma.","The voice test was cut short. Try another take."),
    voice_unavailable: t("Boltagon no ha podido generar la voz.","Boltagon could not generate speech."),
    device: t("Comprueba los permisos de cámara y micrófono y que tu navegador admita WebM.","Check camera and microphone access and WebM support."),
  };
  const $ = id => root.querySelector("#st-" + id);
  const options = obj => Object.entries(obj).map(([v, s]) => `<option value="${v}">${s}</option>`).join("");
  const sections = {takes:t("Mis tomas","My takes"), learn:t("Aprendizaje","Learning")};
  const interests = {mix:t("Variado","Mixed"),situation:t("Situaciones","Situations"),movie:t("Películas","Movies"),
    show:t("Series","Series"),book:t("Libros","Books"),news:t("Actualidad","News")};
  root.innerHTML = `
    <nav class="st-rail" aria-label="${t("Estudio","Studio")}">
      <div class="st-sessions">
        <h2>${t("Sesiones","Sessions")}</h2>
        ${Object.entries(modes).map(([mode,label])=>`
          <button type="button" data-session="${mode}" id="st-${mode==="prosody"?"tune":"session-"+mode}" disabled>
            ${icon(mode)}${label}</button>`).join("")}
      </div>
      <label class="st-modePicker"><span class="sr-only">${t("Sesión","Session")}</span>
        <select id="st-mode" disabled><option value="" disabled>${t("Sesiones","Sessions")}</option>${options(modes)}</select>
      </label>
      <div class="st-archive">
        <h2>${t("Biblioteca","Library")}</h2>
        <button id="st-takesNav" type="button" disabled>${icon("takes")}${sections.takes}<span id="st-count"></span></button>
        <button id="st-trainingNav" type="button" disabled>${icon("learn")}${sections.learn}</button>
      </div>
    </nav>
    <div class="st-work">
      <div class="st-heading">
        <h1 id="studio-title"></h1>
        <div id="st-sessionTools">
          <label>${t("Emoción","Emotion")}<select id="st-mood"><option value="">${t("Alternar","Rotate")}</option>${options(moods)}</select></label>
          <label hidden>${t("Tema","Topic")}<select id="st-interest">${options(interests)}</select></label>
        </div>
        <span class="muted" id="st-total" hidden></span>
      </div>
      <p class="notice" role="alert" id="st-alert"></p>
      <section id="st-sessionView">
        <div class="st-layout">
          <div class="st-camera">
            <video id="st-video" muted autoplay playsinline hidden></video>
            <span id="st-badge" hidden></span><strong id="st-clock"></strong>
            <meter id="st-level" min="0" max="1" value="0" aria-label="${t("Micrófono","Microphone")}" hidden></meter>
          </div>
          <div class="st-script">
            <div class="st-prompt" aria-live="polite">
              <strong id="st-role"></strong><p id="st-text"></p>
              <p id="st-source" hidden><a target="_blank" rel="noopener noreferrer"></a></p>
              <button type="button" id="st-skip">${icon("skip")}<span id="st-skipText"></span></button>
            </div>
            <div id="st-exercise" hidden></div>
          </div>
        </div>
        <p id="st-phase" role="status"></p>
        <div class="st-transport">
          <div class="st-options">
            <label><input id="st-auto" type="checkbox" checked> ${t("Seguir por turnos","Continue in turns")}</label>
            <label><input id="st-say" type="checkbox" checked> ${t("Escuchar al guía","Listen to the guide")}</label>
          </div>
          <div class="st-buttons">
            <button type="button" id="st-stop" hidden>${t("Salir","Leave")}</button>
            <button type="button" id="st-finish" hidden>${t("Guardar y salir","Save and leave")}</button>
            <button type="button" class="primary" id="st-start" disabled>${icon("call")}<span id="st-startLabel">${t("Preparar cámara","Set up camera")}</span></button>
          </div>
        </div>
        <div class="st-info">${icon("lock")}<p id="st-privacy"></p></div>
      </section>
      <section id="st-learnView" hidden>
        <section id="st-training" hidden></section>
        <h2>${t("Tomas por emoción","Takes by mood")}</h2>
        <div class="st-progress" id="st-progress"></div>
        <h2>${t("Ajustes de voz y dictado","Voice and dictation settings")}</h2>
        <div class="st-learning">
          <label><input id="st-pace" type="checkbox"> ${t("Adaptar el ritmo de «Mi voz» con todas mis tomas","Adapt My voice speed using new and saved takes")}</label>
          <p class="muted" id="st-rates"></p>
          <label><input id="st-vocab" type="checkbox"> ${t("Usar el vocabulario de Boltagon en el dictado de Hyde","Use Boltagon vocabulary when dictating in Hyde")}</label>
          <p class="muted" id="st-accuracy"></p>
        </div>
      </section>
      <section id="st-libraryView" hidden>
        <div class="st-library">
          <div id="st-shelf">
            <div id="st-monitor" hidden>
              <video id="st-replay" playsinline controls preload="none"></video>
              <p id="st-detail"></p>
              <label id="st-videoOpt" hidden><input id="st-includeVideo" type="checkbox">
                ${t("Usar este vídeo para aprender mis gestos","Learn my gestures from this video")}</label>
              <p id="st-videoNote" class="muted" hidden></p>
            </div>
            <button id="st-nextReview" type="button" hidden></button>
            <div id="st-list"></div>
            <div class="section-head"><div class="st-buttons">
              <button id="st-resetVoice" hidden>${t("Restaurar voz inicial","Restore initial voice")}</button>
              <button id="st-resetImage" hidden>${t("Restaurar imagen inicial","Restore initial image")}</button>
            </div></div>
          </div>
          <div id="st-review" hidden>
            <section id="st-prosody" hidden></section>
            <div id="st-trial" hidden>
              <div class="st-field-head">
                <button type="button" id="st-compare">${t("Comparar gestos","Compare gestures")}</button>
                <span class="muted">${t("Mismo audio · Hasta 3 segundos","Same audio · Up to 3 seconds")}</span>
              </div>
              <p role="status" id="st-trialStatus"></p>
              <div id="st-pair" hidden>
                <div class="st-pictures">
                  <figure><figcaption>${t("Gestos base","Base gestures")}</figcaption><img id="st-base" alt=""></figure>
                  <figure><figcaption>${t("Mis gestos","My gestures")}</figcaption><img id="st-personal" alt=""></figure>
                </div>
                <audio id="st-track" controls></audio>
              </div>
            </div>
            <div id="st-dictation">
              <h3>${t("Corregir dictado","Correct dictation")}</h3>
              <div class="st-compare">
                <div>
                  <div class="st-field-head"><label for="st-heard">${t("Original de Boltagon","Boltagon original")}</label>
                    <small class="muted">${t("Solo lectura","Read only")}</small></div>
                  <textarea id="st-heard" readonly rows="6" spellcheck="false"></textarea>
                </div>
                <div>
                  <div class="st-field-head"><label for="st-transcript">${t("Tu corrección","Your correction")}</label>
                    <small id="st-editState" role="status"></small></div>
                  <textarea id="st-transcript" rows="6" maxlength="1000" placeholder="${t("Escribe lo que dijiste","Enter what you said")}"></textarea>
                </div>
              </div>
              <details id="st-scriptReview" hidden>
                <summary>${t("Consultar guion de lectura","View reading script")}</summary>
                <p id="st-scriptText"></p>
                <p id="st-scriptScore" class="muted"></p>
                <button type="button" id="st-useScript">${t("Copiar guion a mi corrección","Copy script to my correction")}</button>
              </details>
              <div id="st-quiet" hidden>
                <button type="button" id="st-boost">${t("Probar el audio completo con más volumen","Try the full recording with more volume")}</button>
                <p class="muted" id="st-candidate"></p>
                <button type="button" id="st-copyCandidate" hidden>${t("Copiar al campo para revisar","Copy to field for review")}</button>
              </div>
              <p id="st-score" class="muted"></p>
              <label id="st-participation" hidden><input type="checkbox" id="st-include">
                ${t("Incluir esta toma en el aprendizaje de Boltagon","Include this take in Boltagon training")}</label>
              <p id="st-eligibility" class="muted" hidden></p>
              <p id="st-diff"></p>
              <div class="st-buttons">
                <button type="button" class="primary" id="st-check">${t("Guardar corrección","Save correction")}</button>
                <button type="button" id="st-advance" aria-keyshortcuts="Control+Enter">${t("Guardar y siguiente","Save and next")} · Ctrl+↵</button>
                <button type="button" id="st-resetText">${t("Recuperar original","Restore original")}</button>
                <button type="button" id="st-retest">${t("Repetir con el mismo audio","Retest same audio")}</button>
              </div>
              <div id="st-suggestions" hidden>
                <p class="muted">${t("Elige nombres o términos para el vocabulario general de Boltagon. Se conservarán si borras la toma. Puedes quitarlos en sus ajustes de dictado.","Choose names or terms for Boltagon’s shared vocabulary. They stay when you delete a take. Remove them in its dictation settings.")}</p>
                <div class="st-options" id="st-terms"></div>
                <button id="st-add" type="button" disabled>${t("Añadir a Boltagon y usar en Hyde","Add to Boltagon and use in Hyde")}</button>
              </div>
              <p id="st-repeat"></p>
            </div>
            <div id="st-dorian" hidden>
              <h3>${t("Perfil personal de Dorian","Personal Dorian profile")}</h3>
              <p id="st-question"></p>
              <div class="st-controls">
                <label>${t("Tema","Topic")}<select id="st-topic">${options(topics)}</select></label>
              </div>
              <label>${t("Respuesta para la ficha","Answer for the card")}<textarea id="st-answer" maxlength="1000" rows="3"></textarea></label>
              <p class="muted" id="st-note"></p>
              <label id="st-verbatim"><input id="st-verified" type="checkbox"> ${t("He revisado el texto y son mis palabras.","I checked this text and these are my own words.")}</label>
              <div class="st-buttons"><button id="st-propose" class="primary" disabled>${t("Proponer a Dorian","Propose to Dorian")}</button>
                <a href="http://127.0.0.1:8741/" target="_blank" rel="noopener noreferrer">${t("Abrir Dorian","Open Dorian")}</a></div>
            </div>
            <section id="st-conditioning" hidden></section>
            <details id="st-references">
              <summary>${t("Voz e imagen del avatar","Avatar voice and image")}</summary>
              <p class="muted">${t("Compara las tomas antes de cambiar de voz o imagen. La selección usa el nivel de la voz sobre el ruido, la luz y el contraste. No mide el parecido.","Compare takes before changing your voice or image. Suggestions use voice level above noise, lighting and contrast. They do not measure likeness.")}</p>
              <div id="st-voice">
                <h3>${t("Referencia de voz","Voice reference")}</h3>
                <p class="muted" id="st-testline"></p>
                <label id="st-consent"><input type="checkbox" id="st-own"> ${t("Es mi voz y autorizo crear un perfil privado en este equipo para Hyde.","I recorded my own voice and agree to create a private profile on this device for Hyde.")}</label>
                <div class="st-buttons">
                  <button id="st-current">${t("Escuchar voz actual","Hear current voice")}</button>
                  <button id="st-audition">${t("Probar esta voz","Test this voice")}</button>
                  <button class="primary" id="st-useVoice">${t("Usar esta voz","Use this voice")}</button>
                </div>
                <audio id="st-listen" controls hidden></audio>
              </div>
              <div id="st-visual">
                <p>${t("Pausa el vídeo en el gesto que quieras usar. Se recorta el centro. El cambio apaga el avatar hasta que lo enciendas de nuevo en Conversación.","Pause on the expression you want to use. The centre is cropped. Switch the avatar back on in Chat after changing it.")}</p>
                <div class="st-buttons"><button id="st-best">${t("Usar fotograma recomendado","Use suggested frame")}</button>
                <button id="st-still">${t("Usar este fotograma","Use this frame")}</button>
                <button id="st-motion">${t("Usar 2 s de gesto","Use 2 s of motion")}</button></div>
              </div>
              <div id="st-gestures"><button id="st-idle"></button>
                <p class="muted">${t("Mientras escucha, el avatar alterna los gestos que elijas. De cada emoción usa la toma con mejor luz y contraste.","While listening, the avatar cycles through your picks. It uses the best lighting and contrast per emotion.")}</p></div>
            </details>
            <button id="st-delete">${t("Borrar toma y perfil","Delete take and profile")}</button>
            <p id="st-feedback" role="status"></p>
          </div>
        </div>
      </section>
    </div>`;
  let current, scene, source, library, selected, recorder, stream, context, speech, meter, timer, audioURL;
  let closed = false, epoch = 0, skip = 0, turn = 0, phase = "off", busy = false;
  const active = token => !closed && token === epoch;
  const message = err => errors[err.message] || t("No se pudo completar la operación. Vuelve a intentarlo.","Could not complete the operation. Please try again.");
  const inform = (text="", error=false) => {
    $("alert").textContent = text;
    $("alert").dataset.error = String(error);
  };
  replayControls($("replay"), t, inform);
  const sessions = root.querySelectorAll("[data-session]");
  $("mode").value="call";
  function view(name) {
    pitch.stop();
    for (const id of ["listen","track","replay"]) $(id).pause();
    root.dataset.view=name;
    const session=name==="session";
    $("sessionView").hidden=$("sessionTools").hidden=!session;
    $("libraryView").hidden=name!=="takes";
    $("replay").preload=name==="takes"?"metadata":"none";
    $("learnView").hidden=name!=="learn";
    if (name==="takes") pitch.analyze();
    $("total").hidden=session;
    $("takesNav").setAttribute("aria-pressed",String(name==="takes"));
    $("trainingNav").setAttribute("aria-pressed",String(name==="learn"));
    if (!session) {
      $("mode").value="";
      ++epoch; // Ignore a pending prompt when switching away from a session.
    }
    for (const button of sessions) {
      button.setAttribute("aria-pressed",String(button.dataset.session===$("mode").value));
    }
    root.querySelector("#studio-title").textContent=sections[name] || modes[$("mode").value];
    window.scrollTo(0,0);
  }
  function browse(name) {
    if (library?.ffmpeg) inform();
    view(name);
  }
  $("takesNav").onclick=()=>browse("takes");
  $("trainingNav").onclick=()=>browse("learn");
  for (const button of sessions) button.onclick=()=>{
    $("mode").value=button.dataset.session;
    changeSession();
  };
  function renderPhase(next, text="") {
    phase = next;
    const off = next === "off", ready = next === "ready", recording = next === "record";
    $("video").hidden = off;
    root.dataset.phase=next;
    $("badge").hidden = off;
    $("badge").classList.toggle("st-live", recording);
    $("badge").textContent = recording ? t("Grabando","Recording") : t("Sin grabar","Not recording");
    $("clock").textContent = "";
    $("phase").textContent = text;
    $("start").disabled = !current || busy || !(off || ready || recording) || !library?.ffmpeg;
    $("startLabel").textContent = off ? t("Preparar cámara","Set up camera") : ready
      ? t("Empezar a grabar","Start recording") : t("Terminar turno","Finish turn");
    $("stop").hidden = off;
    $("finish").hidden = !recording;
    $("start").hidden = !(off || ready || (recording && $("auto").checked && !current?.example));
    $("finish").classList.toggle("primary",$("start").hidden);
    $("auto").disabled = $("say").disabled = !(off || ready) || busy;
    $("stop").textContent = recording ? t("Descartar y salir","Discard and leave") : t("Salir","Leave");
    const interview = $("mode").value==="profile";
    const canSkip = off || ready || (interview && (next==="guide" || next==="count") && !!current);
    const mixed=library?.interview_sources?.length && $("interest").value!=="situation";
    $("skipText").textContent=interview ? (mixed ? t("Otra pregunta","Another question") : t("Otra situación","Another situation")) : t("Otra propuesta","Another prompt");
    $("interest").disabled=!(off || ready) || busy;
    $("source").hidden=!interview || !source?.link || !(off || ready);
    $("skip").hidden = !canSkip || $("mode").value==="prosody";
    const locked=!off || busy || !library;
    for (const button of sessions) button.disabled=locked;
    $("mode").disabled=$("takesNav").disabled=$("trainingNav").disabled=locked;
    root.setAttribute("aria-busy",String(busy));
    $("exercise").inert = !off || busy;
    $("mood").disabled = !(off || ready);
    $("skip").disabled = !canSkip;
    $("review").inert = $("shelf").inert = !off || busy;
    $("vocab").disabled = $("pace").disabled = !off || busy;
    $("resetVoice").disabled = $("resetImage").disabled = !off || busy;
  }
  function stop() {
    pitch.stop();
    epoch++;
    clearInterval(timer);
    cancelAnimationFrame(meter);
    if (recorder?.state === "recording") recorder.stop();
    recorder = null;
    speech?.stop();
    speech = null;
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    context?.close();
    context = null;
    $("video").srcObject = null;
    $("level").hidden = true;
    renderPhase("off");
  }
  function privacy() {
    const mode = $("mode").value;
    $("privacy").textContent = t("Se guarda en este equipo. Si sales o cambias de pestaña, se descarta el turno en curso. ",
      "Takes are saved on this computer. Leaving or hiding this tab discards an unfinished turn. ") +
      (library?.learning?.motion ? t("Los vídeos se usan para aprender tus gestos. Puedes excluirlos en Mis tomas. ",
        "New videos are included in local gesture training. You can exclude them in My takes. ") : "") +
      (mode === "face" ? t("Solo vídeo, sin micrófono.","Video only, no microphone.") :
      t("Cada turno termina al hacer una pausa o a los 24 s. ","Video and voice until a pause or 24 seconds. ") +
      (mode === "profile" ? t("El modelo del Hub recibe el tema inicial, la última pregunta y tu respuesta en texto. ",
        "The Hub model receives the opening topic, the last question and your reply as text. ") :
      mode === "call" ? t("El modelo del Hub recibe el texto de tu última respuesta para repreguntar. ",
        "The Hub model receives your last answer as text for a follow-up. ") : "") +
      (mode === "profile" ? t("Tú eliges qué respuestas proponer a tu archivo personal en Mis tomas.",
        "Choose answers to propose to your personal archive in My takes.") : ""));
  }
  async function guide(token, previous=null) {
    const mode = $("mode").value;
    privacy();
    $("start").disabled = true;
    if (mode==="profile" && !previous) {
      $("role").textContent=t("Preparando la pregunta…","Preparing a question…");
      $("text").textContent="";
      $("source").hidden=true;
    }
    const exercise=pitch.prompt();
    if (mode==="prosody") {
      current=exercise;
      $("role").textContent=exercise ? "" : t("Crea una frase para practicar","Create a practice sentence");
      renderPhase(phase);
      return;
    }
    const prompt = await api(url+"/guide","POST",{mode, mood:$("mood").value || null, skip, lang, previous,
      interest:mode==="profile" ? $("interest").value : "mix",
      scene:mode==="profile" && previous ? scene : null});
    if (!active(token)) return;
    if (!prompt.follow_up) {
      scene=mode==="profile" ? prompt.text : null;
      source=mode==="profile" && prompt.source ? prompt : null;
    }
    current = prompt;
    $("role").textContent = mode === "profile"
      ? (current.follow_up ? t("Tu turno","Your turn") : t("¿Qué harías tú?","What would you do?"))
      : moods[current.mood] + " · " + role[mode];
    if (source) {
      $("role").textContent=interests[source.source];
      if (source.link) {
        $("role").textContent+=" · El País · "+source.date;
        const link=$("source").querySelector("a");
        link.textContent=t("Leer en El País","Read in El País");
        link.href=source.link;
      }
    }
    if (prompt.unavailable) $("role").textContent=interests[prompt.unavailable]+t(" sin datos · Situación alternativa"," unavailable · Alternative situation");
    if (mode === "profile" && current.connected === false) $("role").textContent += t(" · Dorian sin conexión"," · Dorian offline");
    $("text").textContent = current.text;
    if (phase === "off" || phase === "ready") renderPhase(phase);
  }
  function resetGuide(changeMode) {
    if (!$("mode").value) return;
    if (changeMode) {
      $("auto").checked = ["call","profile"].includes($("mode").value);
      $("mood").parentElement.hidden = $("mode").value === "profile";
      $("interest").parentElement.hidden = $("mode").value !== "profile" || !library?.interview_sources?.length;
    }
    const token = ++epoch;
    current = null;
    guide(token).catch(err => { if (active(token)) inform(message(err),true); });
  }
  async function preview() {
    pitch.stop();
    const token = ++epoch;
    inform();
    $("replay").pause();
    $("listen").pause();
    $("track").pause();
    renderPhase("opening",t("Esperando permiso…","Waiting for access…"));
    try {
      if (!window.MediaRecorder?.isTypeSupported("video/webm")) throw Error("device");
      context = new AudioContext();
      await context.resume();
      if (!active(token)) return;
      const tracks = await navigator.mediaDevices.getUserMedia({
        video: {width:{ideal:1280,max:1280},height:{ideal:720,max:720},frameRate:{ideal:25,max:25}},
        audio: current.mode !== "face" && {echoCancellation:true,noiseSuppression:true},
      });
      if (!active(token)) { tracks.getTracks().forEach(track => track.stop()); return; }
      stream = tracks;
      tracks.getTracks().forEach(track => track.addEventListener("ended", () => { if (tracks === stream) stop(); }));
      $("video").srcObject = tracks;
      await $("video").play();
      if (!active(token)) return;
      if (tracks.getAudioTracks().length) {
        const analyser = context.createAnalyser();
        context.createMediaStreamSource(tracks).connect(analyser);
        const samples = new Float32Array(analyser.fftSize);
        $("level").hidden = false;
        function level() {
          analyser.getFloatTimeDomainData(samples);
          $("level").value = Math.max(...samples) * 3;
          meter = requestAnimationFrame(level);
        }
        level();
      }
      renderPhase("ready",t("Centra la cara y evita reflejos en las gafas.","Centre your face and avoid reflections on glasses."));
    } catch {
      if (active(token)) { stop(); inform(errors.device,true); }
    }
  }
  async function sound(path, body) {
    const response = await fetch(url+path,{method:"POST",headers:{"X-Hoard-Request":"1","Content-Type":"application/json"},
      body:JSON.stringify(body)});
    if (!response.ok) throw Error((await response.json()).code);
    return response.blob();
  }
  async function ask(token) {
    if (!$("say").checked) return;
    try {
      const file = current.example ? await (await fetch(url+"/prosody/"+current.example)).blob() :
        await sound("/say",{lang,text:current.text});
      if (!active(token)) return;
      const audio = await context.decodeAudioData(await file.arrayBuffer());
      if (!active(token)) return;
      speech = context.createBufferSource();
      speech.buffer = audio;
      speech.connect(context.destination);
      await new Promise(resolve => { speech.onended = resolve; speech.start(); });
      if (active(token)) speech = null;
    } catch {
      if (active(token)) inform(t("Guía sin audio. Sigue el texto en pantalla.","Guide audio unavailable. Follow the text on screen."));
    }
  }
  function record(token) {
    return new Promise((resolve,reject) => {
      const silent = current.mode === "face", parts = [];
      const rec = new MediaRecorder(stream,{mimeType:"video/webm",videoBitsPerSecond:2400000});
      recorder = rec;
      rec.ondataavailable = e => { if (e.data.size) parts.push(e.data); };
      rec.onerror = () => reject(Error("device"));
      rec.onstop = () => {
        if (active(token)) clearInterval(timer);
        resolve(new Blob(parts,{type:"video/webm"}));
      };
      rec.start();
      const start = performance.now(), limit = silent ? 6 : 24;
      renderPhase("record",t("Turno ","Turn ") + (++turn));
      function clock() {
        const elapsed = (performance.now()-start)/1000;
        $("clock").textContent = Math.floor(elapsed) + " / " + limit + " s";
        if (elapsed >= limit && rec.state === "recording") rec.stop();
      }
      clock();
      timer = setInterval(clock,100);
      if (!silent) finishOnPause(context,rec,1800);
    });
  }
  async function run(newStory=false) {
    const token = ++epoch;
    if (!newStory) turn = 0;
    inform();
    try {
      if (newStory) {
        speech?.stop();
        speech=null;
        current=null;
        renderPhase("guide",t("Buscando otra situación…","Finding another situation…"));
        await guide(token);
      }
      while (active(token)) {
        renderPhase("guide",t("Guía · escucha antes de responder","Guide · listen before replying"));
        await ask(token);
        if (!active(token)) return;
        for (let n=2; n>0; n--) {
          renderPhase("count",t("La grabación empieza en ","Recording starts in ") + n);
          await pause(1000);
          if (!active(token)) return;
        }
        const blob = await record(token);
        if (!active(token)) return;
        renderPhase("saving",t("Guardando y comprobando la toma…","Saving and checking take…"));
        const args = new URLSearchParams({mode:current.mode,mood:current.mood,lang});
        if (current.example) {
          args.set("example",current.example);
          args.set("word",current.word);
        }
        const headers = {"X-Hoard-Request":"1"};
        if (current.mode === "read") headers["X-Interview-Prompt"] = encodeURIComponent(current.text);
        if (current.mode === "profile") {
          args.set("topic",current.topic);
          args.set("follow_up",String(current.follow_up));
          headers["X-Interview-Prompt"] = encodeURIComponent(current.text);
        }
        const r = await fetch(url+"/takes?"+args,{method:"POST",headers,body:blob});
        const row = await r.json();
        if (!r.ok) throw Error(row.code);
        if (closed) return;
        await refresh(row.id);
        if (!active(token)) return;
        skip = 0;
        if (row.prosody || !$("auto").checked || (row.mode !== "face" && !row.transcript)) {
          stop();
          inform(row.transcript || row.mode === "face" ? t("Toma guardada.","Take saved.") :
            t("Vídeo guardado sin transcripción. Puedes escribirla al revisar.","Video saved without transcript. You can enter it during review."));
          view("takes");
          return;
        }
        if (row.mode==="profile") current=null;
        renderPhase("guide",t("Toma guardada. Preparando el siguiente turno…","Take saved. Preparing the next turn…"));
        await guide(token,["call","profile"].includes(row.mode) ? row.id : null);
      }
    } catch (err) {
      if (active(token)) { stop(); inform(message(err),true); }
    }
  }

  let pair, animation;
  const track = $("track");
  function drawPair() {
    cancelAnimationFrame(animation);
    if (!pair) return;
    for (const name of ["base","personal"]) {
      const frames = pair[name], image = $(name);
      const frame = frames.findLast(entry=>entry[0] <= track.currentTime*pair.rate) || frames[0];
      if (image.dataset.sample !== String(frame[0])) {
        image.dataset.sample = frame[0];
        image.src = "data:image/jpeg;base64,"+frame[1];
      }
    }
    if (!track.paused && !track.ended) animation = requestAnimationFrame(drawPair);
  }
  track.onplay = () => { $("listen").pause(); $("replay").pause(); drawPair(); };
  track.onseeked = track.onpause = drawPair;
  $("replay").onplay = $("listen").onplay = () => track.pause();
  function forgetPair() {
    pair = null;
    cancelAnimationFrame(animation);
    track.pause();
    track.removeAttribute("src");
    track.load();
    for (const name of ["base","personal"]) {
      $(name).removeAttribute("src");
      delete $(name).dataset.sample;
    }
    $("pair").hidden = true;
    $("trialStatus").textContent = "";
  }
  $("compare").onclick = () => operation(async()=>{
    const id = selected.id;
    $("replay").pause();
    clearAudio();
    $("trialStatus").textContent = t("Generando las dos vistas en la Aorus…","Rendering both views on the Aorus…");
    try {
      const data = await api(url+"/learning/compare","POST",{id});
      if (closed || selected?.id !== id || $("trial").hidden) return;
      pair = data;
      track.src = "data:audio/wav;base64,"+data.audio;
      $("pair").hidden = false;
      drawPair();
    } finally {
      if (!closed) $("trialStatus").textContent = "";
    }
  });
  function clearAudio() {
    forgetPair();
    $("listen").pause();
    $("listen").removeAttribute("src");
    $("listen").hidden = true;
    if (audioURL) URL.revokeObjectURL(audioURL);
    audioURL = null;
  }
  const score = data => data.errors + (data.errors === 1 ? t(" error en "," error in ") : t(" errores en "," errors in ")) +
    data.words + (data.words === 1 ? t(" palabra"," word") : t(" palabras"," words")) +
    t(" · Tasa de error "," · Word error rate ") + data.wer.toLocaleString(lang) + "%";
  const diff = data => data.changes.map(c => (c.heard || "∅")+" → "+(c.expected || "∅")).join("  ·  ");
  const drafts = new Map();
  function pending(data, except) {
    const items = data.takes, start = items.findIndex(row=>row.id === except)+1;
    return [...items.slice(start),...items.slice(0,start)].filter(row=>row.id !== except &&
      row.mode !== "face" && (!row.dictation || drafts.has(row.id) ||
        (data.learning?.configured && row.training === undefined)));
  }
  $("nextReview").onclick = () => {
    const next = pending(library, selected?.id)[0] || pending(library)[0];
    if (next) { show(next); $("transcript").focus(); }
  };
  function updateCorrection(row) {
    const value = $("transcript").value, check = row.dictation;
    const dirty = value !== (check?.reference ?? $("heard").value);
    pitch.approval(dirty);
    if (dirty) drafts.set(row.id, value);
    else drafts.delete(row.id);
    $("editState").textContent = dirty ? t("Sin guardar","Unsaved") : check ? t("Guardada","Saved") : t("Editable","Editable");
    $("resetText").disabled = !$("heard").value || value === $("heard").value;
    const needsConfirmation = check && !dirty && library.learning?.configured && row.training === undefined;
    $("check").disabled = !value.trim() || (!!check && !dirty && !needsConfirmation);
    const count = pending(library).length;
    $("nextReview").hidden = !count;
    $("nextReview").textContent = t("Revisar pendientes","Review pending") + " · " + count;
    $("advance").hidden = !pending(library,row.id).length;
    $("advance").disabled = $("check").disabled;
    $("check").textContent = needsConfirmation ? t("Confirmar texto literal","Confirm verbatim text") :
      t("Guardar corrección","Save correction");
    $("retest").disabled = !check || dirty;
    $("score").textContent = dirty ? t("Guarda la corrección para calcular los errores.","Save the correction to calculate errors.") :
      check ? score(check.original) : t("Escucha la toma y corrige la copia. Si ya es exacta, guárdala tal cual.",
      "Listen and edit the copy. If it is already accurate, save it unchanged.");
    $("diff").textContent = !dirty && check ? diff(check.original) : "";
    $("suggestions").hidden = dirty || !$("terms").childElementCount;
    $("repeat").hidden = dirty;
  }
  function showDictation(row) {
    learning.showTake(row);
    $("dictation").hidden = row.mode === "face";
    $("quiet").hidden = row.issue !== "no_speech" && row.heard !== "";
    $("candidate").textContent = "";
    $("copyCandidate").hidden = true;
    const check = row.dictation, last = check?.repeat;
    $("heard").value = row.heard ?? (row.prepared ? "" : row.transcript);
    $("heard").placeholder = row.heard === "" || row.issue === "no_speech" ? t("Sin voz reconocida","No speech detected") :
      t("Se transcribirá de nuevo al guardar.","Audio will be transcribed again when saving.");
    $("transcript").value = drafts.get(row.id) ?? check?.reference ?? $("heard").value;
    for (const field of [$("heard"), $("transcript")]) {
      field.lang = row.lang;
      field.scrollTop = 0;
    }
    $("scriptReview").hidden = !row.script;
    $("scriptReview").open = false;
    $("scriptText").textContent = row.script || "";
    $("scriptScore").textContent = row.preview ? score(row.preview)+" · "+diff(row.preview) : "";
    $("repeat").textContent = last ? (last.hints ? t("Con vocabulario","With vocabulary") : t("Sin vocabulario","Without vocabulary"))+
      " · "+score(last)+" · "+(last.text || t("Sin voz reconocida","No speech detected"))+" "+diff(last) : "";
    const terms = [...new Set((check?.original.changes || []).map(c=>c.expected).filter(s=>s && s.length<=128))];
    $("add").disabled = true;
    $("terms").replaceChildren(...terms.map(term=>{
      const label=document.createElement("label"), box=document.createElement("input");
      box.type="checkbox";
      box.value=term;
      box.onchange=()=>{ $("add").disabled = !$("terms").querySelector("input:checked"); };
      label.append(box, " "+term);
      return label;
    }));
    updateCorrection(row);
  }
  function show(row) {
    const previous=selected?.id;
    selected = row;
    pitch.show(row,library);
    clearAudio();
    $("feedback").textContent = "";
    $("review").hidden = $("monitor").hidden = !row;
    if (row?.id!==previous) $("references").open = row?.mode==="face";
    $("replay").pause();
    $("replay").removeAttribute("src");
    if (!row) return;
    for (const b of $("list").children) b.setAttribute("aria-pressed",String(b.dataset.id === row.id));
    $("replay").dataset.seconds=row.seconds;
    $("replay").src = url+"/takes/"+row.id;
    showDictation(row);
    $("testline").textContent = t("Frase de prueba · ","Test phrase · ") + library.test_text[row.lang];
    $("consent").hidden = !!row.prepared;
    $("own").checked = false;
    $("voice").hidden = row.mode === "face";
    $("dorian").hidden = row.mode !== "profile";
    if (row.mode === "profile") {
      const done = !!row.proposal || !!row.sending;
      $("question").textContent = row.question;
      $("topic").value = row.proposal?.topic || row.topic;
      $("answer").value = row.proposal?.text || row.dictation?.reference || row.transcript;
      $("verified").checked = false;
      $("propose").disabled = true;
      $("topic").disabled = $("answer").disabled = $("verbatim").hidden = $("propose").hidden = done;
      $("note").textContent = row.sending ? errors.studio_dorian_check : row.proposal
        ? t("Propuesta enviada. Revísala en Dorian. Si borras el vídeo aquí, la ficha se conserva.","Proposal sent. Review it in Dorian. Deleting this video leaves the card in Dorian.")
        : t("Envía solo el texto revisado como ficha privada pendiente. El audio y el vídeo se quedan en Hyde.","Send only your reviewed words as a pending private card. The recording stays here.");
    }
    $("visual").hidden = !library.managed;
    $("motion").hidden = row.mode !== "face" || row.seconds < 2;
    $("gestures").hidden = row.mode !== "face";
    $("idle").textContent = row.idle ? t("Quitar del reposo","Remove from idle") : t("Añadir al reposo","Add to idle");
    $("useVoice").disabled = !row.tested || library.active.voice === row.id;
    $("useVoice").textContent=row.prosody?t("Cambiar mi voz principal","Change my main voice"):t("Usar esta voz","Use this voice");
    $("audition").disabled = !row.prepared;
    $("detail").textContent = moods[row.mood] + " · " + row.seconds.toFixed(1) + " s · " +
      t("Luz y contraste ","Light and contrast ") + row.image_score + "/100" +
      (row.voice_score !== null ? t(" · Voz sobre fondo "," · Voice over background ") + row.voice_score + " dB" :
        row.mode !== "face" ? t(" · Revisa el audio y el texto"," · Check audio and transcript") : "");
  }
  function renderLibrary(data, focus) {
    library = data;
    privacy();
    learning.render(data.learning);
    $("vocab").checked = data.vocabulary;
    const summary = Object.entries(data.dictation).filter(([,v])=>v.reviewed).map(([key,v])=>
      key.toUpperCase()+" · "+v.reviewed+t(" tomas revisadas · "," reviewed takes · ")+score(v)+
      (v.paired ? " · "+v.paired+t(" repetidas, error "," retested, error ")+v.before+"% → "+v.after+"%" : ""));
    $("accuracy").textContent = summary.join("  /  ") || t("Confirma una transcripción para medir el dictado.","Confirm a transcript to measure dictation.");
    $("pace").checked = data.adapt;
    $("rates").textContent = (data.rates[lang] ? data.rates[lang] + t(" palabras por minuto."," words per minute.") :
      t("Necesitas dos tomas claras con al menos cuatro palabras cada una.","Record two clear takes with at least four words each.")) +
      t(" La cadencia importada de Dorian tiene prioridad.","An imported Dorian cadence takes priority.");
    $("count").textContent = data.total;
    $("total").textContent = data.total + (data.total===1 ? t(" toma · "," take · ") : t(" tomas · "," takes · ")) + Math.round(data.seconds) + " s";
    $("progress").replaceChildren(...Object.entries(moods).map(([m,name])=>{
      const cell=document.createElement("span");
      cell.textContent=name+" · "+data.counts[m];
      cell.classList.toggle("st-covered",data.counts[m]>0);
      return cell;
    }));
    $("resetVoice").hidden = !data.active.voice;
    $("resetImage").hidden = !data.active.image;
    const items = data.takes;
    $("nextReview").hidden = !items.length;
    const best = new Map();
    for (const r of items) {
      for (const field of ["voice_score","image_score"]) {
        const key = r.mood + field;
        if (r[field] !== null && (!best.has(key) || best.get(key)[field] < r[field])) best.set(key,r);
      }
    }
    $("list").replaceChildren(...items.map(row => {
      const b = document.createElement("button"), note = document.createElement("small");
      b.dataset.id = row.id;
      b.textContent = (row.prosody ? modes.prosody : modes[row.mode])+" · "+(row.topic ? topics[row.topic] : moods[row.mood]);
      const tags = [new Date(row.created).toLocaleString(lang === "es" ? "es-ES":"en-GB",{dateStyle:"short",timeStyle:"short"})];
      if (data.active.voice === row.id) tags.push(t("Voz activa","Active voice"));
      if (data.active.image?.id === row.id) tags.push(t("Imagen activa","Active image"));
      if (row.idle) tags.push(t("Reposo","Idle"));
      if (row.prosody) tags.push((row.prosody.preferred ? t("Referencia · ","Reference · ") :
        t("Entonación · ","Intonation · "))+row.prosody.label);
      if (row.proposal) tags.push(t("Propuesta enviada","Proposal sent"));
      if (row.dictation) tags.push(t("Dictado revisado","Dictation checked"));
      if (best.get(row.mood+"voice_score") === row) tags.push(t("Mayor claridad","Clearest voice"));
      if (best.get(row.mood+"image_score") === row) tags.push(t("Mejor luz y contraste","Best light and contrast"));
      note.textContent = tags.join(" · ");
      b.append(note);
      b.onclick = () => {
        show(row);
        if (matchMedia("(max-width: 960px)").matches) $("monitor").scrollIntoView({block:"start"});
      };
      return b;
    }));
    if (!items.length) $("list").textContent = t("Tus tomas aparecerán aquí.","Your takes will appear here.");
    show(items.find(r=>r.id===focus) || items[0]);
    renderPhase(phase);
    if (!data.ffmpeg) inform(errors.studio_ffmpeg,true);
  }
  async function refresh(focus) {
    const data = await api(url);
    if (!closed) renderLibrary(data,focus);
  }
  async function operation(fn) {
    if (busy || phase !== "off") return;
    busy = true;
    renderPhase(phase);
    inform();
    $("feedback").textContent = t("Procesando…","Working…");
    $("review").inert = $("shelf").inert = $("vocab").disabled = $("pace").disabled = true;
    $("start").disabled = $("resetImage").disabled = $("resetVoice").disabled = true;
    try {
      await fn();
      if (!closed) $("feedback").textContent = "";
    } catch (err) {
      if (!closed) {
        $("feedback").textContent = message(err);
        inform(message(err),true);
      }
    } finally {
      busy=false;
      if (!closed) renderPhase(phase);
    }
  }
  async function play(candidate) {
    const row = selected;
    $("replay").pause();
    clearAudio();
    const file = await sound(candidate ? "/audition" : "/current",candidate ?
      {id:row.id,transcript:row.prepared ? row.transcript : $("transcript").value,own_voice:$("own").checked || !!row.prepared} : {id:row.id});
    if (closed) return;
    if (candidate) await refresh(row.id);
    if (closed) return;
    const player=$("listen");
    player.hidden=false;
    player.src=audioURL=URL.createObjectURL(file);
    await player.play().catch(()=>{});
  }
  async function select(channel, reset=false, suggested=false) {
    $("replay").pause();
    const id = reset ? null : selected.id;
    const at = id && channel !== "voice" && !suggested ? $("replay").currentTime : null;
    const data = await api(url+"/reference","PUT",{id,channel,at});
    await sync();
    if (closed) return;
    renderLibrary(data,id);
    inform(channel === "voice" ? t("Voz actualizada.","Voice updated.") :
      t("Referencia guardada. En Conversación pulsa «Encender avatar».","Reference saved. Choose Start avatar in Chat."));
  }
  $("start").onclick = () => {
    if (phase==="off") void preview();
    else if (phase==="ready") void run();
    else if (recorder?.state==="recording") recorder.stop();
  };
  function changeSession() {
    skip=0;
    view("session");
    if (library?.ffmpeg) inform();
    if ($("mode").value==="prosody") $("mood").value="neutral";
    resetGuide(true);
  }
  $("mode").onchange=changeSession;
  $("interest").onchange=()=>{ skip=0; resetGuide(false); };
  $("mood").onchange = () => { skip=0; resetGuide(false); };
  $("stop").onclick = stop;
  $("finish").onclick = () => {
    $("auto").checked=false;
    if (recorder?.state==="recording") recorder.stop();
  };
  $("skip").onclick = () => {
    skip++;
    if (phase==="guide" || phase==="count") void run(true);
    else resetGuide(false);
  };
  $("own").onchange = () => { $("audition").disabled = !$("own").checked; };
  $("boost").onclick = () => operation(async()=>{
    const result = await api(url+"/dictation/quiet","POST",{id:selected.id});
    if (closed) return;
    $("candidate").textContent = t("Propuesta sin verificar · ","Unverified suggestion · ")+result.text;
    $("copyCandidate").hidden = false;
    $("copyCandidate").onclick = () => replaceCorrection(result.text);
  });
  $("transcript").oninput = () => updateCorrection(selected);
  function replaceCorrection(value) {
    $("transcript").value = value;
    updateCorrection(selected);
    $("transcript").focus();
  }
  $("resetText").onclick = () => replaceCorrection($("heard").value);
  $("useScript").onclick = () => replaceCorrection(selected.script);
  function dictation(path,method,body,notice,advance=false) {
    let target;
    return operation(async()=>{
      const data = await api(url+"/dictation"+path,method,body);
      if (!path) drafts.delete(body.id);
      if (!closed) {
        if (advance) target = pending(data,body.id)[0];
        renderLibrary(data,target?.id || selected?.id);
        inform(notice);
      }
    }).then(()=>{
      if (!closed && target && selected?.id === target.id) $("transcript").focus();
    });
  }
  const confirmText = advance=>dictation("","PUT",{id:selected.id,reference:$("transcript").value},
    t("Corrección guardada. Se conserva el original de Boltagon.","Correction saved. The original recognition is preserved."),advance);
  $("check").onclick = ()=>confirmText(false);
  $("advance").onclick = ()=>confirmText(true);
  $("transcript").addEventListener("keydown",event=>{
    if (event.ctrlKey && event.key === "Enter" && !event.repeat && !event.isComposing) {
      event.preventDefault();
      if (!$("check").disabled) confirmText(true);
    }
  });
  $("retest").onclick = ()=>dictation("/retest","POST",{id:selected.id},t("Prueba repetida.","Retest completed."));
  $("vocab").onchange = ()=>dictation("/vocabulary","PUT",{enabled:$("vocab").checked},t("Preferencia actualizada.","Preference updated."));
  $("add").onclick = ()=>dictation("/terms","POST",{id:selected.id,terms:[...$("terms").querySelectorAll("input:checked")].map(b=>b.value)},
    t("Vocabulario actualizado. Repite la prueba para comprobar el resultado.","Vocabulary updated. Retest to check the result."));
  $("answer").oninput = $("topic").onchange = () => {
    $("verified").checked = false;
    $("propose").disabled = true;
  };
  $("verified").onchange = () => { $("propose").disabled = !$("verified").checked || !$("answer").value.trim(); };
  $("propose").onclick = () => operation(async()=>{
    const data = await api(url+"/dorian","POST",{id:selected.id,topic:$("topic").value,
      verbatim:$("verified").checked,text:$("answer").value});
    if (!closed) renderLibrary(data,selected.id);
  });
  $("current").onclick = () => operation(()=>play(false));
  $("audition").onclick = () => operation(()=>play(true));
  $("useVoice").onclick = () => operation(()=>select("voice"));
  $("still").onclick = () => operation(()=>select("portrait"));
  $("best").onclick = () => operation(()=>select("portrait",false,true));
  $("motion").onclick = () => operation(()=>select("motion"));
  $("resetVoice").onclick = () => operation(()=>select("voice",true));
  $("resetImage").onclick = () => operation(()=>select("portrait",true));
  $("pace").onchange = () => operation(async()=>{
    const data = await api(url+"/pace","PUT",{enabled:$("pace").checked});
    if (!closed) renderLibrary(data,selected?.id);
  });
  $("idle").onclick = () => operation(async()=>{
    const data = await api(url+"/idle","PUT",{id:selected.id,enabled:!selected.idle});
    await sync();
    if (!closed) renderLibrary(data,selected.id);
  });
  $("delete").onclick = () => {
    if (confirm(t("¿Borrar la toma y su perfil de voz? Las fichas de Dorian se conservan.","Delete this take and its voice profile? Dorian cards are kept."))) {
      operation(async()=>{
        const data = await api(url+"/takes/"+selected.id,"DELETE");
        drafts.delete(selected.id);
        if (selected.idle) await sync();
        if (!closed) { renderLibrary(data); resetGuide(false); }
      });
    }
  };
  const learning = learningPanel($, t, api, () => selected, renderLibrary, inform, message, forgetPair);
  const pitch=prosodyPanel($,t,lang,api,operation,refresh,renderLibrary,inform,message,sound,resetGuide,()=>view("session"));
  function hide() { if (document.hidden) stop(); }
  document.addEventListener("visibilitychange",hide);
  window.addEventListener("pagehide",stop);
  view("session");
  privacy();
  refresh().then(()=>{
    if (closed) return;
    for (const option of $("interest").options) {
      option.hidden=!(["mix","situation"].includes(option.value) || library.interview_sources?.includes(option.value));
    }
    if (location.hash==="#prosody") $("tune").click();
    else if (location.hash==="#interview") $("session-profile").click();
    else resetGuide(false);
  }).catch(err=>{ if (!closed) inform(message(err),true); });
  return {stop,close() {
    closed=true;
    learning.close();
    stop();
    pitch.close();
    clearAudio();
    $("replay").pause();
    document.removeEventListener("visibilitychange",hide);
    window.removeEventListener("pagehide",stop);
    root.replaceChildren();
  }};
}
