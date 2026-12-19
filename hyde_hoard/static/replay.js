import { icon } from "./studio-icons.js";

function stamp(seconds) {
  return Math.floor(seconds/60)+":"+String(Math.floor(seconds%60)).padStart(2,"0");
}

// Keep the video element and its timeline as the source for frame and gesture selection.
export function replayControls(video,t,inform) {
  const panel=document.createElement("div");
  panel.className="take-transport";
  panel.innerHTML=`
    <input type="range" min="0" max="1" value="0" step=".01" aria-label="${t("Posición en la toma","Take position")}">
    <div>
      <button type="button" class="take-play"></button>
      <span></span>
      <button type="button" class="take-volume"></button>
      <button type="button" class="take-expand" aria-label="${t("Pantalla completa","Full screen")}">${icon("expand")}</button>
      <button type="button" class="take-controls" aria-label="${t("Controles del navegador","Browser controls")}" aria-pressed="false">${icon("controls")}</button>
    </div>`;
  video.after(panel);
  const seek=panel.querySelector("input"), clock=panel.querySelector("span");
  const [toggle,mute,expand,native]=panel.querySelectorAll("button");
  const name=(button,label)=>{
    button.setAttribute("aria-label",label);
    button.title=label;
  };
  function update() {
    // WebM recordings can lack a duration until the last frame has been reached.
    const duration=Number.isFinite(video.duration)?video.duration:Number(video.dataset.seconds)||0;
    const at=video.currentTime;
    seek.disabled=!duration;
    seek.max=duration||1;
    seek.value=at;
    seek.style.setProperty("--progress",Math.min(100,at*100/(duration||1))+"%");
    seek.setAttribute("aria-valuetext",stamp(at));
    clock.textContent=stamp(at)+" / "+stamp(duration);
  }
  function state() {
    toggle.innerHTML=icon(video.paused?"play":"pause");
    name(toggle,video.paused?t("Reproducir toma","Play take"):t("Pausa","Pause"));
    mute.innerHTML=icon(video.muted?"muted":"volume");
    name(mute,video.muted?t("Activar sonido","Unmute"):t("Silenciar","Mute"));
    update();
  }
  function paint() {
    panel.classList.toggle("native",video.controls);
    native.setAttribute("aria-pressed",String(video.controls));
    name(native,video.controls?t("Volver a los controles de Hyde","Use Hyde controls"):t("Controles del navegador","Browser controls"));
  }
  toggle.onclick=()=>{
    if (!video.paused) video.pause();
    else video.play().catch(err=>{
      if (err.name!=="AbortError") inform(t("No se pudo reproducir la toma.","Could not play the take."),true);
    });
  };
  video.onclick=()=>{ if(!video.controls) toggle.click(); };
  mute.onclick=()=>{ video.muted=!video.muted; };
  seek.oninput=()=>{ video.currentTime=Number(seek.value); update(); };
  native.onclick=()=>{ video.controls=!video.controls; paint(); };
  expand.title=expand.getAttribute("aria-label");
  expand.hidden=!document.fullscreenEnabled;
  expand.onclick=async()=>{
    video.controls=true;
    paint();
    try { await video.requestFullscreen(); }
    catch { video.controls=false; paint(); }
  };
  video.addEventListener("fullscreenchange",()=>{
    if (!document.fullscreenElement) { video.controls=false; paint(); }
  });
  for (const event of ["play","pause","volumechange","emptied"]) video.addEventListener(event,state);
  for (const event of ["timeupdate","loadedmetadata","durationchange","loadstart"]) video.addEventListener(event,update);
  video.controls=false;
  state();
  paint();
}
