import { handles, bindHandles } from "./trim.js";
import { icon } from "./studio-icons.js";
import { waveform } from "./waveform.js";

// Analyze only the selected pair, locally and in small blocks. Pitch is estimated, not a match score.
const url = "/api/studio";
const tokens = text => [...text.normalize("NFC").matchAll(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)];

async function measure(buffer, active) {
  const values = buffer.getChannelData(0), points = [], size = 320; // 40 ms at 8 kHz
  const samples = new Float32Array(size);
  for (let start=0; start+size<=values.length; start+=160) {
    if (points.length % 60 === 0) {
      await new Promise(resolve=>setTimeout(resolve,0));
      if (!active()) return [];
    }
    let mean=0, energy=0;
    for (let i=0;i<size;i++) mean+=values[start+i];
    for (let i=0;i<size;i++) {
      samples[i]=values[start+i]-mean/size;
      energy+=samples[i]*samples[i];
    }
    const level=Math.sqrt(energy/size);
    let pitch=0, best=.62;
    if (level>.004) {
      const corr=new Float32Array(126);
      for (let lag=19;lag<corr.length;lag++) {
        let dot=0, a=0, b=0;
        for (let i=0;i<size-lag;i++) {
          const x=samples[i], y=samples[i+lag];
          dot+=x*y;
          a+=x*x;
          b+=y*y;
        }
        corr[lag]=dot/Math.sqrt(a*b+1e-14);
      }
      for (let lag=20;lag<125;lag++) {
        if (corr[lag]>best && corr[lag]>=corr[lag-1] && corr[lag]>corr[lag+1]) {
          const a=corr[lag-1], b=corr[lag], c=corr[lag+1];
          pitch=8000/(lag+.5*(a-c)/(a-2*b+c));
          best=corr[lag]+.08; // keep the first strong peak over its multiples
        }
      }
    }
    points.push({level,pitch,ms:start/8+20});
  }
  return points;
}

function estimate(text, index, length) {
  const weights=tokens(text).map(m=>m[0].length+1);
  const fraction=n=>weights.slice(0,n).reduce((a,b)=>a+b,0)/weights.reduce((a,b)=>a+b,0);
  const left=Math.max(0,Math.round(length*fraction(index))-100);
  return [left,Math.min(length,Math.round(length*fraction(index+1))+100)];
}

function graph(canvas, points, bounds, length, t) {
  const ctx=canvas.getContext("2d"), width=canvas.width, height=canvas.height;
  const x=ms=>width*ms/length;
  ctx.clearRect(0,0,width,height);
  const color=getComputedStyle(canvas).color;
  ctx.fillStyle=color;
  ctx.globalAlpha=.12;
  ctx.fillRect(x(bounds[0]),0,x(bounds[1]-bounds[0]),height);
  const peak=Math.max(.001,...points.map(p=>p.level));
  ctx.globalAlpha=.3;
  for (const point of points) {
    const bar=height*.38*point.level/peak;
    ctx.fillRect(x(point.ms),height*.5-bar,Math.max(1,x(16)),2*bar);
  }
  ctx.globalAlpha=1;
  ctx.strokeStyle=color;
  ctx.lineWidth=3;
  ctx.beginPath();
  let pen=false;
  for (const point of points) {
    if (!point.pitch) { pen=false; continue; }
    const y=height*(.93-.86*Math.log(point.pitch/64)/Math.log(400/64));
    if (pen) ctx.lineTo(x(point.ms),y);
    else ctx.moveTo(x(point.ms),y);
    pen=true;
  }
  ctx.stroke();
  for (const ms of bounds) ctx.fillRect(x(ms)-1,0,2,height);
  const pitched=points.filter(p=>p.ms>=bounds[0] && p.ms<=bounds[1] && p.pitch).map(p=>p.pitch);
  const median=notes=>notes.slice().sort((a,b)=>a-b)[Math.floor(notes.length/2)];
  const n=Math.floor(pitched.length/3);
  const change=n>=3 ? 12*Math.log2(median(pitched.slice(-n))/median(pitched.slice(0,n))) : null;
  const meter=(bounds[1]-bounds[0])+" ms · "+(pitched.length>=3 ? Math.round(median(pitched))+" Hz" :
    t("Tono no detectado","Pitch not detected"));
  return {meter,change};
}

export function prosodyPanel($,t,lang,api,operation,refresh,renderLibrary,inform,message,sound,resetGuide,openSession) {
  const mode=$("mode"), guide=$("exercise"), comparison=$("prosody");
  guide.innerHTML=`
    <div class="st-phraseHead">
      <label id="st-picker">
        <span id="st-ordinal"></span>${icon("down")}
        <select id="st-examples" aria-label="${t("Frase del avatar","Avatar phrase")}"></select>
      </label>
      <details id="st-compose"><summary>${icon("plus")}${t("Nueva frase","New sentence")}</summary>
        <div class="st-editor">
          <div id="st-drills"></div>
          <textarea id="st-phrase" rows="2" maxlength="180" aria-label="${t("Nueva frase","New sentence")}" placeholder="${t("Escribe entre 2 y 40 palabras","Enter 2 to 40 words")}"></textarea>
          <div class="st-buttons"><button id="st-generate">${t("Generar con Boltagon","Generate with Boltagon")}</button>
            <button id="st-removeExample">${t("Eliminar la frase seleccionada","Delete selected phrase")}</button></div>
        </div>
      </details>
    </div>
    <div id="st-practice">
      <div id="st-words"></div>
      <p class="st-hint">${t("Selecciona una palabra y lee la frase completa con tu entonación habitual.","Choose a word and read the full sentence in your usual voice.")}</p>
      <div class="st-player">
        <audio id="st-reference" preload="auto"></audio>
        <div class="st-timeline">
          <canvas id="st-wave" aria-hidden="true"></canvas>
          <div id="st-cursor"></div>
          <div class="st-trims" id="st-auditionBounds" role="group" aria-label="${t("Fragmento de escucha","Listening selection")}" hidden>${handles("preview",t)}</div>
          <span id="st-waveStatus" role="status"></span>
          <input type="range" id="st-seek" min="0" step="1" value="0" aria-label="${t("Posición en la frase","Position in sentence")}">
        </div>
        <div id="st-focusActions">
          <div class="st-playback">
            <button type="button" id="st-play"></button>
            <span class="st-time"><span id="st-elapsed"></span> / <span id="st-duration"></span></span>
            <select id="st-speed" aria-label="${t("Velocidad de reproducción","Playback speed")}">
              <option value="0.5">${t("0,5","0.5")}×</option><option value="0.75">${t("0,75","0.75")}×</option><option value="1" selected>1×</option>
            </select>
          </div>
          <div class="st-fragment">
            <button id="st-hearWord" type="button">${icon("volume")}<span id="st-excerpt"></span></button>
            <button id="st-contexts" type="button">${icon("stack")}${t("Otras frases","More sentences")}</button>
          </div>
        </div>
        <div id="st-adjusted" hidden><span>${t("Recorte de escucha","Listening selection")}</span>
          <button type="button" id="st-restoreSpan">${icon("skip")}${t("Restablecer","Reset")}</button>
        </div>
      </div>
    </div>`;
  comparison.innerHTML=`
    <div class="st-field-head"><h3 id="st-compareWord"></h3>
      <button id="st-rehearse">${t("Repetir toma","Retake")}</button></div>
    <p id="st-cueLine"></p>
    <p class="muted">${t("La línea indica el tono estimado y las barras, el volumen. Mueve los tiradores para ajustar la palabra en cada pista.",
      "The line shows estimated pitch and the bars show volume. Drag the handles to adjust each selection.")}</p>
    <div id="st-plots">${["original","recording"].map((key,i)=>`
      <div class="st-signal">
        <div class="st-field-head"><strong>${i?t("Tu toma","Your take"):t("Avatar","Avatar")}</strong><output id="st-${key}Meter"></output></div>
        <div class="st-chart">
          <canvas id="st-${key}Chart" width="900" height="200" aria-hidden="true"></canvas>
          <div class="st-trims" role="group" aria-label="${i?t("Tu toma","Your take"):t("Avatar","Avatar")}">${handles(key,t)}</div>
        </div>
        <p class="muted" id="st-${key}Trend"></p>
        <div class="st-buttons"><button id="st-${key}Word">${icon("volume")}${t("Oír palabra","Play word")}</button>
          <button id="st-${key}Line">${icon("play")}${t("Oír frase","Play sentence")}</button></div>
      </div>`).join("")}</div>
    <div class="st-buttons" id="st-listenPair">
      <button id="st-alternate" class="primary">${t("Avatar y después yo","Avatar then me")}</button>
      <button id="st-cueStop">${t("Parar","Stop")}</button>
      <button id="st-keepBounds">${t("Guardar recortes","Save boundaries")}</button>
    </div>
    <p class="muted" role="status" id="st-cueStatus"></p>`;
  $("conditioning").innerHTML=`
    <h3>${t("Probar mi entonación","Try my intonation")}</h3>
    <p id="st-ruleHelp" class="muted"></p>
    <label id="st-ruleConsent"><input id="st-ruleOwn" type="checkbox">
      ${t("Esta toma es mía y autorizo crear una referencia privada en Boltagon.","This is my recording and I authorize a private Boltagon reference.")}</label>
    <div class="st-buttons">
      <button id="st-condition">${t("Generar la misma frase con mi toma","Generate the same sentence from my take")}</button>
    </div>
    <audio controls hidden id="st-candidateAudio"></audio>
    <label id="st-ruleLabel" hidden><input type="checkbox" id="st-prefer"><span id="st-ruleText"></span></label>
    <p class="muted">${t("La referencia guía toda la respuesta privada en Conversación. Si coinciden varias palabras, manda la primera. El modelo puede variar el tono en cada intento.",
      "The reference guides the whole private Chat reply. The first matching word wins. Pitch can vary on each attempt.")}</p>`;
  let library, current, selected, choice, focus, closed=false, generation=0, context, audioURL;
  let activeNodes=[], tracks=[], draft=false;
  const reference=$("reference"), candidate=$("candidateAudio");
  const player=waveform($,t,inform);
  const isExercise=()=>mode.value==="prosody";
  function stop(){
    reference.pause();
    candidate.pause();
    for (const node of activeNodes) node.stop();
    activeNodes=[];
  }
  function quiet(){
    stop();
    for (const id of ["listen","replay","track"]) $(id).pause();
  }
  function reset(){
    generation++;
    stop();
    tracks=[];
    if (audioURL) URL.revokeObjectURL(audioURL);
    audioURL=null;
    candidate.removeAttribute("src");
    candidate.hidden=true;
    candidate.load();
  }
  function pick(example, index){
    choice=example?.id;
    focus=index ?? example?.word ?? 0;
    resetGuide(false);
  }
  function drawWords(example) {
    const text=example.text.normalize("NFC"), group=$("words");
    const updateWord=()=>{
      const label=tokens(text)[focus][0];
      const region=focus===example.word && example.region;
      player.select(region || estimate(text,focus,example.duration));
      $("excerpt").textContent=t("Oír «","Play “")+label+t("»","”")+
        (focus===example.word && example.region ? "" : t(" · aprox."," · approx."));
      $("drills").replaceChildren();
    };
    updateWord();
    group.replaceChildren();
    let pos=0;
    tokens(text).forEach((token,index)=>{
      const button=document.createElement("button");
      button.type="button";
      button.textContent=token[0];
      button.setAttribute("aria-pressed",String(index===focus));
      button.onclick=()=>{
        reference.pause();
        current.word=focus=index;
        updateWord();
        for(const [i,b] of [...group.children].entries()) b.setAttribute("aria-pressed",String(i===index));
      };
      group.append(text.slice(pos,token.index),button);
      pos=token.index+token[0].length;
    });
    group.append(text.slice(pos));
  }
  function prompt() {
    guide.hidden=!isExercise();
    $("text").hidden=$("auto").parentElement.hidden=isExercise();
    reference.pause();
    if (!isExercise()) return null;
    const items=(library?.examples || []).filter(e=>e.lang===lang);
    const example=items.find(e=>e.id===choice) || items[0];
    $("examples").replaceChildren(...items.map(e=>new Option(e.text,e.id)));
    $("practice").hidden=$("picker").hidden=$("removeExample").hidden=!example;
    player.load(example,example && url+"/prosody/"+example.id);
    if (!example) {
      $("compose").open=true;
      return null;
    }
    if (choice!==example.id) focus=example.word;
    choice=$("examples").value=example.id;
    $("ordinal").textContent=t("Frase ","Sentence ")+(items.indexOf(example)+1)+t(" de "," of ")+items.length;
    drawWords(example);
    current={mode:"read",example:choice,word:focus,mood:$("mood").value||"neutral",text:example.text};
    return current;
  }
  $("examples").onchange=()=>pick(library.examples.find(e=>e.id===$("examples").value));
  $("contexts").onclick=()=>operation(async()=>{
    const word=tokens(current.text)[focus][0];
    const {prompts}=await api(url+"/prosody/drill","POST",{word,lang});
    if (closed) return;
    $("drills").replaceChildren(...prompts.map(line=>{
      const button=document.createElement("button");
      button.textContent=line;
      button.onclick=()=>{ $("phrase").value=line; $("phrase").focus(); };
      return button;
    }));
    $("compose").open=true;
    $("compose").scrollIntoView({block:"nearest"});
  });
  $("generate").onclick=()=>operation(async()=>{
    quiet();
    const entry=await api(url+"/prosody","POST",{text:$("phrase").value.trim(),lang});
    if (closed) return;
    $("phrase").value="";
    $("compose").open=false;
    const label=current && tokens(current.text)[focus][0].toLocaleLowerCase(lang);
    const index=tokens(entry.text).findIndex(token=>token[0].toLocaleLowerCase(lang)===label);
    await refresh(selected?.id);
    if (!closed) pick(entry,index>=0?index:0);
  });
  $("removeExample").onclick=()=>{
    if (choice && confirm(t("¿Eliminar la frase y el audio generado?","Delete the sentence and generated audio?"))) {
      operation(async()=>{
        const data=await api(url+"/prosody/"+choice,"DELETE");
        if (!closed) { renderLibrary(data,selected?.id); pick(null); }
      });
    }
  };
  function practice(row){
    const cue=row?.prosody;
    const example=library.examples.find(e=>e.id===cue?.example);
    mode.value="prosody";
    $("mood").parentElement.hidden=false;
    $("mood").value=row?.mood||"neutral";
    openSession();
    pick(example,cue?.word);
  }
  $("rehearse").onclick=()=>practice(selected);


  async function play(list,whole=false) {
    quiet();
    context ??= new AudioContext();
    const id=generation;
    await context.resume();
    if (closed || id!==generation) return;
    let when=context.currentTime+.02;
    for (const track of list) {
      const node=context.createBufferSource();
      node.buffer=track.audio;
      node.connect(context.destination);
      const [a,b]=whole?[0,track.length]:track.bounds;
      activeNodes.push(node);
      node.start(when,a/1000,(b-a)/1000);
      when+=(b-a)/1000+.35;
    }
  }
  async function load(key,path,row,serial){
    const live=()=>serial===generation && !closed;
    const res=await fetch(url+path);
    if (!res.ok) throw Error("studio_media");
    const audio=await new OfflineAudioContext(1,1,24000).decodeAudioData(await res.arrayBuffer());
    if (!live()) return;
    const track={audio,length:Math.round(audio.duration*1000)};
    const {length}=track, data=row.prosody;
    const low=new OfflineAudioContext(1,Math.ceil(audio.duration*8000),8000);
    const input=low.createBufferSource();
    input.buffer=audio;
    input.connect(low.destination);
    input.start();
    const points=await measure(await low.startRendering(),live);
    if (!live()) return;
    const bounds=track.bounds=[...(data[key]||estimate(row.script,data.word,length))];
    function redraw(){
      const {meter,change}=graph($(key+"Chart"),points,bounds,length,t);
      $(key+"Meter").textContent=meter;
      const notes=Math.abs(change).toLocaleString(lang,{maximumFractionDigits:1});
      $(key+"Trend").textContent=change===null || Math.abs(change)>10 ?
        t("No hay una tendencia de tono fiable.","Pitch trend unavailable.") :
        Math.abs(change)<.6 ? t("Tono inicial y final similares.","Similar starting and ending pitch.") :
        (change>0 ? t("El tono sube unos ","Pitch rises about "):t("El tono baja unos ","Pitch drops about "))+
        notes+(notes==="1"?t(" semitono."," semitone."):t(" semitonos."," semitones."));
    }
    bindHandles($,key,bounds,length,()=>{
      redraw();
      $("keepBounds").disabled=false;
      $("cueStatus").textContent=t("Recortes sin guardar. El audio original se conserva.","Unsaved boundaries. Original audio is preserved.");
    });
    redraw();
    $(key+"Word").onclick=()=>play([track]);
    $(key+"Line").onclick=()=>play([track],true);
    return track;
  }

  function approval(dirty) {
    draft=dirty;
    const cue=selected?.prosody;
    if (!cue) return;
    const ok=cue.eligible && !dirty;
    $("condition").disabled=!ok || (!selected.prepared && !$("ruleOwn").checked);
    $("ruleConsent").hidden=!ok || !!selected.prepared;
    $("ruleLabel").hidden=!cue.preferred && (!cue.tried || !ok);
    $("prefer").checked=!!cue.preferred;
    $("prefer").disabled=dirty;
    $("ruleText").textContent=t(" Usar esta toma en «Mi voz» cuando diga «"," Use this take with My voice for “")+cue.label+t("»","”");
    $("ruleHelp").textContent=ok?t("Escucha la prueba antes de activar la referencia.","Listen to the result before enabling this reference.") :
      t("Graba al menos 3 s, di la frase completa, confirma la transcripción literal y mantén la toma incluida. Si dijiste otra cosa, repítela sin falsear el dictado.",
      "Record at least 3 s, read the full sentence, confirm the verbatim transcript and keep the take included. Retake it if your words differed.");
  }
  function show(row,data){
    reset();
    library=data;
    selected=row;
    comparison.hidden=$("conditioning").hidden=!row?.prosody;
    if (!row?.prosody) return;
    const cue=row.prosody;
    $("compareWord").textContent=t("Entonación de «","Intonation of “")+cue.label+t("»","”");
    $("cueLine").textContent=row.script;
    $("ruleOwn").checked=false;
    $("rehearse").hidden=row.lang!==lang;
    $("plots").hidden=$("listenPair").hidden=true;
    $("cueStatus").textContent=t("Midiendo el tono…","Measuring pitch…");
    $("keepBounds").disabled=!!cue.recording;
    approval(false);
    if (!$("libraryView").hidden) analyze();
  }
  function analyze(){
    if (!selected?.prosody || tracks.length) return;
    const row=selected, cue=row.prosody, serial=++generation;
    Promise.all([load("original","/prosody/"+cue.example,row,serial),
                 load("recording","/takes/"+row.id+"/recording",row,serial)]).then(pair=>{
      if (closed || serial!==generation) return;
      tracks=pair;
      $("plots").hidden=$("listenPair").hidden=false;
      $("cueStatus").textContent=cue.recording?t("Recortes guardados.","Saved boundaries.") :
        t("Límites aproximados. Escucha y ajústalos antes de guardarlos.","Approximate boundaries. Listen and adjust them before saving.");
    }).catch(err=>{ if (!closed && serial===generation) $("cueStatus").textContent=message(err); });
  }
  $("alternate").onclick=()=>play(tracks);
  $("cueStop").onclick=stop;
  $("keepBounds").onclick=()=>operation(async()=>{
    const data=await api(url+"/prosody/bounds","PUT",{id:selected.id,original:tracks[0].bounds,recording:tracks[1].bounds});
    if (!closed) renderLibrary(data,selected.id);
  });
  $("ruleOwn").onchange=()=>approval(draft);
  $("condition").onclick=()=>operation(async()=>{
    quiet();
    const row=selected;
    const file=await sound("/audition",{id:row.id,transcript:row.dictation.reference,practice:true,
      own_voice:!!row.prepared || $("ruleOwn").checked});
    if (closed) return;
    await refresh(row.id);
    if (closed || selected?.id!==row.id) return;
    candidate.src=audioURL=URL.createObjectURL(file);
    candidate.hidden=false;
    await candidate.play().catch(()=>{});
  });
  $("prefer").onchange=()=>{
    const enabled=$("prefer").checked;
    operation(async()=>{
      let data;
      try { data=await api(url+"/prosody/preference","PUT",{id:selected.id,enabled}); }
      catch(err) {
        if (!closed) $("prefer").checked=!enabled;
        throw err;
      }
      if (!closed) {
        renderLibrary(data,selected.id);
        inform(enabled?t("Referencia activada para esta palabra.","Reference enabled for this word.") :
          t("Referencia de palabra desactivada.","Word reference disabled."));
      }
    });
  };
  function resetPlayback(event){
    if (event.target!==candidate) candidate.pause();
    if (event.target!==reference) reference.pause();
    for(const node of activeNodes) node.stop();
    activeNodes=[];
    for(const id of ["listen","replay","track"]) if (event.target!==$(id)) $(id).pause();
  }
  const players=[reference,candidate,$("listen"),$("replay"),$("track")];
  for(const player of players) player.addEventListener("play",resetPlayback);
  return {prompt,show,analyze,approval,stop,close(){
    closed=true;
    player.close();
    reset();
    for(const player of players) player.removeEventListener("play",resetPlayback);
    context?.close();
  }};
}
